"""Tools that create and export attributes.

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
    """Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array).

    Use it only when statistics or a few samples are not enough and you need the
    **entire raw array**. Sending 100k points through an MCP response only burns
    model context, so the values go to a file and only the shape and path come
    back. If what you want is one of these two, this is not the tool:

    - **Only the distribution (min/max/mean/stddev ...)**: `attrib_stats`, which
      returns statistics immediately without writing any values to a file.
    - **Just a few values to look at (samples)**: `attribute_values`, which returns
      the requested number of values in the response.

    This is an analysis dump; no ROP writes .npy, so it is an exception to the
    rule that output goes through ROPs. To save geometry as an asset or cache file,
    do not use this tool; use `write_cache`, which goes through a ROP.

    Args:
        path: SOP node path.
        name: Attribute name.
        file_path: Destination .npy path. The extension is added if missing.
            Variables such as $HIP are used as-is.
        owner: point / prim / vertex. detail is not accepted because it holds a
            single value.
    """
    if owner not in ("point", "prim", "vertex"):
        raise ValueError(
            f"owner {owner!r} is not valid. Valid values: point, prim, vertex. "
            f"A detail attribute holds a single value; read it directly with attribute_values."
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
    """Create normals (Normal SOP). Notes when N already exists and will be overwritten.

    The 22.0 default of the Normal SOP is vertex normals; the default here is
    point, because downstream steps (copytopoints orientation, extrude) read point
    normals.

    Args:
        path: Input SOP path.
        comment: Required. Why normals are needed, in English.
        owner: point / vertex / prim / detail. Where to put N.
        cusp_angle: Angles sharper than this (degrees) stay hard.
        weighting: angle (corner angle) / area / uniform.
        group: Target pattern. Empty means all.
        name: Node name that shows its role, e.g. smooth_wall_normals
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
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
            f"{path} already had a {owner} attribute N. This node overwrites it."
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
    """Create an attribute filled with a constant value (AttribCreate SOP).

    Use it to leave metadata in a detail attribute, or to plant what copytopoints
    reads: pscale (float), orient (vector4 quaternion), up (vector). If the value
    must differ per element, do not use this tool; write it in VEX with
    create_wrangle (vex package).

    Args:
        path: Input SOP path.
        comment: Required. Why this attribute is needed, in English.
        attrib_name: Name of the attribute to create, e.g. pscale, orient, variant, lod
        owner: point / prim / vertex / detail.
        attrib_type: float / int / vector (3 values) / vector4 (quaternion, for
            orient) / string.
        value: Value to fill. One number for float/int, 3 values for vector, 4
            values (x, y, z, w) for vector4, a string for string. If omitted for
            vector4, the identity quaternion (0, 0, 0, 1) is used.
        group: Target pattern. Empty means all.
        name: Node name that shows its role, e.g. set_merlon_scale
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    if owner not in OWNERS:
        raise ValueError(f"owner must be one of {', '.join(OWNERS)}: got {owner!r}")
    if attrib_type not in _ATTRIB_TYPES:
        raise ValueError(
            f"Unknown attrib_type {attrib_type!r}. "
            f"Valid values: {', '.join(_ATTRIB_TYPES)}"
        )
    if not attrib_name or not attrib_name.strip():
        raise ValueError("attrib_name is empty. E.g. pscale, orient")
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
            f"Got the string {value!r} for attrib_type={attrib_type!r}. Pass numbers, or "
            f"use attrib_type='string'."
        )
    if isinstance(value, (list, tuple)):
        values = [float(v) for v in value]
    else:
        values = [float(value)] * (3 if attrib_type == "vector" else 1)
    if len(values) != size:
        raise ValueError(
            f"attrib_type={attrib_type!r} needs {size} value(s); got {value}"
            + (" (orient is an (x, y, z, w) quaternion.)" if attrib_type == "vector4" else "")
        )
    return values
