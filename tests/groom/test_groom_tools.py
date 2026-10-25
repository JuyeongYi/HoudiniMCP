"""houdini_mcp_groom regression test.

Launches hython as a subprocess to run scenario.py and checks **whether the inspection
results match the correct answers**. Same approach as tests/chop - it also runs from the system python.

What is pinned here:

  - strand_stats picks out the zero-length strand and the single-point strand by number, and
    measures the length, point count and width of the normal strands correctly
  - card_fit_report catches strands lifted off the card plane with the exact distance, and
    counts the cards that received no strands and the flipped cards
  - groom_chain_info catches a Skin re-fed from the original and a Skin VDB taken from a groom
    node further up as violations, and passes them once fixed
  - The pack runs without houdini_mcp_base (it is not put on PYTHONPATH)

Run:
    python -m pytest tests/groom -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """Load the scenario under a unique module name (see the comment in tests/chop)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_groom_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER
STRANDS = _scenario.STRANDS
POINTS = _scenario.POINTS
OFFSET = _scenario.OFFSET

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_groom")
"""Packages to put on PYTHONPATH. base is left out so pack independence is checked at the same time."""

TIMEOUT = 600


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # If Git Bash's HOME is left over, the pref directory goes astray (see the harness comment).
    env.pop("HOME", None)
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
    existing = env.get("PYTHONPATH")
    if existing:
        lib_dirs.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(lib_dirs)

    proc = subprocess.run(
        [str(hython_path(hfs)), str(Path(__file__).with_name("scenario.py"))],
        env=env,
        capture_output=True,
        text=True,
        # The scenario may print non-ASCII text (reading as cp949 would garble it).
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    for line in proc.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line[len(MARKER):])
    raise AssertionError(
        f"The scenario produced no result (exit {proc.returncode}).\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )


class GroomToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in ("strand_stats", "groom_chain_info", "card_fit_report"):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called by the scenario. "
            "Add calls to tests/groom/scenario.py.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    # ---- strand_stats ----------------------------------------------------

    def test_strand_stats_counts_and_lengths(self) -> None:
        stats = self.result["strand_stats"]
        self.assertEqual(stats["curves"], STRANDS + 2)
        self.assertEqual(stats["non_curve_prims"], 0)
        self.assertAlmostEqual(stats["length_median"], 1.0, places=5)
        self.assertEqual(stats["points_per_curve_max"], POINTS)
        self.assertFalse(stats["uniform"])
        self.assertEqual(stats["histogram_total"], STRANDS + 2)

    def test_strand_stats_flags_anomalies_by_prim_number(self) -> None:
        stats = self.result["strand_stats"]
        # After the 20 normal strands (0..19) come the zero-length strand (20) and the single-point strand (21).
        self.assertEqual(stats["zero_length"], {"count": 1, "samples": [STRANDS]})
        self.assertEqual(stats["single_point"], {"count": 1, "samples": [STRANDS + 1]})
        self.assertEqual(stats["non_finite"], 0)
        self.assertFalse(stats["clean"])

    def test_strand_stats_reports_width_and_roots(self) -> None:
        stats = self.result["strand_stats"]
        width = stats["width"]
        self.assertEqual(width["owner"], "point")
        # The newly added point has width 0 - it must be caught as a point without width.
        self.assertEqual(width["range"]["min"], 0.0)
        self.assertAlmostEqual(width["range"]["max"], 0.01, places=6)
        self.assertEqual(width["zero_or_negative"], POINTS + 1)
        self.assertAlmostEqual(stats["root_bbox"]["max"][0], 6.0, places=5)

    def test_strand_stats_group_filters(self) -> None:
        grouped = self.result["strand_stats_group"]
        self.assertEqual(grouped["curves"], STRANDS)
        self.assertTrue(grouped["clean"])
        self.assertTrue(grouped["uniform"])
        self.assertAlmostEqual(grouped["total_length"], float(STRANDS), places=4)

    # ---- card_fit_report -------------------------------------------------

    def test_card_fit_measures_the_offset(self) -> None:
        fit = self.result["card_fit"]
        self.assertEqual(fit["cards"], 2)
        self.assertEqual(fit["strand_samples"], STRANDS * POINTS)
        self.assertAlmostEqual(fit["distance_max"], OFFSET, places=5)
        self.assertAlmostEqual(fit["distance_min"], 0.0, places=6)
        # Only odd strands were lifted, so exactly half is covered.
        self.assertAlmostEqual(fit["sample_coverage"], 0.5, places=6)
        self.assertAlmostEqual(fit["strand_coverage"], 0.5, places=6)

    def test_card_fit_finds_unused_and_flipped_cards(self) -> None:
        fit = self.result["card_fit"]
        self.assertEqual(fit["unused"], 1)
        self.assertEqual(fit["flipped"], 1)
        self.assertTrue(fit["has_hint"])
        self.assertEqual(len(fit["worst"]), 1)
        self.assertEqual(fit["worst"][0]["samples"], STRANDS * POINTS)

    def test_card_fit_default_tolerance(self) -> None:
        auto = self.result["card_fit_auto"]
        self.assertEqual(auto["tolerance_source"], "1% of strands bbox diagonal")
        self.assertGreater(auto["tolerance"], 0.0)
        self.assertEqual(auto["cards"], 1)
        self.assertEqual(auto["unused"], 0)
        self.assertAlmostEqual(auto["sample_coverage"], 0.5, places=6)

    # ---- groom_chain_info ------------------------------------------------

    def test_groom_chain_catches_refed_streams(self) -> None:
        chain = self.result["groom_chain"]
        self.assertEqual(chain["mode"], "upstream")
        self.assertEqual(
            chain["violations"],
            [["hair_clump", 1, "refed_from_source"], ["hair_clump", 2, "refed_from_upstream"]],
        )
        self.assertEqual(chain["errors"], 2)
        self.assertFalse(chain["ok"])
        for fix in chain["fixes"]:
            self.assertIn("guide_process", fix)
            self.assertIn("connect_nodes", fix)

    def test_groom_chain_walks_through_plain_nodes(self) -> None:
        chain = self.result["groom_chain"]
        roles = {name: (role, upstream) for name, role, upstream in chain["nodes"]}
        self.assertEqual(roles["guide_init"][0], "head")
        self.assertEqual(roles["hair_clump"][1], "/obj/groom_regression/guide_process")
        self.assertEqual(roles["hair_gen"][1], "/obj/groom_regression/hair_clump")
        self.assertEqual(chain["via"], [["/obj/groom_regression/guide_tweak"]])
        self.assertTrue(chain["has_comment"])

    def test_groom_network_mode_and_fix(self) -> None:
        network = self.result["groom_network"]
        self.assertEqual(network["mode"], "network")
        self.assertEqual(network["count"], 4)
        self.assertEqual(network["errors"], 2)
        fixed = self.result["groom_fixed"]
        self.assertTrue(fixed["ok"], fixed["violations"])

    # ---- Failure messages --------------------------------------------------

    def test_failure_messages_say_what_to_do(self) -> None:
        self.assertIn("group", self.result["bad_group_message"])
        self.assertIn("0=Guides", self.result["bad_output_message"])
        self.assertIn("card_attrib", self.result["bad_card_attrib_message"])
        self.assertIn("list_children", self.result["missing_node_message"])


if __name__ == "__main__":
    unittest.main()
