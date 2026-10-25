"""houdini_mcp_rig regression tests.

Launches hython in a subprocess to run scenario.py and checks that the cooked results
are the expected values. Same approach as tests/sop - it also runs under the system python.

What is pinned down here:

  - that a skeleton can be built from code (the Skeleton SOP is viewport-only)
  - that the hierarchy reads as the same values via parent_idx and via polylines
  - the interpretation of boneCapture's interleaved layout (index, weight, index, weight, ...)
  - that rotating a joint really brings the descendants and the skin along
  - that an APEX graph is geometry, decompiles to code, and compiles back from script
  - **that validate_rig really catches a deliberately broken rig** - this is the core.
    A validation tool that catches nothing is worse than none. And that after fixing
    with fix_weights, it passes the same validation
  - that MotionClip and retargeting really carry the motion (retargeting the same rig gives error ~0)
  - with the SideFX sample FBX (electra, biped_kicks) present, the whole import -> retarget
    -> export flow. Export is blocked on an Apprentice license, so that error message is checked
  - that it registers and works without base (only houdini_mcp and this pack on PYTHONPATH) - pack independence

Run:
    python -m pytest tests/rig -q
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
    """Load the scenario module under a pack-specific name.

    Each pack has its own tests/<pack>/scenario.py, so loading with `from scenario import ...`
    lets the first-loaded pack's module occupy sys.modules["scenario"], and a pack loaded
    later ends up using someone else's MARKER. This actually happened - 17 sop tests broke at once.
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_rig_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_rig")
"""Packages to put on PYTHONPATH. A pack registers with only the server registry - base is
left out on purpose, which also checks that it works without other packs (pack independence)."""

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
        # The scenario prints error messages. Reading with the locale default codec (cp949
        # on Korean Windows) breaks decoding.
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


class RigToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    # ---- Registration and calls -------------------------------------------

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        # When one module breaks, register_pack skips only that module, so check
        # that each module has a representative tool.
        for expected in (
            "create_skeleton",       # skeleton
            "capture_skin",          # skin
            "apex_graph_info",       # apexgraph
            "import_character",      # character
            "motionclip_info",       # motion
            "retarget_skeleton",     # retarget
            "validate_rig",          # check
        ):
            self.assertIn(expected, names)

    def test_merged_tools_are_gone(self) -> None:
        """joint_attributes -> skeleton_info(attributes=True), apex_graph_nodes -> apex_graph_info(nodes=True)."""
        names = set(self.result["registered"])
        self.assertNotIn("joint_attributes", names)
        self.assertNotIn("apex_graph_nodes", names)

    def test_every_registered_tool_was_called(self) -> None:
        """No tool may be registered yet never called."""
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. "
            "Add the call to tests/rig/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    # ---- Skeleton ---------------------------------------------------------

    def test_skeleton_is_built_as_points_and_polylines(self) -> None:
        info = self.result["skeleton_info"]
        self.assertEqual(info["joints"], 3)
        self.assertEqual(info["bones"], 2)
        self.assertEqual(info["roots"], ["hips"])
        self.assertEqual(info["leaves"], ["chest"])
        self.assertEqual(info["max_depth"], 2)
        self.assertTrue(info["has_transform"])
        self.assertAlmostEqual(info["bone_length"]["total"], 2.0, places=5)

    def test_hierarchy_reads_from_parent_idx(self) -> None:
        """A skeleton that went through rigdoctor is read via parent_idx."""
        self.assertEqual(self.result["skeleton_info"]["hierarchy_source"], "parent_idx")
        joints = {j["name"]: j for j in self.result["list_joints"]["joints"]}
        self.assertIsNone(joints["hips"]["parent"])
        self.assertEqual(joints["spine"]["parent"], "hips")
        self.assertEqual(joints["chest"]["parent"], "spine")

    def test_hierarchy_falls_back_to_polylines(self) -> None:
        """A raw skeleton without parent_idx is read with the same hierarchy.

        If the polyline derivation path gives a different answer from rigdoctor, rig validation
        goes wrong across the board. Check by whether validate_rig reads a single root.
        """
        raw = self.result["validate_raw"]
        self.assertEqual(raw["hierarchy_source"], "polyline prims")
        self.assertNotIn("multiple_roots", raw["checks"])

    def test_joint_info_gives_chain_and_children(self) -> None:
        joint = self.result["joint_info"]
        self.assertEqual(joint["parent"], "hips")
        self.assertEqual(joint["children"], ["chest"])
        self.assertEqual(joint["chain_to_root"], ["hips", "spine"])
        self.assertEqual(joint["descendants"], 1)
        self.assertAlmostEqual(joint["bone_length"], 1.0, places=5)
        self.assertAlmostEqual(joint["determinant"], 1.0, places=5)

    def test_joint_attributes_reports_kinefx_schema(self) -> None:
        names = self.result["joint_attributes"]["names"]
        for expected in ("P", "name", "transform", "parent_idx"):
            self.assertIn(expected, names)
        self.assertIsNotNone(self.result["joint_attributes"]["roles"]["transform"])

    # ---- Skin -------------------------------------------------------------

    def test_capture_normalizes_weights_to_one(self) -> None:
        weights = self.result["capture_skin"]["weights"]
        self.assertEqual(weights["sum"]["not_one"], 0)
        self.assertAlmostEqual(weights["sum"]["min"], 1.0, places=4)
        self.assertAlmostEqual(weights["sum"]["max"], 1.0, places=4)
        self.assertEqual(weights["unweighted_points"], 0)
        self.assertEqual(self.result["capture_skin"]["captured_joints"], 3)

    def test_max_influences_is_respected(self) -> None:
        """Captured with max_influences=2, so no point has 3 or more attached."""
        influences = self.result["weight_stats"]["weights"]["influences_per_point"]
        self.assertEqual(influences["max"], 2)
        self.assertEqual(self.result["capture_skin"]["max_influences"], 2)

    def test_per_joint_totals_add_up_to_point_count(self) -> None:
        """Summing the per-joint weight totals equals the point count (since every sum is 1)."""
        stats = self.result["weight_stats"]
        total = sum(j["total_weight"] for j in stats["top_joints"])
        self.assertAlmostEqual(total, stats["points"], places=2)

    def test_joint_influence_stays_inside_mesh(self) -> None:
        influence = self.result["joint_influence"]
        self.assertGreater(influence["points"], 0)
        self.assertLessEqual(influence["weight"]["max"], 1.0)

    # ---- Pose and deform --------------------------------------------------

    def test_posing_a_joint_moves_its_descendants_only(self) -> None:
        posed = self.result["pose_joints"]
        self.assertEqual(posed["type"], "kinefx::rigpose")  # not a wrangle per joint
        self.assertEqual(posed["applied"][0]["affected_joints"], 2)  # spine + chest
        self.assertEqual(posed["moved_joints"], 1)  # spine is the pivot, so it stays in place
        self.assertEqual(posed["rotated_joints"], 2)
        self.assertEqual(posed["joints_moved_most"][0]["name"], "chest")
        self.assertGreater(posed["max_joint_move"], 0.5)

    def test_world_space_pose_rotates_then_translates_in_world(self) -> None:
        """spine 45 degrees about world Z, chest +0.5 along world X -> chest = (cos45-... , ...)."""
        chest = self.result["pose_world"]["chest"]
        self.assertAlmostEqual(chest[0], -0.70710678 + 0.5, places=4)
        self.assertAlmostEqual(chest[1], 1.70710678, places=4)
        self.assertAlmostEqual(chest[2], 0.0, places=4)

    def test_compare_poses_measures_the_rotation(self) -> None:
        diff = self.result["compare_poses"]
        self.assertEqual(diff["shared_joints"], 3)
        self.assertAlmostEqual(diff["max_rotation_degrees"], 45.0, places=3)

    def test_deform_actually_moves_the_skin(self) -> None:
        """If the joint was rotated, the skin must follow. This is where a rig lives."""
        deformed = self.result["deform_skin"]
        self.assertEqual(deformed["points"], 240)
        self.assertEqual(deformed["moved_points"], 240)
        self.assertGreater(deformed["movement"]["max"], 0.5)
        # Bending spreads it out in X and lowers it in Y.
        self.assertLess(
            deformed["bbox_after"]["min"][0], deformed["bbox_before"]["min"][0]
        )
        self.assertLess(
            deformed["bbox_after"]["size"][1], deformed["bbox_before"]["size"][1]
        )

    # ---- APEX ------------------------------------------------------------

    def test_fk_rig_graph_has_one_node_per_joint(self) -> None:
        rig = self.result["build_fk_rig"]
        self.assertEqual(rig["graph_nodes"], 3)
        self.assertEqual(rig["callbacks"], ["TransformObject"])
        self.assertEqual(rig["errors"], [])
        self.assertEqual(
            self.result["apex_graph_nodes"]["names"], ["hips", "spine", "chest"]
        )

    def test_rig_script_decompiles_to_readable_code(self) -> None:
        """Turning an APEX graph back into code is what sets this pack apart."""
        script = self.result["apex_rig_script"]["script"]
        self.assertIn("TransformObject(", script)
        self.assertIn("__name='hips'", script)
        self.assertIn("parent=spine_xform", script)

    def test_callback_registry_is_queryable(self) -> None:
        callbacks = self.result["apex_callbacks"]
        self.assertGreater(callbacks["total_registered"], 2000)
        self.assertGreater(callbacks["subgraphs"], 100)
        self.assertIn("fbik::SolveFABRIK", callbacks["names"])
        # kind=callback does not mix in subgraphs.
        self.assertFalse(any(n.startswith("component::") for n in callbacks["names"]))

    def test_subgraphs_are_listed_by_name(self) -> None:
        """Rig component names must be findable without relying on memory."""
        subgraphs = self.result["apex_subgraphs"]
        self.assertIn("component::FKIK", subgraphs["names"])
        self.assertIn("component::FBIK", subgraphs["names"])
        info = self.result["apex_subgraph_info"]
        self.assertEqual(info["kind"], "subgraph")
        self.assertGreater(info["inputs"], 0)

    def test_apex_script_reports_errors_then_compiles(self) -> None:
        """The write -> error -> fix -> compile loop closes."""
        broken = self.result["apex_script_broken"]
        self.assertFalse(broken["ok"])
        self.assertTrue(broken["created"])
        self.assertEqual(broken["error_lines"], [2])  # relative to code, header lines excluded
        fixed = self.result["apex_script_fixed"]
        self.assertTrue(fixed["ok"])
        self.assertFalse(fixed["created"])  # the same node was fixed
        self.assertEqual(fixed["graph"]["nodes"], 3)
        self.assertIn("Add<Float>", fixed["graph"]["callbacks"])

    def test_callback_signature_resolves_types(self) -> None:
        info = self.result["apex_callback_info"]
        outputs = {p["name"]: p["type"] for p in info["outputs"]}
        self.assertEqual(outputs["skel"], "FBIKSkeleton")
        self.assertEqual(outputs["success"], "Bool")
        self.assertTrue(info["inputs"][0]["in_place"])

    # ---- Does validation really catch problems -----------------------------

    def test_a_correct_rig_passes_clean(self) -> None:
        """If a healthy rig gets findings, validation loses trust."""
        good = self.result["validate_good"]
        self.assertTrue(good["ok"])
        self.assertEqual(good["issues"], [])

    def test_detached_joint_is_caught(self) -> None:
        """It must catch a deliberately broken hierarchy."""
        broken = self.result["validate_broken_hierarchy"]
        self.assertIn("multiple_roots", broken["checks"])
        issue = next(i for i in broken["issues"] if i["check"] == "multiple_roots")
        self.assertEqual(sorted(issue["joints"]), ["chest", "hips"])

    def test_missing_transform_is_an_error(self) -> None:
        """Without transform, neither pose nor capture can know orientation."""
        raw = self.result["validate_raw"]
        self.assertFalse(raw["ok"])
        self.assertIn("missing_transform", raw["checks"])

    def test_broken_weights_are_caught(self) -> None:
        """It must catch a weight sum deliberately made not 1."""
        broken = self.result["validate_broken_weights"]
        self.assertFalse(broken["ok"])
        self.assertIn("weight_sum_not_one", broken["checks"])
        self.assertIn("unweighted_points", broken["checks"])
        self.assertIn("excess_influences", broken["checks"])

        sums = next(i for i in broken["issues"] if i["check"] == "weight_sum_not_one")
        self.assertEqual(sums["count"], 20)
        unweighted = next(
            i for i in broken["issues"] if i["check"] == "unweighted_points"
        )
        self.assertEqual(unweighted["count"], 10)

    def test_weight_stats_agrees_with_validate(self) -> None:
        """If two tools count the same data differently, one of them is wrong."""
        stats = self.result["broken_weight_stats"]
        self.assertEqual(stats["unweighted_points"], 10)
        self.assertEqual(stats["sum"]["not_one"], 30)  # 20 halved + 10 zeroed
        self.assertEqual(stats["influences_per_point"]["histogram"]["0"], 10)

    def test_fix_weights_repairs_what_validate_caught(self) -> None:
        """Smoothing and normalizing the broken weights passes the same validation."""
        fixed = self.result["fix_weights"]
        self.assertEqual(fixed["before"]["unweighted_points"], 10)
        self.assertEqual(fixed["before"]["sum"]["not_one"], 30)
        self.assertEqual(fixed["after"]["unweighted_points"], 0)
        self.assertEqual(fixed["after"]["sum"]["not_one"], 0)
        self.assertLessEqual(fixed["after"]["influences_per_point"]["max"], 2)
        self.assertEqual(fixed["captured_joints"], 3)
        self.assertEqual(len(fixed["chain"]), 6)  # unpack, begin, wrangle, end, pack, correct
        self.assertEqual(self.result["validate_repaired"]["counts"]["error"], 0)

    def test_bind_pose_drift_is_caught(self) -> None:
        """Using a posed skeleton as the bind pose must be reported."""
        drifted = self.result["validate_bind_drift"]
        self.assertIn("bind_pose_drift", drifted["checks"])

    # ---- MotionClip and retarget ------------------------------------------

    def test_motionclip_samples_the_requested_range(self) -> None:
        clip = self.result["skeleton_to_motionclip"]
        self.assertEqual(clip["frame_range"], [1.0, 10.0])
        self.assertGreaterEqual(clip["samples"], 10)
        self.assertEqual(clip["moving_joints"], 2)  # spine rotates, chest translates + rotates
        self.assertEqual(clip["most_moving"][0]["name"], "chest")
        info = self.result["motionclip_info"]
        self.assertEqual(info["joints"], 3)
        self.assertEqual(info["static_joints"], 1)

    def test_motionclip_refuses_to_cook_whole_timeline(self) -> None:
        message = self.result["no_clip_message"]
        self.assertIn("frame_range", message)
        self.assertIn("clipinfo", message)

    def test_self_retarget_reproduces_motion(self) -> None:
        """Retargeting with the same rig must give a rotation error of almost 0."""
        chain = self.result["retarget_skeleton"]
        self.assertEqual(chain["mapped_joints"], 3)
        self.assertEqual(len(chain["chain"]), 4)
        report = self.result["retarget_report"]
        self.assertEqual(report["mapping_source"], "mapping_attrib")  # read the mappoints result
        self.assertLess(report["rotation_error"]["max"], 1.0)
        self.assertLess(report["root"]["drift_max_fraction_of_height"], 0.01)

    def test_fbx_character_import_retarget_export(self) -> None:
        if not self.result["fbx_samples"]:
            self.assertIn("file not found", self.result["import_missing_message"])
            self.skipTest("The SideFX sample FBX is not installed.")
        electra = self.result["import_electra"]
        self.assertEqual(electra["missing"], [])
        self.assertTrue(electra["rest_skinned"])
        self.assertEqual(electra["captured_joints"], electra["capture_joints"])

        kicks = self.result["import_kicks"]
        # Animation-only FBX: skin and capture pose are empty and only animated_pose comes out.
        self.assertEqual(sorted(kicks["missing"]), ["capture_pose", "rest_geometry"])
        self.assertEqual(kicks["clip"]["frame_range"], [1.0, 137.0])
        self.assertGreater(kicks["animated_joints"], 10)

        self.assertEqual(self.result["fbx_retarget"]["mapped_joints"], 15)
        report = self.result["fbx_report"]
        self.assertEqual(report["mapped_joints"], 15)
        self.assertLess(report["rotation_error"]["mean"], 10.0)
        self.assertTrue(report["feet"])

        self.assertIn("frame_range", self.result["export_needs_range"])
        message = self.result["export_message"]
        if message:  # Apprentice blocks FBX export
            self.assertIn("Apprentice", message)
        else:
            self.assertTrue(self.result["export_file_exists"])

    # ---- Do failure messages say what to do next ---------------------------

    def test_missing_joint_message_lists_real_names(self) -> None:
        message = self.result["missing_joint_message"]
        self.assertIn("list_joints", message)
        self.assertIn("hips", message)

    def test_missing_capture_message_points_at_capture_skin(self) -> None:
        message = self.result["no_capture_message"]
        self.assertIn("capture_skin", message)
        self.assertIn("boneCapture", message)

    def test_not_a_graph_message_names_the_missing_attribs(self) -> None:
        message = self.result["not_a_graph_message"]
        self.assertIn("callback", message)
        self.assertIn("build_fk_rig", message)


if __name__ == "__main__":
    unittest.main()
