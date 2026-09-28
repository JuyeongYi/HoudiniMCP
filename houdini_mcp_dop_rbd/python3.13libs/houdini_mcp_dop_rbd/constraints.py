"""RBD 제약(constraint) 지오메트리를 읽는다 - glue/hard/soft 를 실제로 가른다.

`diagnose.rbd_piece_stats` 가 지금까지 모든 제약을 뭉뚱그려 'glue' 로 세던 것을
고치는 툴이다(2026-09-28 감사 RBD-01). 제약 하나하나의 **종류**(glue/hard/soft/
custom)와 강도(strength) 분포, 조각별 연결 수를 준다.

실측 메모 (Houdini 22.0.368)
- `constraint_name` 프림 문자열 어트리뷰트가 정식 계약이다 - 이게 없으면 Bullet
  RBD Solver DOP 이 쿡 에러로 "Missing constraint_name primitive attribute on
  constraints" 를 낸다.
- RBD Constraint Properties 노드는 UI 에서 실제로 페인트한 edit 이 있어야
  constraint_name 을 채운다 - action=Set, usegroups+group1="*" 까지 걸어도 파라미터
  만으로는 프림이 하나도 채워지지 않았다(실측, doptoolutils 의 셸프 매크로 의존과
  같은 문제 - dop/_common.py 참고). 코드로 만드는 셋업은 대신 wrangle 로
  `s@constraint_name = "glue";` 를 직접 걸거나 rbdconstraintsfromlines /
  rbdconstraintsfromrules 를 쓴다 - 이 둘은 같은 역할을 프림 어트리뷰트 `name` 으로
  담는다(실측).
- 강도(strength)는 대개 지오메트리에 없다. RBD Constraint Properties 노드의
  glue_strength 같은 파라미터가 constraint_name(또는 name) 값으로 묶인 제약
  네트워크 전체에 한 번에 건다. glue_strengthattribute 로 어트리뷰트를 지정한
  셋업만 지오메트리에 strength 를 싣는다. 없으면 그 노드의 파라미터를 보라고
  안내한다 - 지오메트리에 없는 걸 없다고만 하면 다음 행동을 알려 주지 못한다.
- 조각 연결(point "name")은 제약 종류 어트리뷰트와 다른 단계에서만 살아있을 수
  있다 - 예를 들어 원본 제약 프림에서 name/constraint_name 이 있는 점을 지우는
  후처리를 거치면 없어진다. 하나가 없다고 나머지 결과까지 버리지 않는다.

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
    _sig,
    constraint_counts_per_piece,
    constraint_strength_values,
    constraint_type_values,
)


@tool()
def rbd_constraint_stats(path: str, output: int = 0, limit: int = 10) -> dict[str, Any]:
    """RBD 제약 지오메트리를 종류·강도·조각별 연결 수로 요약한다.

    `rbd_piece_stats` 의 constraints 인자는 조각마다 제약이 몇 개 걸렸는지만
    준다 - 이 툴은 한 걸음 더 들어가 **어떤 종류**(glue/hard/soft/custom)가
    몇 개인지, 강도가 지오메트리에 있다면 그 분포를 함께 준다. 제약이 전부
    'glue' 라고 가정하지 않는다 - 실제 constraint_name(또는 name) 어트리뷰트
    값을 그대로 센다.

    다음을 잡는다.
    - soft/hard 제약만 있는데 'glue' 로 오해하는 것: 제약 종류별 개수를 그대로
      보여준다.
    - 제약 종류 어트리뷰트가 아예 없는 셋업: constraint_name/name 어느 쪽도
      없으면 원인을 알려 준다.
    - 강도가 지오메트리에 없는 것과 진짜로 약한 것을 구분: strength 어트리뷰트가
      없으면 '없음'이라고만 하지 않고 RBD Constraint Properties 노드의 파라미터를
      보라고 안내한다.

    조각별 연결 수(per_piece)는 point name 이 있어야 나온다. constraint_name 은
    있어도 point name 이 없는 단계를 줄 수 있다 - 그럴 땐 per_piece 가 None 이고
    hints 에 어느 단계를 다시 주면 되는지 적힌다. 종류·강도 결과는 그래도 남는다.

    Args:
        path: 제약을 내는 SOP. 예: connectadjacentpieces, constraint_name 을 건
            wrangle, rbdconstraintsfromlines, dopimport(Constraint Network
            데이터).
        output: path 노드의 출력 번호.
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
        result["by_type"] = {}
        hints.append(
            "제약 종류 어트리뷰트(constraint_name 또는 name)가 없습니다. Bullet RBD "
            "Solver 는 constraint_name 이 없으면 쿡 에러를 냅니다 - RBD Constraint "
            "Properties(또는 rbdconstraintsfromlines)를 거쳤는지 확인하세요."
        )
    else:
        attrib_name, values = type_found
        by_type: dict[str, int] = {}
        for value in values:
            key = value if value else "(빈 문자열)"
            by_type[key] = by_type.get(key, 0) + 1
        result["type_attribute"] = attrib_name
        result["by_type"] = dict(sorted(by_type.items(), key=lambda item: -item[1]))
        if len(by_type) == 1:
            only = next(iter(by_type))
            hints.append(f"제약이 전부 {attrib_name}={only!r} 하나뿐입니다. 다른 종류를 섞을 계획이었다면 확인하세요.")

    strength_found = constraint_strength_values(geo)
    if strength_found is None:
        result["strength_attribute"] = None
        result["strength"] = None
        hints.append(
            "강도(strength)가 지오메트리에 없습니다 - 보통 정상입니다. RBD Constraint "
            "Properties 노드의 glue_strength/hard_cfm/soft_stiffness 같은 파라미터가 "
            "constraint_name 값으로 묶인 네트워크 전체에 한 번에 걸립니다. 조각별로 "
            "다른 강도를 쓰려면 glue_strengthattribute 를 켜고 그 이름의 어트리뷰트를 "
            "먼저 만드세요."
        )
    else:
        attrib_name, values = strength_found
        result["strength_attribute"] = attrib_name
        result["strength"] = _percentiles(values)

    # 조각 연결(point "name")은 constraint_name/strength 와 다른 지오메트리
    # 단계에서 살아있는 경우가 흔하다 - 실측: rbdconstraintproperties 의
    # Constraint Geometry 출력은 constraint_name 은 갖지만 point name 은
    # 지운다(paint 스타일 노드라 지오메트리를 다시 쓴다). 하나가 없다고 나머지
    # 결과까지 버리지 않는다.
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
