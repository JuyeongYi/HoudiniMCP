"""houdini_mcp_sop regression test.

Launches hython as a subprocess to run scenario.py and checks that the cooked result is the expected
value. Same approach as tests/package_order - it also runs with the system python.

What is pinned here:

    - manipulation tools return before/after statistics (second principle)
    - the numpy bulk path yields real values (third principle)
    - create_attributes takes class/type/typeinfo (optional) per element and uses one {} block per attribute
        in a single detail wrangle, and builds matrices, int type info, arrays and strings (quotes, $, backticks,
        backslashes) as they are; an omitted typeinfo follows the Houdini default (only standard names automatic, the rest none),
        and mismatching combinations are rejected together with how to fix them
    - set_attrib_typeinfo fixes the meaning of VEX-made attributes so the Transform result changes,
        rewires the nodes below (including dots) to the new node, is undone by a single Undo, and on failure
        restores the node and connections to their state before the call
    - failure messages say what to do next
    - a failed call deletes the nodes it created and restores the display flag
    - the loop block wiring (blockpath) actually cooks
    - mesh_report catches open edges, flipped faces and overlapping points
    - single-node wrapper tools do not come back (use create_node + set_parms)
    - registration works without base (pack independence)

Run:
    python -m pytest tests/sop -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """Load scenario.py under a name dedicated to this test.

    Each pack has its own tests/<pack>/scenario.py, so with `from scenario import ...` whichever is
    loaded first takes sys.modules["scenario"], and the one loaded later ends up using another
    pack's MARKER. This file got hit twice - once the rig
    test and once the paths test was collected first and 17 tests broke wholesale.
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_sop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_sop")
"""Packages to put on PYTHONPATH. Packs are independent, so only the server registry is needed to run."""

PACK_SOURCE = REPO / "houdini_mcp_sop"
"""Source location used for the pack independence check."""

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
        # The scenario prints error messages. Reading with the locale default codec (Windows Korean
        # environments use cp949) breaks decoding.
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


class SopToolsTest(unittest.TestCase):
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
        # If one module breaks, register_pack skips only that module, so check that
        # each module has one representative tool.
        for expected in (
            "merge_sops",           # create
            "set_attrib_typeinfo",  # attribs
            "uv_report",            # uv
            "create_loop_block",    # loops
            "mesh_report",          # check
            "nearest_point",        # query
        ):
            self.assertIn(expected, names)

    def test_pack_does_not_import_other_packs(self) -> None:
        """Packs are independent of each other. Do not import any pack other than houdini_mcp (the core).

        It cannot be judged by whether the import works inside hython - a Houdini package in the
        user's environment may already have loaded base. Read the source directly.
        """
        pattern = re.compile(r"^\s*(?:from|import)\s+(houdini_mcp_\w+)", re.MULTILINE)
        offenders = {}
        for source in PACK_SOURCE.rglob("*.py"):
            found = {m for m in pattern.findall(source.read_text(encoding="utf-8"))
                     if m != "houdini_mcp_sop"}
            if found:
                offenders[source.name] = sorted(found)
        self.assertEqual(offenders, {})
        package_json = json.loads(
            (REPO / "packages" / "houdini_mcp_sop.json").read_text(encoding="utf-8")
        )
        self.assertEqual(package_json["requires"], ["houdini_mcp"])

    def test_tools_moved_to_base_are_gone(self) -> None:
        """Tools moved to base and tools replaced by create_node(report=True) must not remain."""
        names = set(self.result["registered"])
        for moved in ("attrib_stats", "group_members", "prim_intrinsics",
                      "mirror_geometry", "skin_sections"):
            self.assertNotIn(moved, names)

    def test_single_node_wrappers_are_gone(self) -> None:
        """No wrapper that places a single node and sets parameters - create_node + set_parms does it."""
        names = set(self.result["registered"])
        for removed in (
            "create_primitive", "create_curve", "bevel", "extrude_faces", "bridge_edges",
            "revolve_profile", "boolean_op", "convert_geometry", "triangulate",
            "remesh_geometry", "reduce_polygons", "transform_geometry", "delete_geometry",
            "add_normals", "create_group", "uv_project", "auto_uv",
        ):
            self.assertNotIn(removed, names)

    def test_every_registered_tool_was_called(self) -> None:
        """No tool may be registered yet never called.

        If you add a tool and forget to put it in the scenario, that tool is shipped
        unverified. It is a kind of hole static analysis does not catch, so it is blocked here.
        """
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called in the scenario. "
            "Add calls to tests/sop/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_copy_to_points_reports_both_inputs(self) -> None:
        """copy_to_points goes through report() and gives before/after together with the input counts."""
        copied = self.result["copy_to_points"]
        self.assertIn("source", copied["inputs"])
        self.assertIn("target", copied["inputs"])
        expected = (copied["inputs"]["source"]["prims"]
                    * copied["inputs"]["target"]["points"])
        self.assertEqual(copied["after"]["prims"], expected)

    def test_volume_info_reads_vdb(self) -> None:
        self.assertEqual(self.result["volume"]["count"], 1)
        self.assertTrue(self.result["volume"]["is_sdf"])

    def test_export_attribute_writes_numpy_shape(self) -> None:
        exported = self.result["export_attribute"]
        self.assertEqual(exported["shape"][1], 3)
        self.assertEqual(exported["dtype"], "float32")

    def test_create_attributes_schema(self) -> None:
        """name, class and type are required per element, and typeinfo is optional, one of 12 values."""
        schema = self.result["schema"]
        self.assertEqual(schema["create_required"], ["attributes", "comment", "path"])
        self.assertEqual(schema["spec_required"], ["class", "name", "type"])
        self.assertEqual(len(schema["spec_typeinfo_enum"]), 12)
        self.assertIn("matrix3", schema["spec_type_enum"])
        self.assertIn("string[]", schema["spec_type_enum"])

    def test_create_attributes_sets_class_type_and_typeinfo(self) -> None:
        created = self.result["created"]
        expected = {
            "pscale": ("float", 1, "none"),
            "orient": ("vector4", 4, "quaternion"),
            "up": ("vector", 3, "vector"),
            "N": ("vector", 3, "normal"),          # omitted - a standard name, so Houdini decides
            "anchor": ("vector", 3, "point"),
            "wind": ("vector", 3, "none"),         # omitted - user names are none
            "Cd": ("vector4", 4, "color"),
            "homogeneous": ("vector4", 4, "hpoint"),
            "uv": ("vector2", 2, "texturecoord"),
            "xform": ("matrix", 16, "matrix"),
            "rot": ("matrix3", 9, "matrix"),
            "piece": ("int", 1, "integer-blend"),
            "variant": ("string", 1, "none"),
            "label": ("string", 1, "none"),
        }
        for name, (kind, size, typeinfo) in expected.items():
            self.assertEqual(created[name], {"type": kind, "size": size, "typeinfo": typeinfo}, name)
        self.assertEqual(created["ids"]["type"], "int[]")
        self.assertEqual(created["tags"]["type"], "string[]")
        self.assertEqual(self.result["created_on_geometry"], {
            "up": "vector", "N": "normal", "wind": "none", "Cd": "color", "uv": "texturecoord",
            "xform": "matrix", "rot": "matrix",
            "piece": "arithmetic_integer",  # name read by HOM. The tool returns it in the VEX vocabulary as integer-blend
        })
        self.assertTrue(any("wind" in note for note in self.result["create_notes"]))

    def test_create_attributes_is_one_detail_wrangle_with_blocks(self) -> None:
        self.assertEqual(self.result["create_class"], "detail")
        self.assertEqual(self.result["create_blocks"], 16)  # one {} block per attribute

    def test_create_attributes_values(self) -> None:
        values = self.result["created_values"]
        self.assertEqual(values["pscale"], 0.25)
        self.assertEqual(values["homogeneous"], [0.0, 0.0, 0.0, 1.0])  # vector4 default
        self.assertEqual(values["xform"], [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0])
        self.assertEqual(values["rot"], [1.0, 0, 0, 0, 2.0, 0, 0, 0, 3.0])
        self.assertTrue(values["variant_ok"])  # quotes, $HIP, backticks and backslashes come through as they are
        self.assertEqual(values["ids"], [1, 2, 3])
        self.assertEqual(values["tags"], ["a", "b"])
        self.assertEqual(values["label"], "castle")

    def test_create_attributes_overwrites_an_existing_attribute(self) -> None:
        """An existing attribute of the same type has all elements of its class overwritten with the new value."""
        self.assertEqual(self.result["overwrite"], {"first": 1.0, "last": 1.0, "existed": True})

    def test_create_attributes_rejects_bad_entries(self) -> None:
        """Mismatching elements are rejected before creating a node, telling the accepted values and the way to go."""
        messages = self.result["create_bad_messages"]
        self.assertIn("Values that fit vector", messages["quaternion_on_vector"])
        self.assertIn("needs", messages["normal_on_int"])
        self.assertIn("already exists", messages["existing_type"])
        self.assertIn("not a valid attribute name", messages["bad_name"])
        self.assertIn("given twice", messages["duplicate"])
        self.assertIn("needs 9 numbers", messages["matrix_size"])
        self.assertIn("unknown key(s): group", messages["group_key"])  # values fill the whole class only

    def test_nearest_point_uses_acceleration(self) -> None:
        self.assertEqual(self.result["nearest"]["found"], 3)
        self.assertGreater(self.result["nearest"]["first_distance"], 0.0)

    def test_failed_call_rolls_back_nodes_and_display(self) -> None:
        """SV-11: a failed call leaves no half-built nodes or display flag behind."""
        self.assertEqual(self.result["rollback"],
                         {"children_same": True, "display_same": True})
        # Fails at the menu token after creating the node - tells the usable values and deletes the node.
        self.assertIn("centroid", self.result["bad_pivot_message"])
        self.assertIn("were removed", self.result["bad_pivot_message"])
        # The vector4 value count is filtered out before creating the node.
        self.assertIn("needs 4 numbers", self.result["bad_vector4_message"])

    def test_uv_report_counts_islands(self) -> None:
        # UVUnwrap is a box projection, so each face of the box becomes an island.
        uv = self.result["uv"]
        self.assertEqual(uv["islands"], 6)
        self.assertEqual(uv["owner"], "vertex")
        self.assertEqual(uv["count"], 24)

    def test_missing_input_hints_point_to_create_node(self) -> None:
        """Tells which node to create with create_node in place of the removed wrapper."""
        for key in ("uv_missing_message", "volume_missing_message"):
            message = self.result[key]
            self.assertIn("create_node", message)
            for removed in ("uv_project", "auto_uv", "convert_geometry"):
                self.assertNotIn(removed, message)
        self.assertIn("uvunwrap", self.result["uv_missing_message"])
        self.assertIn("vdbfrompolygons", self.result["volume_missing_message"])

    def test_loop_blocks_cook(self) -> None:
        loops = self.result["loops"]
        # Per piece: the 6 faces of the box go through one by one and are collected as 6 again.
        self.assertEqual(loops["pieces"]["prims"], 6)
        self.assertEqual(loops["pieces"]["iterations"], 6)
        self.assertIsNone(loops["pieces"]["piece"]["attrib"])
        self.assertTrue(loops["pieces"]["end_is_display"])
        # Feedback: the body is empty, so as is.
        self.assertEqual(loops["feedback"]["prims"], 6)
        self.assertEqual(loops["feedback"]["iterations"], 3)
        # Count: collects the whole input 4 times.
        self.assertEqual(loops["count"]["prims"], 24)
        self.assertEqual(loops["count"]["iterations"], 4)

    def test_loop_rejects_missing_piece_attrib_with_listing(self) -> None:
        message = self.result["loop_bad_attrib"]
        self.assertIn("no_such_attrib", message)
        self.assertIn("connectivity", message)

    def test_mesh_report_on_closed_box(self) -> None:
        closed = self.result["mesh"]["closed"]
        self.assertTrue(closed["clean"])
        self.assertTrue(closed["closed"])
        self.assertEqual(closed["open_edges"]["count"], 0)
        self.assertEqual(closed["non_manifold_edges"]["count"], 0)
        self.assertEqual(closed["degenerate_prims"]["count"], 0)
        self.assertEqual(closed["duplicate_points"], 0)
        self.assertEqual(closed["inconsistent_winding_edges"], 0)
        self.assertFalse(closed["inverted"])

    def test_mesh_report_finds_problems(self) -> None:
        mesh = self.result["mesh"]
        # Box with the bottom face deleted: 4 open edges, the sample has the p<a>-<b> shape.
        self.assertEqual(mesh["opened"]["open_edges"], 4)
        self.assertFalse(mesh["opened"]["clean"])
        self.assertTrue(mesh["opened"]["samples"][0].startswith("p"))
        # Box with everything flipped: negative volume.
        self.assertTrue(mesh["inverted"]["inverted"])
        self.assertLess(mesh["inverted"]["signed_volume"], 0.0)
        # Flipping only one face gives 4 edges of that face in the same direction as the neighbor.
        self.assertEqual(mesh["flipped"], 4)
        # Merging two identical boxes makes 8 points overlap.
        self.assertEqual(mesh["duplicated"], 8)
        # An open curve is excluded from the edge check.
        self.assertEqual(mesh["curve"]["skipped"], 1)
        self.assertEqual(mesh["curve"]["open_edges"], 0)

    def test_sop_report_diffs_foreign_node(self) -> None:
        report = self.result["sop_report"]
        self.assertTrue(report["cook_ok"])
        self.assertTrue(report["compare_to"].endswith("wall_body"))
        self.assertEqual(report["delta"], {"points": 0, "prims": 0, "vertices": 0})
        self.assertIn("mass", report["changes"]["attributes"]["point"]["added"])
        self.assertIsNone(self.result["sop_report_generator"])
        self.assertEqual(self.result["sop_report_broken"],
                         {"cook_ok": False, "has_notes": True})

    def test_create_tools_keep_display_flag_by_default(self) -> None:
        self.assertTrue(self.result["display_kept_by_default"])

    def test_merge_sops_reports_counts_and_mismatch(self) -> None:
        merge = self.result["merge"]
        self.assertEqual(len(merge["inputs"]), 2)
        self.assertEqual(merge["points"], merge["sum_points"])
        self.assertTrue(merge["is_display"])
        # Cd exists only on the sphere - it should be pointed out that the box side is filled with the default.
        names = {(klass, name) for klass, name, _ in merge["mismatch"]}
        self.assertIn(("point", "Cd"), names)
        self.assertIn("/obj", self.result["merge_cross_network_message"])

    def test_volume_info_checks_range(self) -> None:
        message = self.result["volume_range_message"]
        self.assertIn("out of range", message)
        self.assertIn("prim_number", message)

    # --- set_attrib_typeinfo -------------------------------------------------

    def test_vex_leaves_rest_without_type_info(self) -> None:
        """Measured pin: VEX-made rest and arbitrary vectors have no type info, and int is integer."""
        self.assertEqual(self.result["vex_made_typeinfo"],
                         {"rest": "none", "aim": "none", "piece": "nonarithmetic_integer"})

    def test_set_attrib_typeinfo_reads_back_before_and_after(self) -> None:
        typed = self.result["set_typeinfo"]
        self.assertEqual(typed["attributes"], {
            "point:aim": ["none", "vector"],
            "point:rest": ["none", "point"],
            "point:piece": ["integer", "integer-blend"],
            "prim:facing": ["none", "normal"],
        })
        self.assertEqual(typed["delta"], {"points": 0, "prims": 0, "vertices": 0})

    def test_set_attrib_typeinfo_builds_one_detail_wrangle(self) -> None:
        typed = self.result["set_typeinfo"]
        self.assertTrue(typed["path"].endswith("/prim_facing_typeinfo"))
        self.assertEqual(typed["class"], "detail")
        self.assertEqual(typed["comment"], "Mark VEX-made attributes so Transform treats them right")
        code = [line for line in typed["snippet"].splitlines()
                if line.strip() and not line.lstrip().startswith("//")]
        self.assertEqual(code, [
            'setattribtypeinfo(0, "point", "aim", "vector");',
            'setattribtypeinfo(0, "point", "rest", "point");',
            'setattribtypeinfo(0, "point", "piece", "integer-blend");',
            'setattribtypeinfo(0, "prim", "facing", "normal");',
        ])
        # The display=False default does not move the display flag.
        self.assertFalse(typed["is_display"])

    def test_set_attrib_typeinfo_changes_what_transform_does(self) -> None:
        """ry=90, tx=10 Transform: before type info rest and aim stay as they are; afterwards rest moves with P
        (point) and aim only rotates (vector)."""
        before = self.result["transform_before_typeinfo"]
        after = self.result["transform_after_typeinfo"]
        self.assertNotEqual(before["rest"], before["P"])
        self.assertEqual(before["aim"], [1.0, 0.0, 0.0])
        self.assertEqual(after["rest"], after["P"])
        self.assertEqual(after["aim"], [0.0, 0.0, -1.0])

    def test_set_attrib_typeinfo_insert_rewires_downstream(self) -> None:
        typed = self.result["set_typeinfo"]
        parent = self.result["faced_path"].rsplit("/", 1)[0]
        self.assertEqual(typed["rewired"],
                         [[f"{parent}/__dot1", 0], [f"{parent}/spin_and_shift", 0]])
        self.assertEqual(typed["spin_input"], typed["path"])
        self.assertEqual(typed["dot_input"], typed["path"])
        self.assertEqual(typed["after_dot_input"], typed["path"])

    def test_set_attrib_typeinfo_is_one_undo_step(self) -> None:
        self.assertEqual(self.result["set_typeinfo_undo"],
                         {"top": "MCP: Set attribute type info", "one_step": True})
        faced = self.result["faced_path"]
        self.assertEqual(self.result["set_typeinfo_undone"],
                         {"node_gone": True, "spin_input": faced, "dot_input": faced})

    def test_set_attrib_typeinfo_schema_lists_all_values(self) -> None:
        schema = self.result["schema"]
        self.assertIn("typeinfo", schema["typeinfo_required"])
        self.assertIn("comment", schema["typeinfo_required"])
        self.assertEqual(schema["typeinfo_values"], [
            "none", "point", "hpoint", "vector", "normal", "color", "matrix",
            "quaternion", "indexpair", "integer", "integer-blend", "texturecoord",
        ])

    def test_set_attrib_typeinfo_rejects_bad_requests(self) -> None:
        messages = self.result["typeinfo_bad_messages"]
        # quaternion on 3 floats: gives what is needed together with the matching values.
        self.assertIn("4 floats", messages["quaternion_on_vector"])
        self.assertIn("Values that fit it: none, point, vector, normal, color, texturecoord",
                      messages["quaternion_on_vector"])
        # A name present in both classes is told to be picked with "class:name".
        self.assertIn("class:name", messages["ambiguous"])
        self.assertIn("point, prim", messages["ambiguous"])
        # A missing name shows the existing attributes by class.
        self.assertIn("point: aim", messages["unknown"])
        self.assertIn("prim: facing", messages["unknown"])
        # Only none fits a string (VEX applies it silently, so it is blocked here).
        self.assertIn("Values that fit it: none.", messages["string"])

    def test_set_attrib_typeinfo_fails_atomically(self) -> None:
        """If it fails after creating the node, delete the node and restore the connections of the nodes below."""
        self.assertIn("did not take", self.result["typeinfo_atomic_message"])
        self.assertIn("were removed", self.result["typeinfo_atomic_message"])
        faced = self.result["faced_path"]
        self.assertEqual(self.result["typeinfo_atomic"],
                         {"node_gone": True, "spin_input": faced, "dot_input": faced})


if __name__ == "__main__":
    unittest.main()
