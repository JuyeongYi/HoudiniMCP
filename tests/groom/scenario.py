"""houdini_mcp_groom 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/chop 과 같은 방식이다.

정답을 아는 지오메트리를 만들어 넣는다.

  - 길이 1, 8점 폴리라인 20가닥 (x 로 0.05 간격, 홀수 가닥은 z=0.05 로 띄움)
    + 길이 0 가닥 하나 + 점 하나짜리 가닥 하나
  - 스트랜드가 놓인 z=0 평면을 덮는 카드 한 장 + 멀리 떨어진(스트랜드를 못 받는)
    뒤집힌 카드 한 장 -> 커버리지 절반, 안 쓰인 카드 1, 뒤집힌 카드 1
  - guideinit -> guideprocess -> (null) -> hairclump -> hairgen 체인에서
    hairclump 의 Skin 을 원본에서, Skin VDB 를 guideinit 에서 다시 먹인다
    -> 위반 둘, 나머지 배선은 통과

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "GROOMTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""

STRANDS = 20
POINTS = 8
OFFSET = 0.05
"""홀수 가닥을 카드 평면에서 띄우는 거리. 카드 적합 거리의 정답이다."""

CLEAN_VEX = f"""
addpointattrib(0, "width", 0.0);
for (int i = 0; i < {STRANDS}; i++) {{
    int pr = addprim(0, "polyline");
    for (int j = 0; j < {POINTS}; j++) {{
        vector p = set(i * 0.05, j / {POINTS - 1}.0, (i % 2) * {OFFSET});
        int pt = addpoint(0, p);
        setpointattrib(0, "width", pt, 0.01);
        addvertex(0, pr, pt);
    }}
    setprimgroup(0, "long", pr, 1);
}}
"""

DIRTY_VEX = f"""
int zero = addprim(0, "polyline");
for (int j = 0; j < {POINTS}; j++) addvertex(0, zero, addpoint(0, {{5, 0, 0}}));
int single = addprim(0, "polyline");
addvertex(0, single, addpoint(0, {{6, 0, 0}}));
"""


def _wrangle(parent, name: str, snippet: str, comment: str, source=None):
    node = parent.createNode("attribwrangle", name)
    node.parm("class").set(0)  # detail
    node.parm("snippet").set(snippet)
    node.setComment(comment)
    if source is not None:
        node.setInput(0, source)
    return node


def _grid(parent, name: str, size, center):
    node = parent.createNode("grid", name)
    node.parm("orient").set(0)  # XY 평면, 노멀 +z
    node.parmTuple("size").set(size)
    node.parmTuple("t").set(center)
    node.parm("rows").set(2)
    node.parm("cols").set(2)
    return node


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_groom", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def message_of(tool_name: str, **kwargs) -> str:
        """실패해야 하는 호출의 메시지."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}

    geo = hou.node("/obj").createNode("geo", "hair_regression")

    # --- 스트랜드 -----------------------------------------------------------
    clean = _wrangle(geo, "clean_strands", CLEAN_VEX, "Twenty unit-length strands")
    dirty = _wrangle(geo, "dirty_strands", DIRTY_VEX, "Adds a zero-length and a one-point strand", clean)

    stats = run("strand_stats", path=dirty.path())
    out["strand_stats"] = {
        "curves": stats["curves"],
        "non_curve_prims": stats["non_curve_prims"],
        "length_median": stats["length"]["median"],
        "points_per_curve_max": stats["points_per_curve"]["max"],
        "uniform": stats["uniform_point_count"],
        "zero_length": stats["anomalies"]["zero_length"],
        "single_point": stats["anomalies"]["single_point"],
        "non_finite": stats["anomalies"]["non_finite"]["count"],
        "clean": stats["clean"],
        "width": stats["widths"].get("width"),
        "root_bbox": stats["root_bbox"],
        "histogram_total": sum(stats["length_histogram"]["counts"]),
    }
    grouped = run("strand_stats", path=dirty.path(), group="long")
    out["strand_stats_group"] = {
        "curves": grouped["curves"],
        "clean": grouped["clean"],
        "uniform": grouped["uniform_point_count"],
        "total_length": grouped["total_length"],
    }
    out["bad_group_message"] = message_of("strand_stats", path=dirty.path(), group="nope")
    out["bad_output_message"] = message_of("strand_stats", path=dirty.path(), output=2)

    # --- 카드 ---------------------------------------------------------------
    card = _grid(geo, "strand_card", (1.1, 1.0), (0.475, 0.5, 0.0))
    far = _grid(geo, "stray_card", (0.2, 0.2), (10.0, 0.5, 0.0))
    flip = geo.createNode("reverse", "stray_card_flipped")
    flip.setInput(0, far)
    cards = geo.createNode("merge", "cards_out")
    cards.setInput(0, card)
    cards.setInput(1, flip)
    skin_plane = _grid(geo, "skin_plane", (40.0, 40.0), (0.0, 0.0, -1.0))

    fit = run(
        "card_fit_report",
        cards_path=cards.path(),
        strands_path=clean.path(),
        tolerance=0.01,
        skin_path=skin_plane.path(),
    )
    out["card_fit"] = {
        "cards": fit["cards"],
        "strand_samples": fit["strand_samples"],
        "sample_coverage": fit["sample_coverage"],
        "strand_coverage": fit["strand_coverage"],
        "distance_max": fit["distance"]["max"],
        "distance_min": fit["distance"]["min"],
        "unused": fit["unused_cards"]["count"],
        "flipped": fit["flipped_cards"]["count"],
        "worst": fit["worst_cards"],
        "has_hint": "hint" in fit,
    }
    auto = run("card_fit_report", cards_path=card.path(), strands_path=clean.path())
    out["card_fit_auto"] = {
        "tolerance_source": auto["tolerance_source"],
        "tolerance": auto["tolerance"],
        "cards": auto["cards"],
        "unused": auto["unused_cards"]["count"],
        "sample_coverage": auto["sample_coverage"],
    }
    out["bad_card_attrib_message"] = message_of(
        "card_fit_report", cards_path=cards.path(), strands_path=clean.path(), card_attrib="card_id"
    )

    # --- 그룸 체인 ----------------------------------------------------------
    groom = hou.node("/obj").createNode("geo", "groom_regression")
    skin = groom.createNode("sphere", "skin_source")
    init = groom.createNode("guideinit", "guide_init")
    init.setInput(1, skin)
    process = groom.createNode("guideprocess", "guide_process")
    for index in range(3):
        process.setInput(index, init, index)
    tweak = groom.createNode("null", "guide_tweak")
    tweak.setInput(0, process, 0)
    clump = groom.createNode("hairclump", "hair_clump")
    clump.setInput(0, tweak)
    clump.setInput(1, skin)            # 위반: 원본에서 다시 먹인다
    clump.setInput(2, init, 2)         # 위반: 더 위의 그룸 노드에서 VDB 를 받는다
    hair = groom.createNode("hairgen", "hair_gen")
    hair.setInput(1, clump, 0)         # Guides
    hair.setInput(0, clump, 1)         # Rest Skin — 올바른 배선
    for node in (skin, init, process, tweak, clump, hair):
        node.setComment(f"groom regression: {node.name()}")

    chain = run("groom_chain_info", path=hair.path())
    out["groom_chain"] = {
        "mode": chain["mode"],
        "nodes": [(hou.node(n["path"]).name(), n["role"], n["upstream"]) for n in chain["groom_nodes"]],
        "has_comment": all(n["comment"] for n in chain["groom_nodes"]),
        "violations": sorted((hou.node(v["node"]).name(), v["input"], v["kind"]) for v in chain["violations"]),
        "fixes": [v["fix"] for v in chain["violations"]],
        "errors": chain["errors"],
        "ok": chain["ok"],
        "via": [
            s["via"] for n in chain["groom_nodes"] if n["path"] == clump.path()
            for s in n["streams"] if s["input"] == 0
        ],
    }
    network = run("groom_chain_info", path=groom.path())
    out["groom_network"] = {
        "mode": network["mode"],
        "count": len(network["groom_nodes"]),
        "errors": network["errors"],
    }
    # 위반을 고치면 통과해야 한다.
    clump.setInput(1, process, 1)
    clump.setInput(2, process, 2)
    fixed = run("groom_chain_info", path=hair.path())
    out["groom_fixed"] = {"ok": fixed["ok"], "violations": fixed["violations"]}
    out["missing_node_message"] = message_of("groom_chain_info", path="/obj/nope")

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
