"""houdini_mcp_io regression test.

Launches hython as a subprocess, runs scenario.py and checks the result (same approach as tests/sop).
It also runs on the system python.

What is pinned down here:

  - Pack independence: all tools register even with only the core and io on PYTHONPATH (base is not
    imported)
  - Disk output is a ROP: write_geometry leaves a /out Geometry ROP, and for the same target
    it rewrites the ROP
  - frame_range does not lose to the ROP's $FSTART/$FEND expressions (given 3~5, three files)
  - A background run writes the job file according to the common job-file convention
  - The USD ROP writes the file (.usdnc on Apprentice) - a correction of the earlier "does not write" measurement
  - glTF export and reread; FBX goes through import_fbx, not the File SOP

How to run:
    python -m pytest tests/io -q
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
    """Load scenario.py under a name dedicated to this test (every pack has a scenario.py, so the names collide)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_io_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_io")
"""Packages to put on PYTHONPATH. base is deliberately left out to check pack independence."""

TIMEOUT = 900


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    env.pop("HOME", None)  # If Git Bash's HOME remains, the pref directory goes astray.
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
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


class IoToolsTest(unittest.TestCase):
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

    def test_pack_does_not_import_base(self) -> None:
        self.assertFalse(self.result["base_imported"])
        self.assertFalse(self.result["base_imported_end"])

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. Add calls to tests/io/scenario.py.",
        )
        for expected in ("write_geometry", "export_usd", "export_alembic", "export_fbx",
                         "export_gltf", "export_formats", "probe_file", "import_geometry",
                         "import_fbx", "import_scene"):
            self.assertIn(expected, self.result["registered"])

    def test_write_geometry_uses_named_rop(self) -> None:
        single = self.result["write_single"]
        self.assertTrue(single["all_verified"])
        self.assertEqual(single["points"], 8)
        self.assertEqual(single["rop_type"], "geometry")
        self.assertEqual(single["rop_comment"], "Regression single frame write")

    def test_write_geometry_guards(self) -> None:
        self.assertIn("error", self.result["write_again"])
        self.assertIn("export_usd", self.result["write_usd_reject"]["error"])
        self.assertFalse(self.result["write_empty"]["all_verified"])

    def test_frame_range_beats_rop_expressions(self) -> None:
        seq = self.result["write_seq"]
        self.assertEqual(seq["files"], ["wall.0003.bgeo.sc", "wall.0004.bgeo.sc", "wall.0005.bgeo.sc"])
        self.assertTrue(seq["all_verified"])
        self.assertTrue(seq["rop_reused"])

    def test_background_leaves_user_hip_alone(self) -> None:
        """A background run reads a copy. It does not save the user's .hip."""
        state = self.result["hip_untouched"]
        before, after = state["before"], state["after"]
        self.assertTrue(before["unsaved"], "The scenario failed to dirty the session")
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["digest"], before["digest"])
        self.assertEqual(after["mtime_ns"], before["mtime_ns"])
        self.assertTrue(after["unsaved"], "The \"unsaved\" state is gone - the scene was saved")
        self.assertFalse(after["backup_dir"], "A $HIP/backup copy was left in the user's folder")

    def test_background_writes_job_file(self) -> None:
        bg = self.result["background"]
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, bg["job_keys"])
        self.assertEqual(bg["pack"], "houdini_mcp_io")
        self.assertEqual(bg["kind"], "rop")
        self.assertEqual(bg["frame_range"], [1.0, 2.0, 1.0])
        if bg.get("finished") and bg.get("returncode") == 0:
            # The output was set to $HIP/bg. It is written here only if the background that read the copy
            # restored $HIP to the original scene directory.
            self.assertEqual(bg["files"], ["wall.0001.bgeo.sc", "wall.0002.bgeo.sc"])

    def test_usd_rop_writes_and_verifies(self) -> None:
        usd = self.result["usd"]
        self.assertTrue(usd["verified"])
        self.assertEqual(usd["rop_type"], "usd_rop")
        self.assertEqual(usd["up_axis"], "Y")
        self.assertEqual(usd["default_prim"], "/wall_body")
        if self.result["license"].startswith("Apprentice"):
            self.assertEqual(usd["file"], "wall.usdnc")
        self.assertFalse(self.result["usd_sidecar"])
        self.assertEqual(self.result["usd_anim"]["start"], 1.0)
        self.assertEqual(self.result["usd_anim"]["end"], 3.0)
        self.assertTrue(self.result["usd_lop"]["verified"])
        self.assertFalse(self.result["usd_empty"]["verified"])

    def test_gltf_export(self) -> None:
        gltf = self.result["gltf"]
        self.assertTrue(gltf["verified"])
        self.assertEqual(gltf["triangles"], 12)
        self.assertEqual(gltf["container"], "glb")
        self.assertTrue(self.result["gltf_obj"]["verified"])

    def test_gltf_object_export_ignores_sibling_null(self) -> None:
        # Regression: with a null in /obj, the OBJ export had 0 meshes (the ROP writes only the last root).
        obj = self.result["gltf_obj"]
        self.assertEqual(obj["meshes"], 1)
        self.assertEqual(obj["node_names"], ["castle"])
        self.assertEqual(obj["objpath"], "/obj/castle")
        self.assertIn("has 2 root objects", self.result["gltf_multi_root"]["error"])
        self.assertEqual(self.result["gltf_single_root"], {"verified": True, "meshes": 1})

    def test_alembic_fbx_license(self) -> None:
        if self.result["license"].startswith("Apprentice"):
            self.assertTrue(self.result["abc"]["refused"])
            self.assertTrue(self.result["fbx"]["refused"])
        else:
            self.assertTrue(self.result["abc"]["verified"])
            self.assertTrue(self.result["fbx"]["verified"])
            self.assertEqual(self.result["fbx"]["scope"], "sop")
            self.assertTrue(self.result["fbx"]["binary"])

    def test_probe_file_kinds(self) -> None:
        probe = self.result["probe"]
        self.assertEqual(probe["bgeo"]["kind"], "geometry")
        self.assertEqual(probe["glb"]["kind"], "gltf")
        self.assertEqual(probe["glb"]["content"]["triangles"], 12)
        self.assertEqual(probe["fbx"]["kind"], "fbx")
        self.assertTrue(probe["fbx"]["content"]["signature_ok"])
        self.assertFalse(probe["fbx"]["content"]["binary"])
        self.assertIn("import_fbx", probe["fbx"]["note"])
        self.assertEqual(probe["abc"]["kind"], "alembic")
        self.assertGreater(probe["abc"]["content"]["points"], 0)
        self.assertEqual(probe["seq"]["file_count"], 3)

    def test_import_paths(self) -> None:
        self.assertTrue(self.result["import_glb"]["type"].startswith("gltf"))
        self.assertGreater(self.result["import_glb"]["points"], 0)
        self.assertIn("import_character", self.result["import_fbx_reject"]["error"])
        fbx = self.result["import_fbx"]
        self.assertEqual(fbx["subnet_name"], "tri_fbx")
        self.assertEqual(fbx["comment"], "Regression FBX scene import")
        self.assertEqual(fbx["counts"].get("geometry"), 1)
        # The minimal FBX made by hand brings in only a geo object and creates no SOP (measured).
        # The point count is checked in the GUI with a real FBX.
        self.assertGreaterEqual(self.result["import_scene"]["total_added"], 1)


if __name__ == "__main__":
    unittest.main()
