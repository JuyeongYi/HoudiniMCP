"""houdini_mcp_dop regression tests.

Launches hython in a subprocess to run scenario.py and checks that the result of actually running the sim is
the expected value. Same approach as tests/sop - it also runs under the system python.

What is pinned down here:

  - that it runs with only the core and this pack, without base (pack independence)
  - recipe table: it flags types missing from the install (flipfluidobject), and containers are read back with fields
  - that the five sims (RBD, pyro, FLIP, Vellum, POP) really solve as assembled
  - that the cache is baked with the Dynamics ROP (foreground and background) and read back with File DOP read
  - solver pairing, missing source and readback method diagnosis
  - that failure messages say what to do next

Run:
    python -m pytest tests/dop -q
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
    """Load scenario.py under a name reserved for this test (each pack has its own scenario.py, so the names collide)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_dop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_dop")
"""Packages to put on PYTHONPATH. base is left out on purpose, which also checks pack independence."""

TIMEOUT = 900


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


class DopToolsTest(unittest.TestCase):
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
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. Add the call to tests/dop/scenario.py.",
        )

    def test_absorbed_tools_are_gone(self) -> None:
        names = set(self.result["registered"])
        for gone in ("field_data_types", "dop_node_info"):
            self.assertNotIn(gone, names)
        for new in ("dop_recipes", "add_sim_source", "load_sim_cache"):
            self.assertIn(new, names)

    # --- Recipes ---------------------------------------------------------
    def test_recipes_mark_missing_types_and_readback(self) -> None:
        recipes = self.result["recipes"]
        self.assertFalse(recipes["flipfluidobject"]["exists"])
        self.assertTrue(recipes["flipobject"]["exists"])
        self.assertEqual(recipes["smokeobject_sparse"]["readback"], "fields")
        self.assertEqual(recipes["rbdobject"]["readback"], "fetch")
        self.assertEqual(recipes["vellumobject"]["source_parms"], ["displaysoppath"])
        self.assertEqual(recipes["popobject"]["source_parms"], [])
        self.assertEqual(
            self.result["recipes_sim_source"],
            {"smokeobject_sparse": "volumesource", "flipobject": "volumesource",
             "popobject": "popsource::2.0", "vellumobject": "vellumsource"},
        )

    # --- RBD ------------------------------------------------------------
    def test_validate_flags_missing_solver_then_ground(self) -> None:
        self.assertTrue(any("solver" in m for m in self.result["validate_empty"]))
        self.assertTrue(any("collider" in m for m in self.result["validate_no_ground"]))
        self.assertTrue(self.result["rbd_validate_ok"])

    def test_rbd_falls(self) -> None:
        rbd = self.result["rbd_test"]
        self.assertLess(rbd["travel"][1], -0.1)
        self.assertEqual(self.result["rbd_readback"], "fetch")
        self.assertEqual(self.result["rbd_objects"], ["box_rbd", "ground_static"])
        # rbdobject's divsize (volume collision representation) is lowered.
        self.assertGreaterEqual(rbd["lowered"], 1)

    def test_object_info_groups_subdata_and_gives_creator_comment(self) -> None:
        info = self.result["rbd_info"]
        self.assertEqual(info["creator_comment"], "Falling box")
        self.assertEqual(info["buckets"], ["containers", "fields", "other", "temp_fields"])

    def test_simulation_info_lists_solver_input_labels(self) -> None:
        self.assertIn("Objects", self.result["rbd_solver_inputs"][0])

    def test_bad_parm_name_suggests_vector(self) -> None:
        message = self.result["bad_parm_message"]
        self.assertIn("force", message)
        self.assertIn("forcex", message)

    # --- Cache -------------------------------------------------------------
    def test_cache_bakes_through_dynamics_rop(self) -> None:
        bake = self.result["bake"]
        self.assertEqual(bake["rop_type"], "dop")
        self.assertTrue(bake["rop"].startswith("/out/"))
        self.assertEqual(bake["files"], 5)
        self.assertEqual(bake["frames"], 5)
        self.assertIsNone(bake["first_error"])

    def test_cache_reads_back_and_turns_off(self) -> None:
        self.assertEqual(self.result["load"], {"mode": "read", "files": 5})
        self.assertEqual(self.result["load_off"], "none")
        self.assertEqual(self.result["status_nodes"], ["dop", "file"])

    def test_background_leaves_user_hip_alone(self) -> None:
        """The background run reads a copy. It does not save the user's .hip."""
        state = self.result["hip_untouched"]
        before, after = state["before"], state["after"]
        self.assertTrue(before["unsaved"], "The scenario failed to dirty the session")
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["digest"], before["digest"])
        self.assertEqual(after["mtime_ns"], before["mtime_ns"])
        self.assertTrue(after["unsaved"], "The \"unsaved\" state is gone - the scene was saved")
        self.assertFalse(after["backup_dir"], "A $HIP/backup copy was left in the user's folder")

    def test_background_bake_writes_job_file(self) -> None:
        job = self.result["job"]
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, job["keys"])
        self.assertEqual(job["pack"], "houdini_mcp_dop")
        self.assertEqual(job["kind"], "sim")
        self.assertEqual(self.result["bg_files"], 3)

    # --- Pyro -----------------------------------------------------------
    def test_pyro_container_reads_fields(self) -> None:
        self.assertEqual(self.result["pyro_add"]["readback"], "fields")
        self.assertTrue(any(t.startswith("dopimportfield") for t in self.result["pyro_add"]["import_types"]))

    def test_pyro_source_is_wired_and_feeds_density(self) -> None:
        self.assertTrue(any("has no source" in m for m in self.result["pyro_warn_before"]))
        self.assertFalse(any("has no source" in m for m in self.result["pyro_warn_after"]))
        source = self.result["pyro_source"]
        self.assertIn("Sourcing", source["label"])
        self.assertIn(["density", "density", "scalar", "add"], source["fields"])
        self.assertIn(["v", "vel", "vector", "add"], source["fields"])
        series = self.result["pyro_density"]
        self.assertTrue(series and series[-1] > 0)
        self.assertIn("density", self.result["pyro_fields"])
        self.assertTrue(self.result["pyro_density_stats"]["finite"])

    # --- FLIP -------------------------------------------------------------
    def test_flip_sources_and_grows(self) -> None:
        self.assertEqual(self.result["flip_solver"], "flipsolver::2.0")
        self.assertEqual(self.result["flip_source"], [["surface", "min"]])
        points = self.result["flip_points"]
        self.assertGreater(points["start"], 0)
        self.assertGreaterEqual(points["end"], points["start"])
        full = self.result["flip_points_full"]
        self.assertGreater(full["end"], full["start"], "The FLIP source does not add particles")
        self.assertIn("/obj/no_such/particlesep", self.result["flip_missing_extra"])
        lowered = self.result["flip_lowered"]
        self.assertIn("/obj/flip_emitter/OUT_flip/particlesep", lowered)
        self.assertIn("/obj/flip_sim/flip_fluid/particlesep", lowered)
        self.assertAlmostEqual(self.result["flip_sep_restored"], 0.1, places=6)

    # --- Vellum -----------------------------------------------------------
    def test_vellum_uses_both_paths_and_moves(self) -> None:
        parms = self.result["vellum_parms"]
        self.assertTrue(parms["displaysoppath"].endswith("/TO_DOPS"))
        self.assertTrue(parms["constraintsoppath"].endswith("/OUT_constraints"))
        self.assertEqual(self.result["vellum_wind"], {"index": 1, "label": "Particle Forces"})
        self.assertTrue(all(self.result["vellum_moved"].values()))
        self.assertGreater(self.result["vellum_points"]["start"], 0)

    # --- POP --------------------------------------------------------------
    def test_pop_emits_and_force_chains_after_source(self) -> None:
        self.assertEqual(self.result["pop_readback_parent"], "/obj/sparks_result")
        self.assertIn("Sources", self.result["pop_source_label"])
        self.assertIn("chained after", self.result["pop_force_how"])
        points = self.result["pop_points"]
        self.assertGreater(points["end"], points["start"])
        # POP has no resolution parameter to lower - it must be reported that it ran at full resolution.
        self.assertIn("No resolution parameter was found to lower", self.result["pop_verdict"])

    # --- Diagnosis -------------------------------------------------------------
    def test_pair_and_readback_diagnosis(self) -> None:
        self.assertTrue(any("bad_smoke" in m and "flipsolver" in m for m in self.result["diag_errors"]))
        self.assertTrue(any("DOP Import(fetch)" in m for m in self.result["diag_warnings"]))

    def test_errors_tell_what_to_do(self) -> None:
        self.assertIn("is not a DOP network", self.result["sop_solver_message"])
        self.assertIn("dopnet", self.result["sop_solver_message"])
        self.assertIn("flipobject", self.result["flipfluid_message"])


if __name__ == "__main__":
    unittest.main()
