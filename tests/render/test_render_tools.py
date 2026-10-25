"""houdini_mcp_render regression test.

Launches hython as a subprocess to run scenario.py and checks that the result is correct.
Same approach as tests/chop - it also runs with the system python.

What is pinned here:

    - the pack runs without houdini_mcp_base (pack independence)
    - the resolution, camera, output and AOVs written by set_render_settings are read back from the stage
    - start_render leaves the USD Render ROP in the scene and renders with a background hython.
        It keeps the job file convention, ALF_PROGRESS is printed in the log, and the user's .hip is not touched
    - a .usd file is also rendered by the same ROP (Render Existing File)
    - start_render takes an existing ROP path directly as target, and leaves in the job file the
        pid/pack/kind that cancel_job needs (cancelling the job itself is done by base's cancel_job after
        D6 - render's own cancel_render was removed)
    - image_info produces statistics, AOVs, UDIM and usage judgments
    - failure messages say what to do next

It launches the background render three times, so it takes 1-2 minutes.

Run:
    python -m pytest tests/render -q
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
    """Load the scenario under a unique module name (each pack has a scenario.py, so the names collide)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_render_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER
RES = list(_scenario.RES)

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_render")
"""Packages to put on PYTHONPATH. base is left out on purpose to confirm pack independence."""

TIMEOUT = 900

REMOVED_TOOLS = ("render_rop", "render_status", "render_log", "list_aovs", "cancel_render")
"""Tools absorbed into other packs (base run_rop / job_status / cancel_job) or merged into image_info."""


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
        # The scenario prints messages. Reading with the locale default codec (cp949) breaks decoding.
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


class RenderToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    # ---- registration ------------------------------------------------------------

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. "
            "Add calls to tests/render/scenario.py.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in (
            "render_settings",      # settings
            "set_render_settings",  # configure
            "validate_render",      # check
            "start_render",         # run
            "image_info",           # result
        ):
            self.assertIn(expected, names)

    def test_absorbed_tools_are_gone(self) -> None:
        for name in REMOVED_TOOLS:
            self.assertNotIn(name, self.result["registered"])

    def test_pack_runs_without_base(self) -> None:
        self.assertFalse(self.result["base_loaded"])

    # ---- render settings --------------------------------------------------------

    def test_aov_sources_come_from_the_install(self) -> None:
        sources = self.result["aov_sources"]
        self.assertIn("combineddiffuse", sources["toggles"])
        self.assertIn("hitP", sources["toggles"])
        self.assertNotIn("beautyperlpe", sources["toggles"])
        self.assertEqual(sources["render_vars"]["P"], "ray:hitP")
        self.assertEqual(sources["crypto"], ["CryptoObject", "CryptoMaterial"])

    def test_set_render_settings_creates_and_verifies(self) -> None:
        created = self.result["set_created"]
        self.assertTrue(created["created"])
        self.assertTrue(created["verified"], created["mismatches"])
        self.assertEqual(created["resolution"], RES)
        self.assertEqual(created["camera"], ["/cameras/shot_cam"])
        self.assertTrue(created["display"])
        self.assertEqual(created["comment"], "Regression preview settings")
        self.assertIn("combineddiffuse", created["vars"])
        self.assertIn("P", created["vars"])

    def test_set_render_settings_modifies_in_place(self) -> None:
        modified = self.result["set_modified"]
        self.assertFalse(modified["created"])
        self.assertTrue(modified["verified"])
        self.assertEqual(modified["samples"], 3)

    def test_render_settings_reads_what_was_written(self) -> None:
        self.assertEqual(self.result["render_settings"]["resolution"], RES)
        self.assertTrue(self.result["validate"]["ok"], self.result["validate"]["errors"])
        self.assertIn("BRAY_HdKarma", self.result["renderers"])

    # ---- background render ----------------------------------------------------

    def test_start_render_leaves_a_rop_and_renders_in_background(self) -> None:
        lop = self.result["start_lop"]
        self.assertEqual(lop["rop_type"], "usdrender_rop")
        self.assertEqual(lop["rop_comment"], "Regression beauty render")
        self.assertEqual(lop["rop_loppath"], "/stage/preview_settings")
        self.assertEqual(lop["files"], ["beauty.0001.exr", "beauty.0002.exr"], lop["log_tail"])
        self.assertEqual(len(lop["expected"]), 2)
        self.assertTrue(lop["alf_in_log"], lop["log_tail"])
        self.assertTrue(lop["done_in_log"], lop["log_tail"])
        # ROP with a range set: the expression is cleared and it is in range mode.
        self.assertEqual(lop["trange"], 1)
        self.assertTrue(lop["f1_expr"])

    def test_job_file_follows_the_contract(self) -> None:
        lop = self.result["start_lop"]
        for key in (
            "job", "pack", "kind", "node", "pid", "log", "expected_outputs",
            "frame_range", "started", "progress_regex",
        ):
            self.assertIn(key, lop["record_keys"])
        record = lop["record"]
        self.assertEqual(record["pack"], "houdini_mcp_render")
        self.assertEqual(record["kind"], "render")
        self.assertEqual(record["exit_code"], 0)
        self.assertTrue(lop["job"].startswith("houdini_mcp_render-"))

    def test_user_scene_is_not_overwritten(self) -> None:
        self.assertTrue(self.result["start_lop"]["hip_untouched"])
        self.assertFalse(self.result["start_lop"]["backup_dir_left"])

    def test_usd_file_renders_through_the_rop(self) -> None:
        from_file = self.result["start_file"]
        self.assertEqual(from_file["source"], "usd_file")
        self.assertEqual(from_file["render_existing"], 1)
        self.assertEqual(from_file["exit_code"], 0)
        self.assertEqual(from_file["files"], ["fromfile.0001.exr"])

    def test_start_render_accepts_an_existing_rop_target(self) -> None:
        # cancel_render was removed (D6) - base's cancel_job(job) takes its place.
        # Here we only check that when a usdrender_rop path is given directly as target the source is picked up, and that
        # the fields cancel_job needs (pid/pack/kind) remain in the job file.
        self.assertEqual(self.result["rop_target_source"], "rop")
        record = self.result["rop_target_record"]
        self.assertIsInstance(record["pid"], int)
        self.assertEqual(record["pack"], "houdini_mcp_render")
        self.assertEqual(record["kind"], "render")
        self.assertEqual(record["exit_code"], 0)

    # ---- result images ------------------------------------------------------

    def test_image_info_reports_stats_and_aovs(self) -> None:
        info = self.result["image_info"]
        self.assertEqual(info["resolution"], RES)
        self.assertTrue(info["has_stats"])
        self.assertEqual(info["aov_count"], 3)
        self.assertFalse(info["header_has_stats"])
        self.assertEqual(info["header_aovs"], ["C", "combineddiffuse", "P"])

    def test_image_info_judges_texture_usage(self) -> None:
        warnings = " ".join(self.result["usage_normal"])
        self.assertIn("1 channel", warnings)
        self.assertIn("8-bit", warnings)

    def test_image_info_counts_udim_tiles(self) -> None:
        udim = self.result["udim"]
        self.assertEqual(udim["tile_count"], 2)
        self.assertEqual(udim["tiles"], ["tex.1001.png", "tex.1002.png"])

    def test_other_result_tools(self) -> None:
        self.assertEqual(self.result["preview_type"], "Image")
        self.assertTrue(self.result["compare_identical"])
        self.assertEqual(self.result["sequence"], {"missing": [], "black": []})

    # ---- failure messages ------------------------------------------------------

    def test_failure_messages_say_what_to_do(self) -> None:
        self.assertIn("list_aov_sources", self.result["bad_aov_message"])
        self.assertIn("/cameras/shot_cam", self.result["bad_camera_message"])
        self.assertIn("run_rop", self.result["wrong_rop_message"])
        self.assertIn("save_scene", self.result["unsaved_message"])


if __name__ == "__main__":
    unittest.main()
