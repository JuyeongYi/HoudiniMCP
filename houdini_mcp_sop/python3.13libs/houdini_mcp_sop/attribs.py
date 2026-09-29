"""어트리뷰트를 만들고 내보내는 툴.

분포 통계(`attrib_stats`)는 base 의 geometry 모듈로 옮겼다 — 컨텍스트를 가리지
않는 조회이기 때문이다. 여기는 SOP 노드를 만들어 어트리뷰트를 심는 것과,
분석용 원본 배열을 파일로 떨어뜨리는 것만 남았다.

읽기 경로는 `pointFloatAttribValuesAsString` 계열이다. C++ 쪽에서 바이트를
통째로 받아 `numpy.frombuffer` 로 꽂으므로 파이썬 점 루프가 없다.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any, Literal, Sequence

import numpy

from houdini_mcp import tool, undoable

from . import _paths as paths
from ._common import (
    OWNERS,
    attrib_array,
    build,
    find_attrib,
    geometry_at,
    report,
    rollback_on_error,
    set_menu,
    snapshot,
)

# attrib_type -> (attribcreate 의 type1 토큰, size1, typeinfo1 토큰 또는 None)
_ATTRIB_TYPES: dict[str, tuple[str, int, str | None]] = {
    "float": ("float", 1, None),
    "int": ("int", 1, None),
    "vector": ("vector", 3, None),
    # orient 같은 쿼터니언. attribcreate 에는 vector4 타입이 없어 float 4 성분에
    # typeinfo=quaternion 을 준다(22.0 type1 메뉴: float/int/vector/index/...).
    "vector4": ("float", 4, "quaternion"),
    "string": ("index", 1, None),
}

_QUATERNION_IDENTITY = (0.0, 0.0, 0.0, 1.0)
"""vector4 에 값을 주지 않았을 때. 0 쿼터니언은 회전이 아니라 복사본을 찌그러뜨린다."""


@tool()
def export_attribute(
    path: str,
    name: str,
    file_path: str,
    owner: Literal["point", "prim", "vertex"] = "point",
) -> dict[str, Any]:
    """어트리뷰트 값 전체를 .npy 파일로 쓰고 경로를 돌려준다(분석용 덤프, 원본 배열).

    통계나 몇 개 샘플로는 부족하고 **원본 배열 전체**가 필요할 때만 쓴다. MCP
    응답으로 점 10만 개를 실어 보내면 모델 컨텍스트만 태우므로, 값은 파일로 나가고
    여기서는 모양과 경로만 돌려준다. 원하는 것이 아래 둘 중 하나면 이 툴이 아니다.

    - **분포(최소/최대/평균/표준편차 등)만 알면 된다** → base 의 `attrib_stats`.
      값을 하나도 파일로 내리지 않고 통계만 즉시 돌려준다.
    - **몇 개 값만 눈으로 보면 된다(샘플)** → base 의 `attribute_values`. 개수를
      지정해 응답에 바로 실어 준다.

    분석용 덤프, 에셋 출력은 base write_cache — .npy 를 쓰는 ROP 이 없어 ROP 규칙의
    예외로 둔 것이다. 지오메트리를 파일로 남기려면 이 툴이 아니라 base 의
    write_cache 로 ROP 을 거쳐 쓰세요.

    Args:
        path: SOP 노드 경로.
        name: 어트리뷰트 이름.
        file_path: 저장할 .npy 경로. 확장자가 없으면 붙여 준다. $HIP 같은 변수를
            그대로 쓴다.
        owner: point / prim / vertex. detail 은 값이 하나뿐이라 받지 않는다.
    """
    if owner not in ("point", "prim", "vertex"):
        raise ValueError(
            f"owner {owner!r} 는 쓸 수 없습니다. 쓸 수 있는 값: point, prim, vertex. "
            f"detail 어트리뷰트는 값이 하나뿐이라 base 의 attribute_values 로 바로 읽으세요."
        )

    _, geo = geometry_at(path)
    array = attrib_array(geo, owner, name)

    # 확장자는 원문에서 고친다. 원문을 Path 로 만들어 mkdir 하면 현재 디렉토리에
    # `$HIP` 폴더가 생긴다(실측). 파일시스템에는 전개판만 넘긴다.
    raw = PurePosixPath(paths.to_parm(file_path))
    if raw.suffix != ".npy":
        raw = raw.with_suffix(".npy")
    paths.require_resolved(raw)
    target = paths.to_path(raw)
    paths.ensure_parent(target)
    numpy.save(target, array)

    return {
        "path": path,
        "name": name,
        "owner": owner,
        "file": paths.describe(raw),
        "shape": list(array.shape),
        "dtype": str(array.dtype),
        "bytes": target.stat().st_size,
    }


@tool()
@undoable("Add normals")
@rollback_on_error("path")
def add_normals(
    path: str,
    comment: str,
    owner: Literal["point", "vertex", "prim", "detail"] = "point",
    cusp_angle: float = 60.0,
    weighting: Literal["angle", "area", "uniform"] = "angle",
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """노멀을 만든다(Normal SOP). 이미 있으면 덮어쓰기 전에 알려 준다.

    Normal SOP 의 22.0 기본값은 vertex 노멀이다. 여기 기본값은 point 로
    두었다 — 뒤 공정(copytopoints 의 방향, 익스트루드)이 점 노멀을 본다.

    Args:
        path: 입력 SOP 경로.
        comment: 왜 노멀이 필요한지. 필수. 영어로.
        owner: point / vertex / prim / detail. 어디에 N 을 달지.
        cusp_angle: 이 각도(도)보다 크게 꺾이면 날카롭게 유지한다.
        weighting: angle(꼭짓점 각도) / area(면적) / uniform(균등).
        group: 대상 패턴. 비우면 전부.
        name: 노드 이름. 역할이 드러나게. 예: smooth_wall_normals
        display: True 면 표시·렌더 플래그를 새 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다(합치는 노드의 플래그가 새 노드로 넘어가지 않게).
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    existing = {
        "point": geo.findPointAttrib("N") is not None,
        "vertex": geo.findVertexAttrib("N") is not None,
        "prim": geo.findPrimAttrib("N") is not None,
    }

    node = build(source, "normal", comment, name, parms={"group": group}, display=display)
    set_menu(node, "type", {"point": "typepoint", "vertex": "typevertex",
                            "prim": "typeprim", "detail": "typedetail"}.get(owner, owner))
    set_menu(node, "method", weighting)
    node.parm("cuspangle").set(float(cusp_angle))

    result = report(node, before)
    result["existing_normals"] = existing
    if existing.get(owner):
        result["notes"] = [
            f"{path} 에 이미 {owner} 어트리뷰트 N 이 있었습니다. 이 노드가 덮어씁니다."
        ]
    return result


@tool()
@undoable("Create attribute")
@rollback_on_error("path")
def create_attribute(
    path: str,
    comment: str,
    attrib_name: str,
    owner: Literal["point", "prim", "vertex", "detail"] = "point",
    attrib_type: Literal["float", "int", "vector", "vector4", "string"] = "float",
    value: Sequence[float] | float | str | None = None,
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """어트리뷰트를 만들어 상수 값을 채운다(AttribCreate SOP).

    detail 어트리뷰트로 메타데이터를 남기거나, copytopoints 가 볼 pscale(float),
    orient(vector4 쿼터니언), up(vector) 같은 것을 심을 때 쓴다. 값이 요소마다
    달라야 하면 이 툴이 아니라 VEX 로 쓰세요 — houdini_mcp_vex 팩의
    create_wrangle 이 그 툴이다.

    Args:
        path: 입력 SOP 경로.
        comment: 이 어트리뷰트가 왜 필요한지. 필수. 영어로.
        attrib_name: 만들 어트리뷰트 이름. 예: pscale, orient, variant, lod
        owner: point / prim / vertex / detail.
        attrib_type: float / int / vector(3) / vector4(쿼터니언, orient 용) / string.
        value: 채울 값. float/int 는 숫자 하나, vector 는 값 3개, vector4 는
            값 4개 (x, y, z, w), string 은 문자열. vector4 를 생략하면 항등
            쿼터니언 (0, 0, 0, 1).
        group: 대상 패턴. 비우면 전부.
        name: 노드 이름. 역할이 드러나게. 예: set_merlon_scale
        display: True 면 표시·렌더 플래그를 새 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다(합치는 노드의 플래그가 새 노드로 넘어가지 않게).
    """
    if owner not in OWNERS:
        raise ValueError(f"owner 는 {', '.join(OWNERS)} 중 하나여야 합니다: {owner!r}")
    if attrib_type not in _ATTRIB_TYPES:
        raise ValueError(
            f"attrib_type {attrib_type!r} 는 모릅니다. "
            f"쓸 수 있는 값: {', '.join(_ATTRIB_TYPES)}"
        )
    if not attrib_name or not attrib_name.strip():
        raise ValueError("attrib_name 이 비어 있습니다. 예: pscale, orient")
    # 노드를 만들기 전에 값을 검사한다. 만든 뒤에 틀리면 반쯤 된 노드가 남는다.
    components = _components(attrib_type, value)

    source, geo = geometry_at(path)
    before = snapshot(geo)

    type_token, size, typeinfo = _ATTRIB_TYPES[attrib_type]
    node = build(source, "attribcreate::2.0", comment, name, parms={"group": group}, display=display)
    node.parm("numattr").set(1)
    node.parm("name1").set(attrib_name)
    set_menu(node, "class1", {"prim": "primitive"}.get(owner, owner))
    set_menu(node, "type1", type_token)
    if typeinfo:
        set_menu(node, "typeinfo1", typeinfo)

    if attrib_type == "string":
        if value is not None:
            node.parm("string1").set(str(value))
    else:
        node.parm("size1").set(size)
        for index, component in enumerate(components, start=1):
            node.parm(f"value1v{index}").set(component)

    result = report(node, before)
    created = find_attrib(node.geometry(), owner, attrib_name)
    result["attribute"] = {
        "name": attrib_name,
        "owner": owner,
        "type": str(created.dataType()).rsplit(".", 1)[-1],
        "size": created.size(),
        "qualifier": created.qualifier() or None,
    }
    return result


def _components(
    attrib_type: str, value: Sequence[float] | float | str | None
) -> list[float]:
    """수치 어트리뷰트에 채울 성분 값들. 개수가 틀리면 무엇을 줘야 하는지 알려 준다."""
    if attrib_type == "string":
        return []
    size = _ATTRIB_TYPES[attrib_type][1]
    if value is None:
        return list(_QUATERNION_IDENTITY) if attrib_type == "vector4" else []
    if isinstance(value, str):
        raise ValueError(
            f"attrib_type={attrib_type!r} 에 문자열 {value!r} 를 줬습니다. 숫자를 주거나 "
            f"attrib_type='string' 을 쓰세요."
        )
    if isinstance(value, (list, tuple)):
        values = [float(v) for v in value]
    else:
        values = [float(value)] * (3 if attrib_type == "vector" else 1)
    if len(values) != size:
        raise ValueError(
            f"attrib_type={attrib_type!r} 에는 값 {size}개가 필요합니다. 받은 것: {value}"
            + (" — orient 는 (x, y, z, w) 쿼터니언입니다." if attrib_type == "vector4" else "")
        )
    return values
