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
        raise ValueError(f"No such node: {path}")
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is not a SOP ({node.type().category().name()}). Pass the path of a SOP "
            f"that outputs RBD pieces, e.g. rbdmaterialfracture, assemble, dopimport"
        )
    base_type = node.type().name().split("::", 1)[0]
    if base_type in _UNSUPPORTED_SOP_SOLVER_PREFIXES:
        raise ValueError(
            f"{path} is a SOP-level RBD Bullet Solver ({node.type().name()}). "
            f"This pack only handles dopnet-based simulations: the SOP solver hides its DOPs, "
            f"so the DOP diagnostic tools cannot see inside. Build a dopnet yourself, place a "
            f"Bullet RBD Solver DOP in it, then pass the dopnet's output SOP or a dopimport SOP path."
        )
    return node


def _port(node: hou.SopNode, output: int) -> None:
    labels = list(node.outputLabels())
    if output < 0 or output >= len(labels):
        listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
        raise ValueError(f"{node.path()} has no output {output}. Output ports: {listed}")


def _geometry(node: hou.SopNode, output: int, frame: float | None = None) -> hou.Geometry:
    _port(node, output)
    geo = node.geometry(output) if frame is None else node.geometryAtFrame(frame, output)
    if geo is None:
        raise ValueError(
            f"Could not read output {output} of {node.path()}. Check the cook errors with node_errors."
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
    - points: DOP Import(Import Style=Create Points to Represent Objects) 출력.
      점 하나가 조각 하나. 가장 가볍다.
    """
    total = geo.intrinsicValue("primitivecount")
    packed = geo.countPrimType(hou.primType.PackedPrim)
    if total == 0:
        if geo.intrinsicValue("pointcount") and geo.findPointAttrib("name") is not None:
            return Pieces(list(geo.pointStringAttribValues("name")), _positions(geo), None, "points")
        raise ValueError(
            f"{path} has no pieces: no prims and no points with a name attribute. "
            f"Check that the output number is the one that produces pieces."
        )
    if packed == total:
        extents = numpy.array([
            (b[1] - b[0], b[3] - b[2], b[5] - b[4])
            for b in (prim.intrinsicValue("bounds") for prim in geo.prims())
        ])
        return Pieces(_names(geo), _positions(geo), extents, "packed")
    if packed:
        raise ValueError(
            f"{path} mixes {packed} packed prims with {total - packed} regular prims. "
            f"Make the pieces uniform: pack all of them or unpack all of them."
        )
    if geo.findPrimAttrib("name") is None:
        raise ValueError(
            f"The polygons of {path} have no name prim attribute, so pieces cannot be separated. "
            f"Bullet splits pieces by name. Pass rbdmaterialfracture/voronoifracture output, "
            f"or add the attribute with a name SOP."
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
        "The pieces have no name attribute. Bullet tells pieces apart by name. "
        "Turn on Create Name Attribute in assemble."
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

# 실측(Houdini 22.0.368, rbdconstraintproperties): 조각(assemble 출력)을 입력 0
# 에, connectadjacentpieces 출력을 입력 1("Constraint Geometry")에 물리고
# 기본 파라미터로 두면 - UI 페인트 없이도 - 출력 1("Constraint Geometry")에
# 제약 프림이 그대로 나온다. constrainttype=glue(기본) 면 constraint_name="Glue"
# 와 프림 어트리뷰트 strength/propagate_rate/propagationiterations/
# impulse_halflife 가 함께 실린다. hard 면 constraint_name="Hard" 와
# cfm/erp/constraint_type/numiterations/disablecollisions, soft 면
# constraint_name="Soft" 와 stiffness/dampingratio/numiterations/
# enableplasticity/enableangular... 가 실린다. 점 name(조각 연결)도 출력 1에
# 그대로 남아 있다 - 지워지지 않는다. (이전 버전의 "파라미터만으로는 안 채워진다"·
# "Constraint Geometry 출력이 점 name 을 지운다" 는 주장은 잘못 측정한 것이었다 -
# 입력을 0 하나에만 물리고 입력 1(Constraint Geometry)을 비워 둔 채 테스트해서
# 프림이 하나도 안 나온 것뿐이었다.)
CONSTRAINT_NAME_ATTRIB = "constraint_name"

# 제약의 종류(glue/hard/soft/커스텀)를 나타내는 문자열 어트리뷰트 이름 후보.
# constraint_name 이 정식 계약이다 - 이게 없으면 Bullet RBD Solver 가 쿡 에러로
# "Missing constraint_name primitive attribute on constraints" 를 낸다. 프림
# "name" 으로의 폴백은 코드로 직접 제약을 짓는 셋업(wrangle 로 s@constraint_name
# 대신 s@name 을 거는 경우 등)을 겨냥한 것이지만, rbdconstraintsfromlines/
# rbdconstraintsfromrules 가 실제로 이 폴백에 해당하는 값을 채우는지는 확인하지
# 못했다 - 기본 파라미터로 두 노드를 실측해 보니 출력 1(Constraint Geometry)에
# name 도 constraint_name 도 없었다(rbdconstraintsfromlines 는 어트리뷰트가
# 아예 없었고, rbdconstraintsfromrules 는 restlength 뿐이었다). 그래서
# constraint_type_values 는 이 폴백을 쓸 때 "조각 이름을 제약 종류로 오인할 수
# 있다"는 힌트를 함께 낸다 - 확정 검증 전까지는 결과를 그대로 믿지 않는다.
CONSTRAINT_TYPE_ATTRIBS = (CONSTRAINT_NAME_ATTRIB, "name")

# 제약 하나의 강도(strength). 실측: glue 제약(rbdconstraintproperties 기본값)은
# 프림 어트리뷰트 "strength" 를 직접 싣는다 - 파라미터로만 존재하는 게 아니다.
# hard/soft 제약은 이름이 다른 파라미터(cfm/erp, stiffness/dampingratio)를 쓴다 -
# TYPE_PARAM_ATTRIBS 참고.
CONSTRAINT_STRENGTH_ATTRIBS = ("strength",)

# constraint_name 값(소문자)별로 강도를 나타내는 프림 어트리뷰트 이름들. 전부
# rbdconstraintproperties 의 constrainttype=glue/hard/soft 출력(1번, Constraint
# Geometry)에서 실측(Houdini 22.0.368).
TYPE_PARAM_ATTRIBS: dict[str, tuple[str, ...]] = {
    "glue": ("strength", "propagate_rate"),
    "hard": ("cfm", "erp"),
    "soft": ("stiffness", "dampingratio"),
}


def _string_attrib_values(geo: hou.Geometry, owner: str, name: str) -> list[str] | None:
    if owner == "prim":
        if geo.findPrimAttrib(name) is None:
            return None
        return list(geo.primStringAttribValues(name))
    if geo.findPointAttrib(name) is None:
        return None
    return list(geo.pointStringAttribValues(name))


def constraint_type_values(geo: hou.Geometry) -> tuple[str, list[str], bool] | None:
    """제약마다 종류 문자열을 담은 프림 어트리뷰트를 찾는다. 못 찾으면 None.

    프림에서만 찾는다 - 점에서는 안 본다. 제약 지오메트리의 점 "name" 은 거의
    항상 조각 연결(어느 조각과 어느 조각을 잇는지)이지 제약 종류가 아니다.
    여기서 점까지 뒤지면 조각 이름을 제약 종류로 오인하게 된다(실측 - 이 버그를
    실제로 밟았다).

    세 번째 값은 폴백(프림 "name") 을 썼는지다 - True 면 constraint_name 이
    없어 "name" 으로 대신했다는 뜻이고, 이 폴백은 rbdconstraintsfromlines/
    rbdconstraintsfromrules 에서 검증되지 않았다(CONSTRAINT_TYPE_ATTRIBS 주석
    참고) - 호출부가 힌트를 달아야 한다.
    """
    for name in CONSTRAINT_TYPE_ATTRIBS:
        values = _string_attrib_values(geo, "prim", name)
        if values is not None:
            return name, values, name != CONSTRAINT_NAME_ATTRIB
    return None


def _attrib_values_at(geo: hou.Geometry, attrib: str, idx: numpy.ndarray) -> numpy.ndarray | None:
    if geo.findPrimAttrib(attrib) is None:
        return None
    return numpy.asarray(geo.primFloatAttribValues(attrib), dtype=numpy.float64)[idx]


def infer_constraint_type(geo: hou.Geometry, name: str, idx: numpy.ndarray) -> str | None:
    """constraint_name 값 하나가 실제로 glue/hard/soft 중 무엇인지 정한다.

    rbdconstraintproperties 는 glue_constraintname/hard_constraintname/
    soft_constraintname 으로 이름을 바꿀 수 있어(실측) 이름만으로는 모른다.
    이름이 glue/hard/soft 면 그대로 믿고, 아니면 실린 파라미터로 가른다 -
    합친(merge) 지오메트리에서는 다른 종류의 어트리뷰트도 기본값 0 으로 존재하므로
    존재 여부가 아니라 그 프림들에서 0 이 아닌 값이 있는지로 본다.
    strength → glue, stiffness/dampingratio → soft, cfm/erp → hard.
    어느 것도 아니면 None(커스텀).
    """
    lowered = name.lower()
    if lowered in TYPE_PARAM_ATTRIBS:
        return lowered
    for type_name in ("glue", "soft", "hard"):
        for attrib in TYPE_PARAM_ATTRIBS[type_name]:
            values = _attrib_values_at(geo, attrib, idx)
            if values is not None and values.size and numpy.any(values != 0):
                return type_name
    return None


def constraint_type_indices(type_values: list[str]) -> dict[str, numpy.ndarray]:
    by_type: dict[str, list[int]] = {}
    for i, value in enumerate(type_values):
        by_type.setdefault(value, []).append(i)
    return {k: numpy.asarray(v, dtype=numpy.int64) for k, v in by_type.items()}


def constraint_param_distributions(
    geo: hou.Geometry, type_attrib: str, type_values: list[str]
) -> dict[str, dict[str, Any]]:
    """constraint_name 값별로 추정 종류(inferred_type)와 그 종류의 파라미터 분포를 낸다.

    종류는 infer_constraint_type 으로 정한다 - 이름을 바꾼 hard 제약("wall_hard")도
    cfm/erp 로 hard 로 잡힌다. 종류를 못 정하면 inferred_type=None 이고 파라미터는
    비운다. type_attrib 이 constraint_name 이 아니면(name 폴백) 값이 실제 종류
    이름과 안 맞을 수 있어 통째로 비운다.
    """
    if type_attrib != CONSTRAINT_NAME_ATTRIB:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for type_name, idx in constraint_type_indices(type_values).items():
        inferred = infer_constraint_type(geo, type_name, idx)
        params: dict[str, dict[str, float] | None] = {}
        for attrib in TYPE_PARAM_ATTRIBS.get(inferred or "", ()):
            values = _attrib_values_at(geo, attrib, idx)
            params[attrib] = None if values is None else _percentiles(values)
        out[type_name] = {"inferred_type": inferred, **params}
    return out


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
            "The constraint geometry points have no name, so it is unknown which piece each constraint attaches to. "
            "Pass the output of connectadjacentpieces or the constraint output (1) of RBD Constraint Properties."
        )
    point_names = geo.pointStringAttribValues("name")
    counts: dict[str, int] = {}
    for prim in geo.prims():
        for vertex in prim.vertices():
            key = point_names[vertex.point().number()]
            counts[key] = counts.get(key, 0) + 1
    return counts
