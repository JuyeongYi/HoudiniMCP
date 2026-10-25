"""houdini_mcp_lop regression test.

Launches hython as a subprocess, runs scenario.py, and checks that the stage results are the expected values.
Same approach as tests/package_order - it also runs on the system python.

What is pinned down here:

  - Pack independence: even with only the core and lop on PYTHONPATH and no base, everything registers and works
  - Every registered tool is called at least once
  - Setting an attribute (shadow) whose `_control` is none raises it to set so that it is actually written
  - create_light reports attributes not written to the stage (shaping with Spotlight off) as a warning
  - set_usd_attribute(values=...) sets several attributes with one node (one Undo) and finds and applies the
    API schema (ShapingAPI) that defines the attribute. If even one name is neither on the prim nor defined by an API
    (including attributes of other types), it fails without a node
  - The light-section keys (USD names) of prim_info go straight back into set_usd_attribute
  - Camera framing and light rig placement are right relative to the target and camera
  - Layout writes (absolute transform, active/inactive, SOP import) are reflected on the stage
  - Failure messages say what to do next

How to run:
    python -m pytest tests/lop -q
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """Load scenario.py under a name dedicated to this test (because every pack has a file of the same name)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_lop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_lop")
"""Packages to put on PYTHONPATH. base is not included - pack independence is checked here."""

TIMEOUT = 600


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # If Git Bash's HOME remains, the pref directory goes astray (see the harness comment).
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


class LopToolsTest(unittest.TestCase):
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
            "Add calls to tests/lop/scenario.py.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_registers_without_base(self) -> None:
        names = set(self.result["registered"])
        for expected in ("stage_info", "usd_schema_info", "set_prim_transform",
                         "create_camera", "set_light_link", "create_light_rig",
                         "validate_stage"):
            self.assertIn(expected, names)
        self.assertNotIn("list_variants", names)
        # Reading and writing light values is one each, prim_info / set_usd_attribute (one tool per concept).
        self.assertNotIn("set_light", names)
        self.assertNotIn("light_info", names)

    # --- Layout -------------------------------------------------------------

    def test_import_sop_into_empty_stage(self) -> None:
        imported = self.result["import_sop"]
        self.assertTrue(imported["resolved"])
        self.assertEqual(imported["children"], ["mesh_0"])
        self.assertEqual(imported["rewired"], [])
        self.assertEqual(imported["source"]["prims"], 6)

    def test_set_prim_transform_is_absolute(self) -> None:
        local = self.result["transform_local"]
        self.assertAlmostEqual(local["before"]["translate"][0], 1.0, places=5)
        for got, want in zip(local["world"], (0.0, 3.0, 0.0)):
            self.assertAlmostEqual(got, want, places=5)

    def test_set_prim_transform_world_space(self) -> None:
        placed = self.result["transform_world"]
        for got, want in zip(placed["world"], (4.0, 0.0, 0.0)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(placed["after"]["rotate"][1], 45.0, places=3)

    def test_prim_active_round_trip(self) -> None:
        self.assertEqual(self.result["deactivate"], [{"path": "/world/crate", "active": False}])
        self.assertEqual(self.result["reactivate"], [{"path": "/world/crate", "active": True}])

    # --- Queries / schema ----------------------------------------------------

    def test_schema_info_gives_types_and_parm_names(self) -> None:
        light = self.result["schema_sphere_light"]
        self.assertEqual(light["name"], "SphereLight")
        self.assertEqual(light["pattern"], "%type:UsdLuxSphereLight")
        intensity = {p["name"]: p for p in light["properties"]}["inputs:intensity"]
        self.assertEqual(intensity["type"], "float")
        self.assertEqual(intensity["lop_parm"], "xn__inputsintensity_i0a")
        self.assertIn("inputs:shaping:cone:angle", self.result["schema_shaping"])
        self.assertIn("Mesh", self.result["schema_abstract"])
        self.assertIn("SphereLight", self.result["schema_list"])
        self.assertIn("SphereLight", self.result["messages"]["schema_unknown"])

    def test_attribute_round_trip_and_hints(self) -> None:
        radius = self.result["radius_after"]
        self.assertEqual(radius["set"], {"radius": 2.0})
        self.assertEqual(radius["types"], {"radius": "double"})
        self.assertEqual(radius["applied"], [])
        self.assertTrue(radius["node"].endswith("/set_radius"))
        self.assertIn("radius", self.result["messages"]["attr_missing"])
        self.assertIn("usd_schema_info", self.result["messages"]["attr_missing"])
        self.assertIn("type_name", self.result["messages"]["attr_missing"])
        self.assertIn("float3", self.result["messages"]["attr_bad_type"])

    def test_schema_typed_attribute_applies_its_api(self) -> None:
        typed = self.result["schema_typed_attr"]
        self.assertEqual(typed["types"], {"inputs:shaping:focus": "float"})
        self.assertEqual(typed["applied"], ["ShapingAPI"])
        self.assertAlmostEqual(typed["set"]["inputs:shaping:focus"], 0.5, places=5)

    def test_variant_switch_changes_value(self) -> None:
        self.assertTrue(self.result["reference"]["resolved"])
        self.assertEqual(self.result["variant"], "big")
        self.assertEqual(self.result["variant_radius"], 10.0)
        self.assertIn("reference", self.result["arcs"])

    # --- Camera -------------------------------------------------------------

    def test_camera_frames_target(self) -> None:
        cam = self.result["camera"]
        framing = cam["framing"]
        center = framing["center"]
        # direction [0,0,1] - the camera stands in front of the target (+Z).
        self.assertAlmostEqual(cam["world"][0], center[0], places=4)
        self.assertAlmostEqual(cam["world"][1], center[1], places=4)
        self.assertGreater(cam["world"][2], center[2] + framing["radius"])
        self.assertAlmostEqual(cam["focal"], 35.0, places=4)
        self.assertAlmostEqual(cam["v_ap"] / cam["h_ap"], 1080 / 1920, places=3)
        # The bounding sphere fits within the vertical field of view.
        half = math.radians(cam["vfov"]) / 2.0
        self.assertLessEqual(framing["radius"] / math.sin(half), framing["distance"] + 1e-6)
        self.assertLess(cam["clip"][0], framing["distance"] - framing["radius"])
        self.assertIn("frame_prims", self.result["messages"]["camera_direction_alone"])

    # --- Lights -------------------------------------------------------------

    def test_create_light_raises_none_controls(self) -> None:
        parms = {p["usd"]: p for p in self.result["create_light"]["parms"]}
        shadow = parms["inputs:shadow:color"]
        self.assertEqual(shadow["control"]["was"], "none")
        self.assertEqual(shadow["control"]["now"], "set")
        self.assertIn("inputs:radius", parms)

    def test_create_light_reports_attributes_missing_from_stage(self) -> None:
        # A light LOP with Spotlight toggled off does not use shaping. Only those names go into the warning.
        warnings = self.result["create_light"]["warnings"]
        missed = [w for w in warnings if "not written to the stage" in w]
        self.assertEqual(len(missed), 1, warnings)
        self.assertIn("inputs:shaping:cone:angle", missed[0])
        self.assertIn("set_usd_attribute", missed[0])
        self.assertNotIn("inputs:radius", missed[0])
        self.assertNotIn("inputs:shadow:color", missed[0])

    def test_light_rig_follows_camera(self) -> None:
        rig = self.result["rig"]
        self.assertEqual(rig["count"], 4)
        center = rig["reference"]["center"]
        placements = {p["name"]: p for p in rig["placements"]}
        # The camera is at +Z, so key is +X (right) and +Z (front), and rim is -Z (behind).
        self.assertGreater(placements["key_light"]["translate"][0], center[0])
        self.assertGreater(placements["key_light"]["translate"][2], center[2])
        self.assertLess(placements["fill_light"]["translate"][0], center[0])
        self.assertLess(placements["rim_light"]["translate"][2], center[2])

    def test_values_set_several_attributes_in_one_node(self) -> None:
        tuned = self.result["values_set"]
        self.assertEqual(tuned["new_nodes"], 1)
        self.assertEqual(tuned["set"]["inputs:intensity"], 8.0)
        self.assertAlmostEqual(tuned["set"]["inputs:diffuse"], 0.8, places=5)
        self.assertEqual(tuned["set"]["inputs:shaping:cone:angle"], 40.0)
        self.assertIs(tuned["set"]["inputs:shadow:enable"], False)
        self.assertEqual(tuned["types"]["inputs:shaping:cone:angle"], "float")
        # The light LOP already applied the shadow API, so only shaping is newly applied.
        self.assertEqual(tuned["applied"], ["ShapingAPI"])
        self.assertEqual(tuned["warnings"], [])

    def test_values_call_is_one_undo_step(self) -> None:
        tuned = self.result["values_set"]
        self.assertEqual(tuned["undo_top"], "MCP: Set USD attributes")
        self.assertEqual(tuned["undo_second"], tuned["undo_top_before"])
        undone = self.result["values_undo"]
        self.assertTrue(undone["node_gone"])
        self.assertEqual(undone["intensity"], 5.0)
        self.assertFalse(undone["shaping_applied"])
        self.assertTrue(self.result["values_redo"])

    def test_prim_info_light_section(self) -> None:
        self.assertFalse(self.result["prim_info"]["has_light"])
        section = self.result["light_section"]
        self.assertEqual(section["light_type"], "sphere")
        attrs = section["attributes"]
        for name in ("inputs:intensity", "inputs:exposure", "inputs:color",
                     "inputs:enableColorTemperature", "inputs:colorTemperature",
                     "inputs:normalize", "inputs:diffuse", "inputs:specular", "inputs:radius"):
            self.assertIn(name, attrs)
        self.assertEqual(attrs["inputs:intensity"], 8.0)
        self.assertAlmostEqual(attrs["inputs:radius"], 0.2, places=5)
        # Shape attributes belong only to that light type; shaping and shadow are grouped separately.
        self.assertNotIn("inputs:width", attrs)
        self.assertFalse(any(n.startswith(("inputs:shaping:", "inputs:shadow:")) for n in attrs))
        shaping, shadow = section["shaping"], section["shadow"]
        self.assertTrue(shaping["applied"])
        self.assertEqual(shaping["attributes"]["inputs:shaping:cone:angle"], 40.0)
        self.assertEqual(shaping["attributes"]["inputs:shaping:ies:file"], "")
        self.assertTrue(shadow["applied"])
        self.assertIs(shadow["attributes"]["inputs:shadow:enable"], False)
        for link in ("light_link", "shadow_link"):
            self.assertEqual(set(section[link]), {"include_root", "includes", "excludes"})
        self.assertEqual(len(section["world_position"]), 3)
        self.assertAlmostEqual(math.hypot(*section["world_direction"]), 1.0, places=5)

    def test_light_section_round_trips_into_set_usd_attribute(self) -> None:
        trip = self.result["round_trip"]
        self.assertEqual(trip["set"], trip["sent"])
        self.assertIn("inputs:shaping:cone:angle", trip["sent"])
        self.assertEqual(trip["intensity"], 6.0)
        self.assertEqual(trip["applied"], [])
        self.assertEqual(trip["warnings"], [])

    def test_attribute_of_other_light_type_fails_with_owners(self) -> None:
        message = self.result["messages"]["attr_other_light_type"]
        self.assertIn("Nothing was authored: 1 of 2", message)
        self.assertIn("'inputs:radius'", message)
        self.assertIn("DistantLight", message)
        self.assertIn("SphereLight", message)
        self.assertIn("type_name", message)
        self.assertNotIn("'inputs:angle'", message)

    def test_set_usd_attribute_form_errors(self) -> None:
        messages = self.result["messages"]
        both = messages["attr_both_forms"]
        self.assertIn("not both", both)
        self.assertIn("values", both)
        self.assertIn("values", messages["attr_no_form"])
        self.assertIn("name + value", messages["attr_no_form"])
        self.assertIn("type_name only works with name + value", messages["attr_values_type_name"])
        # inputs:brightness belongs to a light filter (KarmaGelLightFilter), so it is not written to a light.
        unknown = messages["attr_values_unknown"]
        self.assertIn("Nothing was authored: 1 of 2", unknown)
        self.assertIn("'inputs:brightness'", unknown)
        self.assertIn("type_name", unknown)
        self.assertNotIn("'inputs:intensity'", unknown)
        ambiguous = messages["attr_ambiguous_api"]
        self.assertIn("several API schemas", ambiguous)
        self.assertIn("MeshLightAPI", ambiguous)
        self.assertIn("type_name", ambiguous)
        self.assertIn("relationship", messages["attr_relationship"])
        self.assertIn("set_light_link", messages["attr_relationship"])
        self.assertEqual(self.result["rejected_new_nodes"], 0)

    def test_light_link_excludes_geometry(self) -> None:
        link = self.result["light_link"]
        self.assertEqual(link["collection"]["excludes"], ["/world/crate"])
        self.assertTrue(link["collection"]["include_root"])
        self.assertTrue(any(p.startswith("/world/crate") for p in link["unlinked"]))
        self.assertIn("/world/ball", link["linked"])

    def test_validate_sees_camera_and_lights(self) -> None:
        check = self.result["validate"]
        self.assertGreaterEqual(check["camera_count"], 1)
        self.assertGreaterEqual(check["light_count"], 5)
        self.assertNotIn("no_camera", check["kinds"])
        self.assertNotIn("no_lights", check["kinds"])


if __name__ == "__main__":
    unittest.main()
