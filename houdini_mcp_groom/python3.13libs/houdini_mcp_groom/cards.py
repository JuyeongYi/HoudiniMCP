"""헤어 카드가 원본 스트랜드를 얼마나 덮는지 잰다.

어떤 방법(Hair Card Generate, 헤어 카드 HDA, 손으로 만든 카드)으로 만든 카드든
같은 수치로 비교한다. 스트랜드 샘플마다 카드 표면까지의 최근접 거리를 VEX
`xyzdist` 가 잰다(카드 메시의 가속 구조를 쓴다). 파이썬은 numpy 로 요약만 한다.

카드 하나 = 연결된 폴리곤 덩어리. 카드 번호 어트리뷰트가 없으면 Connectivity
동사로 매긴다.
"""

from __future__ import annotations

from typing import Any

import hou
import numpy

from houdini_mcp import tool

from ._common import (
    MAX_SAMPLES,
    check_attrib_name,
    distribution,
    geometry_at,
    point_floats,
    point_ints,
    prim_floats,
    prim_ints,
    run_vex,
)

CARD_ATTRIB = "__hair_card"
"""카드 번호를 새로 매길 때 쓰는 임시 프림 어트리뷰트(사본에만 생긴다)."""

DEFAULT_TOLERANCE_RATIO = 0.01
"""tolerance 를 주지 않으면 스트랜드 bbox 대각선의 1% 를 덮임 기준으로 쓴다."""

WORST_CARDS = 5
"""평균 거리가 큰 카드를 몇 장 보여줄지."""

# 스트랜드 점마다: 카드 표면까지 거리와 가장 가까운 카드 번호.
_POINT_VEX = """
int hit;
vector huv;
f@__hair_d = xyzdist(1, @P, hit, huv);
i@__hair_card = hit >= 0 ? prim(1, "{card}", hit) : -1;
"""

# 가닥마다: 소속 점 거리의 최대·평균.
_STRAND_VEX = """
int pts[] = primpoints(0, @primnum);
float worst = 0, total = 0;
foreach (int p; pts) {
    float d = point(0, "__hair_d", p);
    worst = max(worst, d);
    total += d;
}
f@__hair_dmax = worst;
f@__hair_dmean = len(pts) > 0 ? total / len(pts) : 0;
"""

# 카드 폴리곤마다: 기하 노멀이 가장 가까운 스킨 면의 노멀과 반대를 보는가.
# Houdini 는 시계 방향 감기가 앞면이고 prim_normal 도 같은 규약이므로, 카드와 스킨을
# 같은 식으로 재면 비교가 맞다.
_FLIP_VEX = """
vector c = primuv(0, "P", @primnum, {0.5, 0.5, 0});
vector n = prim_normal(0, @primnum, 0.5, 0.5);
int sp;
vector suv;
xyzdist(1, c, sp, suv);
vector sn = prim_normal(1, sp, suv.x, suv.y);
i@__hair_flip = dot(n, sn) < 0 ? 1 : 0;
"""


def _card_ids(cards: hou.Geometry, card_attrib: str | None) -> tuple[hou.Geometry, str]:
    """카드 번호 어트리뷰트가 있는 사본과 그 이름."""
    if card_attrib is not None:
        check_attrib_name(card_attrib, "card_attrib")
        attrib = cards.findPrimAttrib(card_attrib)
        if attrib is None or attrib.dataType() != hou.attribData.Int or attrib.size() != 1:
            available = [a.name() for a in cards.primAttribs() if a.dataType() == hou.attribData.Int]
            raise ValueError(
                f"카드 메시에 int 프림 어트리뷰트 '{card_attrib}' 가 없습니다. "
                f"있는 int 프림 어트리뷰트: {available or '없음'}. "
                f"card_attrib 을 비우면 연결된 폴리곤 덩어리를 카드 하나로 봅니다."
            )
        return cards, card_attrib
    verb = hou.sopNodeTypeCategory().nodeVerb("connectivity")
    # connecttype 1 = prim (메뉴: point, prim)
    verb.setParms({"connecttype": 1, "attribname": CARD_ATTRIB})
    out = hou.Geometry()
    verb.execute(out, [cards])
    return out, CARD_ATTRIB


@tool()
def card_fit_report(
    cards_path: str,
    strands_path: str,
    tolerance: float | None = None,
    card_attrib: str | None = None,
    skin_path: str | None = None,
) -> dict[str, Any]:
    """헤어 카드 메시가 원본 스트랜드를 얼마나 덮는지(거리 통계·커버리지)를 잰다.

    스트랜드 점마다 카드 표면까지의 최근접 거리를 VEX 로 재고, 거리 분포, 기준 거리
    안에 드는 샘플·가닥 비율, 스트랜드를 하나도 받지 못한 카드, 평균 거리가 큰
    카드를 돌려준다. 스킨을 주면 스킨 쪽을 보는(뒤집힌) 카드 수도 센다. 씬에 노드를
    만들지 않는다. 카드 수를 바꿔 가며 같은 기준으로 비교할 때 쓴다.

    Args:
        cards_path: 카드 폴리곤 메시를 내는 SOP 경로. 예: /obj/haircard/cards_out
        strands_path: 원본 스트랜드(커브)를 내는 SOP 경로.
        tolerance: 이 거리 안이면 덮였다고 본다(씬 단위). 생략하면 스트랜드
            bbox 대각선의 1%.
        card_attrib: 카드 번호가 든 int 프림 어트리뷰트. 생략하면 연결된 폴리곤
            덩어리 하나를 카드 하나로 본다.
        skin_path: 두상(스킨) 메시 SOP 경로. 주면 스킨 쪽을 향한 카드를 센다.
    """
    _, cards = geometry_at(cards_path)
    _, strands = geometry_at(strands_path)
    if cards.primCount() == 0:
        raise ValueError(f"{cards_path} 에 카드 폴리곤이 없습니다. 카드 메시를 내는 노드를 주세요.")
    if strands.pointCount() == 0:
        raise ValueError(f"{strands_path} 에 스트랜드 점이 없습니다. 커브를 내는 노드를 주세요.")
    if tolerance is not None and tolerance <= 0:
        raise ValueError(f"tolerance 는 0 보다 커야 합니다: {tolerance}. 생략하면 bbox 의 1% 를 씁니다.")

    cards, attrib = _card_ids(cards, card_attrib)

    measured = run_vex(_POINT_VEX.replace("{card}", attrib), [strands, cards], "point")
    distance = point_floats(measured, "__hair_d")
    nearest_card = point_ints(measured, "__hair_card")

    bbox = strands.boundingBox()
    diagonal = float(bbox.sizevec().length())
    if tolerance is None:
        tolerance = diagonal * DEFAULT_TOLERANCE_RATIO
        tolerance_source = "1% of strands bbox diagonal"
    else:
        tolerance = float(tolerance)
        tolerance_source = "given"

    result: dict[str, Any] = {
        "cards_path": cards_path,
        "strands_path": strands_path,
        "tolerance": tolerance,
        "tolerance_source": tolerance_source,
        "strand_samples": int(distance.size),
        "distance": distribution(distance),
        "sample_coverage": float((distance <= tolerance).mean()),
    }

    if strands.primCount() > 0:
        per_strand = run_vex(_STRAND_VEX, [measured], "prim")
        worst = prim_floats(per_strand, "__hair_dmax")
        result["strands"] = int(worst.size)
        result["strand_coverage"] = float((worst <= tolerance).mean())
        result["strand_max_distance"] = distribution(worst)
        result["strand_mean_distance"] = distribution(prim_floats(per_strand, "__hair_dmean"))

    # 카드 번호를 0..n-1 로 모은다. 사용자 어트리뷰트는 번호가 띄엄띄엄일 수 있다.
    card_of_prim = prim_ints(cards, attrib)
    card_values, card_index_of_prim = numpy.unique(card_of_prim, return_inverse=True)
    card_count = int(card_values.size)
    hit = nearest_card >= 0
    hit_index = numpy.searchsorted(card_values, nearest_card[hit])
    samples_per_card = numpy.bincount(hit_index, minlength=card_count)
    distance_per_card = numpy.bincount(hit_index, weights=distance[hit], minlength=card_count)
    with numpy.errstate(invalid="ignore", divide="ignore"):
        mean_per_card = distance_per_card / samples_per_card
    unused = numpy.nonzero(samples_per_card == 0)[0]

    used = numpy.nonzero(samples_per_card > 0)[0]
    worst_order = used[numpy.argsort(-mean_per_card[used])][:WORST_CARDS]
    result.update({
        "cards": card_count,
        "card_polygons": cards.primCount(),
        "card_attrib": card_attrib or "(connectivity)",
        "samples_per_card": distribution(samples_per_card.astype(numpy.float64)),
        "unused_cards": {
            "count": int(unused.size),
            "samples": [int(card_values[i]) for i in unused[:MAX_SAMPLES]],
        },
        "worst_cards": [
            {
                "card": int(card_values[i]),
                "mean_distance": float(mean_per_card[i]),
                "samples": int(samples_per_card[i]),
            }
            for i in worst_order
        ],
    })

    if skin_path is not None:
        _, skin = geometry_at(skin_path)
        if skin.primCount() == 0:
            raise ValueError(f"{skin_path} 에 스킨 폴리곤이 없습니다. 두상 메시 SOP 을 주세요.")
        flipped_prims = prim_ints(run_vex(_FLIP_VEX, [cards, skin], "prim"), "__hair_flip")
        # 카드의 폴리곤 과반이 스킨 쪽을 보면 그 카드를 뒤집혔다고 본다.
        flip_votes = numpy.bincount(card_index_of_prim, weights=flipped_prims, minlength=card_count)
        polys = numpy.bincount(card_index_of_prim, minlength=card_count)
        flipped = numpy.nonzero(flip_votes * 2 > polys)[0]
        result["flipped_cards"] = {
            "count": int(flipped.size),
            "samples": [int(card_values[i]) for i in flipped[:MAX_SAMPLES]],
            "rule": "majority of card polygons face the nearest skin normal's opposite side",
        }

    hints: list[str] = []
    if result["sample_coverage"] < 0.9:
        hints.append(
            "덮이지 않은 샘플이 10% 넘습니다. 카드 수를 늘리거나 폭 여유를 키우세요."
        )
    if unused.size:
        hints.append("스트랜드를 받지 못한 카드가 있습니다. 카드 수가 과하거나 카드가 떠 있습니다.")
    if result.get("flipped_cards", {}).get("count"):
        hints.append("뒤집힌 카드는 Reverse SOP 으로 감기를 바꾸세요.")
    if hints:
        result["hint"] = " ".join(hints)
    return result
