"""Read RBD constraint geometry: tells glue/hard/soft apart, with strength and per-piece counts.

`diagnose.rbd_piece_stats` 가 지금까지 모든 제약을 뭉뚱그려 'glue' 로 세던 것을
고치는 툴이다(2026-09-28 감사 RBD-01). 제약 하나하나의 **종류**(glue/hard/soft/
custom)와 강도 등 종류별 파라미터 분포, 조각별 연결 수를 준다.

실측 메모 (Houdini 22.0.368, rbdconstraintproperties)
- 정식 계약은 다음과 같다: 조각(assemble 등의 출력)을 입력 0 에, 제약 지오메트리
  (connectadjacentpieces 등의 출력)를 입력 1("Constraint Geometry")에 물린다.
  결과는 **출력 1**("Constraint Geometry")에서 읽는다 - 출력 0 은 그냥 조각을
  통과시킨 것뿐이다.
- 기본 파라미터만으로도(UI 페인트 없이) 출력 1 에 제약 프림이 그대로 나온다.
  `constraint_name` 프림 문자열 어트리뷰트가 정식 계약이다 - 이게 없으면 Bullet
  RBD Solver DOP 이 쿡 에러로 "Missing constraint_name primitive attribute on
  constraints" 를 낸다. constrainttype=glue(기본)면 `constraint_name="Glue"` 와
  프림 어트리뷰트 `strength`/`propagate_rate` 가 함께 실린다 - **강도는 파라미터
  뿐 아니라 지오메트리에도 있다.** hard 면 `constraint_name="Hard"` 와
  `cfm`/`erp`, soft 면 `constraint_name="Soft"` 와 `stiffness`/`dampingratio` 가
  실린다.
- 점 name(조각 연결)도 출력 1 에 그대로 남아 있다 - 지워지지 않는다.
- 조각 연결(point "name")이 다른 후처리 단계(예: name 을 지우는 attribdelete)를
  거치면 없어질 수 있다 - 하나가 없다고 나머지 결과까지 버리지 않는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import numpy

from houdini_mcp import tool

from ._common import (
    MAX_LIMIT,
    _geometry,
    _percentiles,
    _require_sop,
    constraint_counts_per_piece,
    constraint_param_distributions,
    constraint_strength_values,
    constraint_type_indices,
    constraint_type_values,
)


@tool()
def rbd_constraint_stats(path: str, output: int = 0, limit: int = 10) -> dict[str, Any]:
    """Summarize RBD constraint geometry by kind, strength, and per-piece connection count.

    The constraints argument of `rbd_piece_stats` only gives how many constraints each
    piece has. This tool goes further: how many constraints of **each kind**
    (glue/hard/soft/custom) there are, plus the distribution of the parameters for that
    kind (strength etc.). It never assumes every constraint is 'glue'; it counts the
    actual constraint_name attribute values.

    With RBD Constraint Properties (rbdconstraintproperties), wire pieces into input 0
    and the constraint geometry (e.g. connectadjacentpieces output) into input 1, then
    pass **output 1** ("Constraint Geometry") as this tool's path/output. Even with
    default parameters (no UI painting), that output carries constraint_name plus
    strength (glue), cfm/erp (hard), or stiffness/dampingratio (soft).

    It catches:
    - Soft/hard-only setups misread as 'glue': the count per constraint kind is shown as is.
    - Setups with no constraint-kind attribute: if constraint_name is missing, it says why.
      If prim "name" was used instead (fallback), it also warns that piece names may be
      mistaken for constraint kinds; this fallback is unverified.
    - Missing vs genuinely weak kind parameters: a glue constraint with no strength
      attribute (most glue from RBD Constraint Properties carries strength) is reported as
      likely not having gone through RBD Constraint Properties, not as normal.

    params_by_type gives each constraint_name value an inferred_type (glue/hard/soft/None).
    rbdconstraintproperties can rename constraints (e.g. "wall_hard"), so when the name is
    not glue/hard/soft, the kind is decided from the parameters present: strength -> glue,
    stiffness/dampingratio -> soft, cfm/erp -> hard. The top-level strength is measured
    over glue-classified prims only (strength_scope="glue"), so the default 0 that hard/soft
    prims get in merged geometry does not drag the distribution down.

    Per-piece counts (per_piece) need a point name. A stage may have constraint_name but no
    point name; then per_piece is None and hints says which stage to pass instead. Kind and
    strength results still stand.

    Args:
        path: SOP that outputs the constraints, e.g. rbdconstraintproperties (output 1),
            connectadjacentpieces, a wrangle that sets constraint_name,
            dopimport (Constraint Network data).
        output: Output number of the path node. 1 for RBD Constraint Properties.
        limit: Number of pieces in the per-piece connection list. Max 50.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    total = geo.intrinsicValue("primitivecount")
    if total == 0:
        raise ValueError(
            f"Output {output} of {path} has no constraint prims. Pass connectadjacentpieces "
            f"or the constraint output of RBD Constraint Properties."
        )

    result: dict[str, Any] = {"path": node.path(), "output": output, "constraints": int(total)}

    hints: list[str] = []
    type_found = constraint_type_values(geo)
    if type_found is None:
        result["type_attribute"] = None
        result["type_attribute_is_fallback"] = None
        result["by_type"] = {}
        result["params_by_type"] = {}
        hints.append(
            "No constraint-kind attribute (constraint_name or name). The Bullet RBD "
            "Solver raises a cook error without constraint_name; check that the geometry "
            "went through output 1 (Constraint Geometry) of RBD Constraint Properties."
        )
    else:
        attrib_name, values, is_fallback = type_found
        by_type: dict[str, int] = {}
        for value in values:
            key = value if value else "(empty string)"
            by_type[key] = by_type.get(key, 0) + 1
        result["type_attribute"] = attrib_name
        result["type_attribute_is_fallback"] = is_fallback
        result["by_type"] = dict(sorted(by_type.items(), key=lambda item: -item[1]))
        result["params_by_type"] = constraint_param_distributions(geo, attrib_name, values)
        if is_fallback:
            hints.append(
                f"constraint_name is missing, so prim {attrib_name!r} was used as the "
                f"constraint kind instead; this fallback is unverified. If you passed piece "
                f"geometry as is, piece names may show up as bogus constraint kinds."
            )
        if len(by_type) == 1:
            only = next(iter(by_type))
            hints.append(f"All constraints share the single value {attrib_name}={only!r}. Check this if you planned to mix kinds.")
        for type_name, entry in result["params_by_type"].items():
            inferred = entry.get("inferred_type")
            if inferred is None:
                hints.append(
                    f"constraint_name={type_name!r} carries no glue/hard/soft parameters, "
                    f"so its kind could not be decided (custom). The parameter distribution is left empty."
                )
            elif inferred == "glue" and not entry.get("strength"):
                hints.append(
                    f"Glue constraint ({type_name!r}) has no strength attribute in the geometry; "
                    "output 1 of RBD Constraint Properties normally carries strength. "
                    "This geometry may not have gone through that node."
                )

    # 최상위 strength 는 glue 프림만으로 잰다. glue 와 hard/soft 를 합친 지오메트리
    # 에서는 hard/soft 프림에도 strength 가 기본값 0 으로 생겨 분포가 약한 glue 처럼
    # 아래로 끌린다. 종류를 모를 때(constraint_name 없음)만 전체 프림으로 잰다.
    strength_found = constraint_strength_values(geo)
    result["strength_scope"] = None
    if strength_found is None:
        result["strength_attribute"] = None
        result["strength"] = None
    else:
        attrib_name, values = strength_found
        result["strength_attribute"] = attrib_name
        glue_names = [
            name for name, entry in result["params_by_type"].items()
            if entry.get("inferred_type") == "glue"
        ]
        if type_found is not None and not type_found[2] and len(values) == total:
            indices = constraint_type_indices(type_found[1])
            picked = [indices[name] for name in glue_names]
            glue_idx = numpy.concatenate(picked) if picked else numpy.zeros(0, dtype=numpy.int64)
            result["strength"] = _percentiles(values[glue_idx])
            result["strength_scope"] = "glue"
        else:
            result["strength"] = _percentiles(values)
            result["strength_scope"] = "all"

    # 조각 연결(point "name")은 constraint_name 과 다른 지오메트리 단계에서만
    # 살아있는 경우가 있다 - 예를 들어 point name 을 지우는 후처리(attribdelete)를
    # 거치면 없어진다. 하나가 없다고 나머지 결과까지 버리지 않는다.
    try:
        per_piece = constraint_counts_per_piece(geo)
    except ValueError as exc:
        result["per_piece"] = None
        hints.append(
            f"Could not read per-piece connection counts: {exc} Call this tool again on a stage "
            f"that still has the point name, like the output of connectadjacentpieces."
        )
    else:
        counts = numpy.array(list(per_piece.values()), dtype=float) if per_piece else numpy.zeros(0)
        order = sorted(per_piece.items(), key=lambda item: item[1])
        result["per_piece"] = {
            "distribution": _percentiles(counts),
            "fewest": [{"name": name, "constraints": count} for name, count in order[:limit]],
        }

    if not hints:
        hints.append("No notable problems in the constraint setup.")
    result["hints"] = hints
    return result
