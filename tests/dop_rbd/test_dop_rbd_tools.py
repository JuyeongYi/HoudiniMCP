"""houdini_mcp_dop_rbd regression tests.

Launches hython in a subprocess to run scenario.py and checks that the cooked results are the expected values.
Same approach as tests/sop - it also runs under the system python.

houdini_mcp_dop_rbd is a fully independent pack that does not import other packs (including houdini_mcp_base)
(settled decision, 2026-09-28), so only the houdini_mcp core
needs to go on PYTHONPATH.

Run:
    python -m pytest tests/dop_rbd -q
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
    """Load scenario.py under a name reserved for this test.

    Each pack has its own tests/<pack>/scenario.py, so loading with `from scenario import ...`
    lets whichever loads first occupy sys.modules["scenario"], and the one loaded later ends up using
    someone else's MARKER (a problem actually hit in the sop/rig tests).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_dop_rbd_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_dop_rbd")
"""Packages to put on PYTHONPATH. dop_rbd is fully independent, so base is not needed."""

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


class DopRbdToolsTest(unittest.TestCase):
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

    def test_every_registered_tool_was_called(self) -> None:
        """No tool may be registered yet never called.

        If you add a tool and forget to put it in the scenario, that tool
        ships unverified.
        """
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. "
            "Add the call to tests/dop_rbd/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_registered_tools_are_exactly_expected(self) -> None:
        self.assertEqual(
            set(self.result["registered"]),
            {"rbd_piece_stats", "rbd_sim_report", "rbd_constraint_stats"},
        )

    def test_piece_stats_does_not_hardcode_glue_when_type_is_unknown(self) -> None:
        """RBD-01: the connectadjacentpieces stage has no constraint_name - it must not
        pretend and assert 'glue', and must honestly give None because the kind is unknown."""
        piece_stats = self.result["piece_stats"]
        self.assertGreater(piece_stats["pieces"], 0)
        self.assertIsNone(piece_stats["constraints_types"])
        self.assertGreaterEqual(piece_stats["unconstrained_count"], 0)

    def test_constraint_stats_breaks_down_by_type(self) -> None:
        """RBD-01: constraint_name must be really read - it must not be lumped into 'glue'.

        Reads output 1 (Constraint Geometry) of a real RBD Constraint Properties -
        pieces go to input 0, the connectadjacentpieces output to input 1. With default parameters alone,
        constraint_name='Glue' and the strength prim attribute are really carried
        (measurement corrected in review, 2026-09-29 - the earlier version tested this node without input 1
        and wrongly concluded "it is not filled by parameters alone").
        """
        constraint_stats = self.result["constraint_stats"]
        self.assertGreater(constraint_stats["constraints"], 0)
        self.assertEqual(constraint_stats["type_attribute"], "constraint_name")
        self.assertEqual(constraint_stats["by_type"], {"Glue": constraint_stats["constraints"]})
        self.assertEqual(constraint_stats["strength_attribute"], "strength")
        self.assertIn("strength", constraint_stats["params_by_type"]["Glue"])
        # Since point name is alive (output 1 does not erase it), the per-piece connection
        # count must come out too.
        self.assertIsNotNone(constraint_stats["per_piece_distribution"])
        self.assertFalse(constraint_stats["per_piece_is_none"])

    def test_constraint_stats_degrades_gracefully_without_piece_names(self) -> None:
        """Even on constraint geometry with no point name it must not die and must return the kind."""
        no_names = self.result["constraint_stats_no_names"]
        self.assertIsNone(no_names["per_piece"])
        self.assertIn("Glue", no_names["by_type"])
        self.assertTrue(any("per-piece connection counts" in hint for hint in no_names["hints"]))

    def test_sim_report_detects_falling_pieces(self) -> None:
        sim_report = self.result["sim_report"]
        self.assertEqual(sim_report["frame_count"], 6)
        # The last frame (6) must be 0.25 m lower than the reference frame (1).
        self.assertAlmostEqual(sim_report["last_max_disp"], 0.25, places=2)

    def test_sim_report_counts_broken_constraints(self) -> None:
        sim_break = self.result["sim_report_break"]
        counts = sim_break["constraints_by_frame"]
        # Constraints must decrease (break) as frames go on.
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertGreater(sim_break["broken_last"], 0)
        # The constraints must have been read from the separately given constraints node, not from path.
        self.assertEqual(sim_break["constraints_path"], sim_break["expected_constraints_path"])

    def test_constraint_stats_infers_renamed_types_and_scopes_strength(self) -> None:
        """A renamed hard constraint is also inferred as hard from cfm/erp, and the top-level strength is
        measured from glue prims only - the default 0 of the merged hard prims must not get mixed in."""
        merged = self.result["constraint_stats_merged"]
        self.assertEqual(set(merged["by_type"]), {"Glue", "wall_hard"})
        self.assertEqual(merged["inferred"], {"Glue": "glue", "wall_hard": "hard"})
        self.assertEqual(merged["hard_params"], ["cfm", "erp", "inferred_type"])
        self.assertEqual(merged["strength_scope"], "glue")
        self.assertEqual(merged["strength"], merged["glue_strength"])
        self.assertGreater(merged["strength"]["p1"], 0)

    def test_sop_level_rbd_bullet_solver_is_rejected(self) -> None:
        """Settled decision: the SOP-level RBD Bullet Solver is not supported."""
        message = self.result["sop_solver_rejected_message"]
        self.assertIn("dopnet", message)
        self.assertNotEqual(message, "")


if __name__ == "__main__":
    unittest.main()
