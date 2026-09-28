"""RBD 제약(constraint) 지오메트리를 읽는다 - glue/hard/soft 를 실제로 가른다.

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
    """RBD 제약 지오메트리를 종류·강도·조각별 연결 수로 요약한다.

    `rbd_piece_stats` 의 constraints 인자는 조각마다 제약이 몇 개 걸렸는지만
    준다 - 이 툴은 한 걸음 더 들어가 **어떤 종류**(glue/hard/soft/custom)가
    몇 개인지, 종류에 맞는 파라미터(강도 등)의 분포를 함께 준다. 제약이 전부
    'glue' 라고 가정하지 않는다 - 실제 constraint_name 어트리뷰트 값을 그대로
    센다.

    RBD Constraint Properties(rbdconstraintproperties) 를 쓴다면 조각을 입력 0,
    제약 지오메트리(connectadjacentpieces 등의 출력)를 입력 1 에 물리고, **출력
    1**("Constraint Geometry")을 이 툴의 path/output 으로 주세요. 기본 파라미터
    만으로도(UI 페인트 없이) constraint_name·strength(glue) 또는 cfm/erp(hard)
    또는 stiffness/dampingratio(soft) 가 그 출력에 실제로 실립니다.

    다음을 잡는다.
    - soft/hard 제약만 있는데 'glue' 로 오해하는 것: 제약 종류별 개수를 그대로
      보여준다.
    - 제약 종류 어트리뷰트가 아예 없는 셋업: constraint_name 이 없으면 원인을
      알려 준다. 프림 "name" 으로 대신 세운 경우(폴백)에는 조각 이름을 제약
      종류로 오인했을 수 있다고 함께 경고한다 - 이 폴백은 검증되지 않았다.
    - 종류별 파라미터가 지오메트리에 없는 것과 진짜로 약한 것을 구분: glue
      제약인데 strength 어트리뷰트가 없으면 - 대부분의 glue 는 RBD Constraint
      Properties 출력에 strength 를 직접 싣는다 - 정상이 아니라 RBD Constraint
      Properties 를 거치지 않았을 가능성으로 보고한다.

    params_by_type 은 constraint_name 값마다 inferred_type(glue/hard/soft/None)
    을 함께 준다. rbdconstraintproperties 는 제약 이름을 바꿀 수 있으므로(예:
    "wall_hard") 이름이 glue/hard/soft 가 아니면 실린 파라미터로 종류를 정한다 -
    strength→glue, stiffness/dampingratio→soft, cfm/erp→hard. 최상위 strength 는
    glue 로 판정된 프림만으로 잰다(strength_scope="glue") - 합친 지오메트리의
    hard/soft 프림에 생기는 기본값 0 이 분포를 끌어내리지 않게 한다.

    조각별 연결 수(per_piece)는 point name 이 있어야 나온다. constraint_name 은
    있어도 point name 이 없는 단계를 줄 수 있다 - 그럴 땐 per_piece 가 None 이고
    hints 에 어느 단계를 다시 주면 되는지 적힌다. 종류·강도 결과는 그래도 남는다.

    Args:
        path: 제약을 내는 SOP. 예: rbdconstraintproperties(출력 1),
            connectadjacentpieces, constraint_name 을 건 wrangle,
            dopimport(Constraint Network 데이터).
        output: path 노드의 출력 번호. RBD Constraint Properties 는 1.
        limit: 조각별 연결 수 목록에 담을 조각 수. 최대 50.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    total = geo.intrinsicValue("primitivecount")
    if total == 0:
        raise ValueError(
            f"{path} 의 {output}번 출력에 제약 프림이 없습니다. connectadjacentpieces 나 "
            f"RBD Constraint Properties 의 제약 출력을 주세요."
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
            "제약 종류 어트리뷰트(constraint_name 또는 name)가 없습니다. Bullet RBD "
            "Solver 는 constraint_name 이 없으면 쿡 에러를 냅니다 - RBD Constraint "
            "Properties 의 출력 1(Constraint Geometry)을 거쳤는지 확인하세요."
        )
    else:
        attrib_name, values, is_fallback = type_found
        by_type: dict[str, int] = {}
        for value in values:
            key = value if value else "(빈 문자열)"
            by_type[key] = by_type.get(key, 0) + 1
        result["type_attribute"] = attrib_name
        result["type_attribute_is_fallback"] = is_fallback
        result["by_type"] = dict(sorted(by_type.items(), key=lambda item: -item[1]))
        result["params_by_type"] = constraint_param_distributions(geo, attrib_name, values)
        if is_fallback:
            hints.append(
                f"constraint_name 이 없어 프림 {attrib_name!r} 을 제약 종류로 대신 "
                f"썼습니다 - 이 폴백은 검증되지 않았습니다. 조각 지오메트리를 그대로 "
                f"준 경우라면 조각 이름이 제약 종류로 잘못 보일 수 있습니다."
            )
        if len(by_type) == 1:
            only = next(iter(by_type))
            hints.append(f"제약이 전부 {attrib_name}={only!r} 하나뿐입니다. 다른 종류를 섞을 계획이었다면 확인하세요.")
        for type_name, entry in result["params_by_type"].items():
            inferred = entry.get("inferred_type")
            if inferred is None:
                hints.append(
                    f"constraint_name={type_name!r} 은 glue/hard/soft 어느 파라미터도 실려 있지 "
                    f"않아 종류를 정하지 못했습니다(커스텀). 파라미터 분포는 비웠습니다."
                )
            elif inferred == "glue" and not entry.get("strength"):
                hints.append(
                    f"glue 제약({type_name!r})인데 strength 어트리뷰트가 지오메트리에 없습니다 - "
                    "RBD Constraint Properties 출력(1번)에서는 보통 strength 가 실립니다. "
                    "이 지오메트리가 그 노드를 거치지 않았을 가능성이 있습니다."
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
            f"조각별 연결 수는 못 읽었습니다: {exc} connectadjacentpieces 의 출력처럼 "
            f"point name 이 남아 있는 단계에서 이 툴을 다시 부르면 됩니다."
        )
    else:
        counts = numpy.array(list(per_piece.values()), dtype=float) if per_piece else numpy.zeros(0)
        order = sorted(per_piece.items(), key=lambda item: item[1])
        result["per_piece"] = {
            "distribution": _percentiles(counts),
            "fewest": [{"name": name, "constraints": count} for name, count in order[:limit]],
        }

    if not hints:
        hints.append("제약 구성에서 눈에 띄는 문제는 없습니다.")
    result["hints"] = hints
    return result
