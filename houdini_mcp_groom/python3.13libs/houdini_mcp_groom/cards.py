"""Measure how well hair cards cover the source strands.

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
                f"The card mesh has no int prim attribute '{card_attrib}'. "
                f"Existing int prim attributes: {available or 'none'}. "
                f"Leave card_attrib empty to treat each connected polygon piece as one card."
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
    """Measure how well a hair-card mesh covers the source strands (distance statistics, coverage).

    For every strand point, the nearest distance to the card surface is measured in VEX.
    Returns the distance distribution, the share of samples and strands within the
    tolerance, cards that received no strand, and cards with a large mean distance. With
    a skin, also counts flipped cards (facing the skin). No node is created in the scene.
    Use it to compare different card counts on the same criteria.

    Args:
        cards_path: Path of the SOP that outputs the card polygon mesh, e.g. /obj/haircard/cards_out.
        strands_path: Path of the SOP that outputs the source strands (curves).
        tolerance: Distance (scene units) within which a strand counts as covered.
            Default: 1% of the strands bbox diagonal.
        card_attrib: Int prim attribute holding the card number. Default: each connected
            polygon piece is one card.
        skin_path: Path of the head (skin) mesh SOP. If given, cards facing the skin are counted.
    """
    _, cards = geometry_at(cards_path)
    _, strands = geometry_at(strands_path)
    if cards.primCount() == 0:
        raise ValueError(f"{cards_path} has no card polygons. Pass a node that outputs the card mesh.")
    if strands.pointCount() == 0:
        raise ValueError(f"{strands_path} has no strand points. Pass a node that outputs curves.")
    if tolerance is not None and tolerance <= 0:
        raise ValueError(f"tolerance must be greater than 0: {tolerance}. Omit it to use 1% of the bbox diagonal.")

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
            raise ValueError(f"{skin_path} has no skin polygons. Pass the head mesh SOP.")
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
            "More than 10% of samples are uncovered. Add more cards or widen them."
        )
    if unused.size:
        hints.append("Some cards received no strands: there are too many cards or they float away from the hair.")
    if result.get("flipped_cards", {}).get("count"):
        hints.append("Flip the winding of flipped cards with a Reverse SOP.")
    if hints:
        result["hint"] = " ".join(hints)
    return result
