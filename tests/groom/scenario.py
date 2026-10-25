"""houdini_mcp_groom regression scenario. Runs inside hython.

`hou` is not available to a plain system python import, so the test launches this file as a
hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/chop.

Geometry with known answers is fed in.

  - 20 strands of 8-point polylines of length 1 (spaced 0.05 apart in x, odd strands lifted to z=0.05)
    + one zero-length strand + one single-point strand
  - One card covering the z=0 plane where the strands lie + one flipped card far away
    (that receives no strands) -> coverage one half, 1 unused card, 1 flipped card
  - In the chain guideinit -> guideprocess -> (null) -> hairclump -> hairgen,
    hairclump's Skin is re-fed from the original and its Skin VDB from guideinit
    -> two violations, the rest of the wiring passes

**Every registered tool is called, none left out.** Tools that were not called are reported
as `uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "GROOMTEST_JSON:"
"""Only the single line with this prefix is read by the test, because it is mixed with Houdini's own output."""

STRANDS = 20
POINTS = 8
OFFSET = 0.05
"""Distance by which odd strands are lifted off the card plane. This is the correct answer for the card fit distance."""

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
    node.parm("orient").set(0)  # XY plane, normal +z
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
        except Exception as exc:  # The test needs to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def message_of(tool_name: str, **kwargs) -> str:
        """The message of a call that must fail."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}

    geo = hou.node("/obj").createNode("geo", "hair_regression")

    # --- Strands ------------------------------------------------------------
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

    # --- Cards --------------------------------------------------------------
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

    # --- Groom chain --------------------------------------------------------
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
    clump.setInput(1, skin)            # Violation: re-fed from the original
    clump.setInput(2, init, 2)         # Violation: takes the VDB from a groom node further up
    hair = groom.createNode("hairgen", "hair_gen")
    hair.setInput(1, clump, 0)         # Guides
    hair.setInput(0, clump, 1)         # Rest Skin - correct wiring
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
    # Fixing the violations must make it pass.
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
