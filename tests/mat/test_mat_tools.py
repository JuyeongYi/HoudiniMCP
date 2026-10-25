"""houdini_mcp_mat regression test.

Launches hython as a subprocess to run scenario.py and checks that the result is the expected
value. Same approach as tests/package_order - it also runs with the system python.

What is pinned here:

    - the pack registers and works without houdini_mcp_base (pack independence)
    - assign_material splices in instead of branching, and checks on the display
        node. If downstream deletes the assignment, verified=false
    - assign_texture inserts mtlxnormalmap for a normal map, and connects a height map
        to mtlxdisplacement
    - list_color_spaces does not create a node in the scene to read the default menu
    - MaterialX save / re-read / restore round trip

Run:
    python -m pytest tests/mat -q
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
    """Load scenario.py under a name dedicated to this test (to avoid conflicts with the scenarios of other packs)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_mat_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_mat")
"""Packages to put on PYTHONPATH. base is left out on purpose so that pack independence is also checked."""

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
        # The scenario prints error messages. Reading with the locale default codec breaks decoding.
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


class MatToolsTest(unittest.TestCase):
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
            "Some tools were never called in the scenario. "
            "Add calls to tests/mat/scenario.py.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_removed_tools_stay_removed(self) -> None:
        """Tools absorbed into other packs do not reappear (no tool duplication)."""
        names = set(self.result["registered"])
        # Wiring shaders, ports and graph are handled by base's connect_nodes / disconnect_input /
        # node_info(ports) / network_graph. list_presets was renamed to
        # list_material_presets (to avoid confusion with base list_node_presets).
        for gone in ("texture_info", "set_material_parms", "texture_parm_colorspaces",
                     "shader_graph", "connect_shader", "disconnect_shader",
                     "shader_inputs", "list_presets"):
            self.assertNotIn(gone, names)

    def test_create_material_wires_surface(self) -> None:
        self.assertTrue(self.result["create"]["surface_shader"].endswith("mtlxstandard_surface"))
        self.assertFalse(self.result["create"]["karma_exportable"])

    def test_normal_map_goes_through_normalmap(self) -> None:
        texture = self.result["texture"]
        self.assertEqual(len(texture["normal_inserted"]), 1)
        self.assertTrue(texture["normal_source_type"].startswith("mtlxnormalmap"))
        self.assertEqual(texture["normal_texture_signature"], "vector3")

    def test_height_map_goes_to_displacement(self) -> None:
        texture = self.result["texture"]
        self.assertEqual(texture["height_shader_type"], "mtlxdisplacement")
        self.assertEqual(texture["height_source"], [texture["height_texture"]])
        self.assertEqual(self.result["rebuilt_displacement_type"], "mtlxdisplacement")

    def test_normal_on_displacement_says_what_to_do(self) -> None:
        message = self.result["normal_on_displacement_message"]
        self.assertIn("output='surface'", message)

    def test_default_colorspace_menu_without_scene_change(self) -> None:
        menu = self.result["colorspace_default_menu"]
        self.assertGreater(menu["values"], 0)
        self.assertEqual(menu["created_nodes"], 0)
        self.assertTrue(self.result["colorspace_set"])
        self.assertIn("list_color_spaces", self.result["bad_colorspace_message"])

    def test_validate_and_preset_round_trip(self) -> None:
        self.assertTrue(self.result["validate"]["valid"], self.result["validate"]["problems"])
        self.assertTrue(self.result["saved"]["valid"])
        self.assertEqual(self.result["saved"]["suffix"], ".mtlx")
        self.assertEqual(self.result["preset_count"], 1)
        self.assertGreater(self.result["loaded_nodes"], 0)

    def test_sop_assignment_is_spliced_and_verified_downstream(self) -> None:
        sop = self.result["assign_sop"]
        self.assertEqual(sop["rewired"], ["/obj/castle/OUT"])
        self.assertEqual(sop["out_input"], sop["assign_node"])
        self.assertEqual(sop["verified_at"], "/obj/castle/OUT")
        self.assertTrue(sop["verified"])
        self.assertEqual(self.result["list_sop"], {"/mat/wall_stone": 6})

    def test_sop_assignment_dropped_downstream_is_not_verified(self) -> None:
        dropped = self.result["assign_sop_dropped"]
        self.assertFalse(dropped["verified"])
        self.assertIn("downstream", dropped["hint"])

    def test_lop_assignment_is_spliced_and_bound_on_stage(self) -> None:
        lop = self.result["assign_lop"]
        self.assertEqual(lop["rewired"], ["/stage/OUT"])
        self.assertEqual(lop["out_input"], lop["assign_node"])
        self.assertEqual(lop["verified_at"], "/stage/OUT")
        self.assertTrue(lop["verified"])
        self.assertEqual(lop["bound"], ["/wall_cube"])
        self.assertEqual(self.result["list_lop"], {lop["material"]: 1})

    def test_obj_assignment(self) -> None:
        self.assertTrue(self.result["assign_obj"])


if __name__ == "__main__":
    unittest.main()
