"""`diagnose.py` 와 `constraints.py` 가 함께 쓰는 헬퍼.

TOOL_MODULES 에 없으므로 툴로 등록되지 않는다. 여기가 깨지면 이 모듈을 쓰는
두 파일이 함께 죽는다 — 그래서 hou/numpy 조합 이상의 것은 넣지 않는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, NamedTuple, Sequence

import hou
import numpy

MAX_LIMIT = 50

# SOP 레벨 "RBD Bullet Solver" SOP(타입 이름 rbdbulletsolver, 버전 접미사 포함)는
# 확정 결정으로 지원하지 않는다 - DOP 을 안에 감춰 사용자가 dopnet 을 직접 못 본다
# (실측: 내부에 /dopnet/bulletrbdsolver1(rigidbodysolver), /dopnet/constraintnetwork
# 가 자동 생성된다). 대신 dopnet 안에 RBD Bullet Solver DOP 을 직접 놓고 그 출력이나
# dopimport 로 나온 SOP 을 주면 된다.
_UNSUPPORTED_SOP_SOLVER_PREFIXES = ("rbdbulletsolver",)


def _require_sop(path: str) -> hou.SopNode:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} 는 SOP 이 아닙니다({node.type().category().name()}). RBD 조각을 "
            f"내는 SOP 경로를 주세요. 예: rbdmaterialfracture, assemble, dopimport"
        )
    base_type = node.type().name().split("::", 1)[0]
    if base_type in _UNSUPPORTED_SOP_SOLVER_PREFIXES:
        raise ValueError(
            f"{path} 는 SOP 레벨 RBD Bullet Solver 입니다({node.type().name()}). "
            f"이 팩은 dopnet 기반 시뮬만 다룹니다(확정 결정) - 안에 DOP 을 감춰 "
            f"houdini_mcp_dop 의 진단 툴로 못 봅니다. dopnet 을 직접 만들고 그 안에 "
            f"Bullet RBD Solver DOP 을 놓은 뒤, dopnet 의 출력 SOP 이나 dopimport SOP "
            f"경로를 주세요."
        )
    return node


def _port(node: hou.SopNode, output: int) -> None:
    labels = list(node.outputLabels())
    if output < 0 or output >= len(labels):
        listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
        raise ValueError(f"{node.path()} 에는 {output}번 출력이 없습니다. 출력 포트: {listed}")


def _geometry(node: hou.SopNode, output: int, frame: float | None = None) -> hou.Geometry:
    _port(node, output)
    geo = node.geometry(output) if frame is None else node.geometryAtFrame(frame, output)
    if geo is None:
        raise ValueError(
            f"{node.path()} 의 {output}번 출력을 읽지 못했습니다. node_errors 로 쿡 에러를 보세요."
        )
    return geo


class Pieces(NamedTuple):
    """조각마다 이름·중심·크기. 지오메트리 모양이 달라도 같은 꼴로 읽는다."""

    names: list[str]
    centers: numpy.ndarray
    extents: numpy.ndarray | None
    """bbox 크기(n, 3). 조각 모양이 없는 점 출력이면 None."""
    kind: str
    """packed / polygons / points"""


def _pieces(geo: hou.Geometry, path: str) -> Pieces:
    """RBD 조각을 읽는다. 세 모양을 받는다.

    - packed: assemble, 솔버 출력(packed 입력일 때). 프림 하나가 조각 하나.
    - polygons: rbdmaterialfracture, voronoifracture 출력. 같은 name 프림이 조각 하나.
      RBD Bullet Solver 는 이것을 스스로 packed 로 만든다(실측).
    - points: RBD Bullet Solver 의 Simulation Points. 점 하나가 조각 하나. 가장 가볍다.
    """
    total = geo.intrinsicValue("primitivecount")
    packed = geo.countPrimType(hou.primType.PackedPrim)
    if total == 0:
        if geo.intrinsicValue("pointcount") and geo.findPointAttrib("name") is not None:
            return Pieces(list(geo.pointStringAttribValues("name")), _positions(geo), None, "points")
        raise ValueError(
            f"{path} 에 조각이 없습니다. 프림도, name 이 붙은 점도 없습니다. 조각을 내는 "
            f"출력인지 output 번호를 확인하세요."
        )
    if packed == total:
        extents = numpy.array([
            (b[1] - b[0], b[3] - b[2], b[5] - b[4])
            for b in (prim.intrinsicValue("bounds") for prim in geo.prims())
        ])
        return Pieces(_names(geo), _positions(geo), extents, "packed")
    if packed:
        raise ValueError(
            f"{path} 에 packed 프림 {packed}개와 일반 프림 {total - packed}개가 섞여 있습니다. "
            f"조각을 한 모양으로 맞추세요 - 전부 pack 하거나 전부 unpack."
        )
    if geo.findPrimAttrib("name") is None:
        raise ValueError(
            f"{path} 의 폴리곤에 name 프림 어트리뷰트가 없어 조각을 가를 수 없습니다. "
            f"Bullet 은 name 으로 조각을 나눕니다. rbdmaterialfracture·voronoifracture "
            f"출력을 주거나 name SOP 으로 붙이세요."
        )
    points = _positions(geo)
    members: dict[str, list[int]] = {}
    for prim, name in zip(geo.prims(), geo.primStringAttribValues("name")):
        members.setdefault(name, []).extend(v.point().number() for v in prim.vertices())
    lows = numpy.array([points[idx].min(axis=0) for idx in members.values()])
    highs = numpy.array([points[idx].max(axis=0) for idx in members.values()])
    return Pieces(list(members), (lows + highs) / 2, highs - lows, "polygons")


def _names(geo: hou.Geometry) -> list[str]:
    """packed 프림마다 이름. 프림 name 이 없으면 그 프림의 점 name 을 쓴다."""
    if geo.findPrimAttrib("name") is not None:
        return list(geo.primStringAttribValues("name"))
    if geo.findPointAttrib("name") is not None:
        point_names = geo.pointStringAttribValues("name")
        return [point_names[prim.vertices()[0].point().number()] for prim in geo.prims()]
    raise ValueError(
        "조각에 name 어트리뷰트가 없습니다. Bullet 은 조각을 name 으로 구분합니다. "
        "assemble 의 Create Name Attribute 를 켜세요."
    )


def _positions(geo: hou.Geometry) -> numpy.ndarray:
    """packed 프림 하나에 점 하나다. 점 순서가 프림 순서와 같다."""
    return numpy.asarray(geo.pointFloatAttribValues("P"), dtype=numpy.float64).reshape(-1, 3)


def _sig(value: Any) -> float:
    """유효숫자 4자리. 소수점 자리로 자르면 얇은 파편 부피가 0.0 으로 보인다."""
    return float(f"{float(value):.4g}")


def _percentiles(values: numpy.ndarray) -> dict[str, float] | None:
    if values.size == 0:
        return None
    return {f"p{p}": _sig(numpy.percentile(values, p)) for p in (1, 10, 50, 90, 99)}


def _patterns(text: str) -> list[str]:
    return [p for p in text.split() if p]


def _matches(name: str, patterns: Sequence[str]) -> bool:
    import fnmatch

    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


# --------------------------------------------------------------------------
# 제약 지오메트리 공통 — rbd_piece_stats 와 rbd_constraint_stats 가 함께 쓴다.
# --------------------------------------------------------------------------

# 제약의 종류(glue/hard/soft/커스텀)를 나타내는 문자열 어트리뷰트 이름 후보.
# 실측(Houdini 22.0.368): "constraint_name" 은 Bullet RBD Solver 가 직접 요구하는
# 정식 계약이다 - 이게 없으면 솔버가 쿡 에러로 "Missing constraint_name primitive
# attribute on constraints" 를 낸다. RBD Constraint Properties 노드는 UI 에서 직접
# 페인트한 edit 이 있어야 이 어트리뷰트를 실제로 채운다 - 파라미터만 걸어서는(action=Set,
# usegroups+group1="*" 까지 시도) 프림이 하나도 안 채워졌다(실측). 그래서 코드로
# 만드는 셋업은 흔히 wrangle 로 s@constraint_name 을 직접 걸거나,
# rbdconstraintsfromlines/rbdconstraintsfromrules 를 쓴다 - 이 둘은 같은 역할을
# 프림 어트리뷰트 "name" 으로 담는다(실측). 우선순위는 constraint_name 이 먼저다 -
# 둘 다 있으면 Bullet 이 실제로 보는 쪽이 constraint_name 이기 때문이다.
CONSTRAINT_TYPE_ATTRIBS = ("constraint_name", "name")

# 제약 하나의 강도(strength). SOP 단계에서는 보통 어트리뷰트로 안 남고 RBD Constraint
# Properties 노드의 파라미터(glue_strength 등)로만 존재하지만, glue_strengthattribute
# 로 어트리뷰트를 지정했거나 rbdconstraintsfromrules 로 직접 만든 셋업은 프림/점에
# 아래 이름으로 강도를 싣는 경우가 있다(실측 확인은 못 했다 - SideFX 문서 관례).
CONSTRAINT_STRENGTH_ATTRIBS = ("strength", "glue_strength")


def _string_attrib_values(geo: hou.Geometry, owner: str, name: str) -> list[str] | None:
    if owner == "prim":
        if geo.findPrimAttrib(name) is None:
            return None
        return list(geo.primStringAttribValues(name))
    if geo.findPointAttrib(name) is None:
        return None
    return list(geo.pointStringAttribValues(name))


def constraint_type_values(geo: hou.Geometry) -> tuple[str, list[str]] | None:
    """제약마다 종류 문자열을 담은 프림 어트리뷰트를 찾는다. 못 찾으면 None.

    프림에서만 찾는다 - 점에서는 안 본다. 제약 지오메트리의 점 "name" 은 거의
    항상 조각 연결(어느 조각과 어느 조각을 잇는지)이지 제약 종류가 아니다.
    여기서 점까지 뒤지면 조각 이름을 제약 종류로 오인하게 된다(실측 - 이 버그를
    실제로 밟았다).
    """
    for name in CONSTRAINT_TYPE_ATTRIBS:
        values = _string_attrib_values(geo, "prim", name)
        if values is not None:
            return name, values
    return None


def constraint_strength_values(geo: hou.Geometry) -> tuple[str, numpy.ndarray] | None:
    """제약마다 강도 float 어트리뷰트를 찾는다. 프림 우선, 없으면 점."""
    for owner_check, getter in (
        ("prim", geo.findPrimAttrib), ("point", geo.findPointAttrib),
    ):
        for name in CONSTRAINT_STRENGTH_ATTRIBS:
            attrib = getter(name)
            if attrib is None:
                continue
            values = (
                geo.primFloatAttribValues(name) if owner_check == "prim"
                else geo.pointFloatAttribValues(name)
            )
            return name, numpy.asarray(values, dtype=numpy.float64)
    return None


def constraint_counts_per_piece(geo: hou.Geometry) -> dict[str, int]:
    """제약 지오메트리에서 조각 이름(점 name)별 제약 개수. 제약 프림의 정점마다 1개."""
    if geo.findPointAttrib("name") is None:
        raise ValueError(
            "제약 지오메트리의 점에 name 이 없어 어느 조각에 걸렸는지 알 수 없습니다. "
            "connectadjacentpieces 나 RBD Constraint Properties 의 제약 출력(1번)을 주세요."
        )
    point_names = geo.pointStringAttribValues("name")
    counts: dict[str, int] = {}
    for prim in geo.prims():
        for vertex in prim.vertices():
            key = point_names[vertex.point().number()]
            counts[key] = counts.get(key, 0) + 1
    return counts
