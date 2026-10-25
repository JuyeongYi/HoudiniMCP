"""houdini_mcp_hda regression test.

Launches hython as a subprocess to run scenario.py and checks that the results are the
expected values. Same approach as tests/sop - it also runs under the system python.

The hda pack does not import base (pack independence, `_common.md` decision 1). Not putting
`houdini_mcp_base` in PACKAGES itself catches that regression - if code that references base
remains, the scenario fails with `errors` by trying to import a module that is not on PYTHONPATH.

What is pinned down here:

  - The pack works as a whole without importing base (pack independence)
  - The edit loop (collapse_to_subnet -> create_hda -> set_hda_editable ->
    save_hda_contents) round-trips
  - edit_hda_parm fixes the label/default without breaking the expression promote_parm set
  - validate_hda's inputs/test_input wiring (including the object_merge path)
  - set_hda_section attaches a warning to an unknown event section name
  - set_hda_options changes the min/max input count even after baking
  - failure messages say what to do next

Run:
    python -m pytest tests/hda -q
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

    Each pack has its own tests/<pack>/scenario.py, so if it were loaded with `from scenario import ...`,
    whichever was loaded first would take over sys.modules["scenario"] (see the comment in the sop test).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_hda_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_hda")
"""Packages to put on PYTHONPATH. base is not put on - pack independence is pinned down by this list itself."""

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
        # The scenario prints error messages. Reading them with the locale default codec (cp949 on a
        # Korean Windows environment) breaks decoding.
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


class HdaToolsTest(unittest.TestCase):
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
        for expected in (
            "create_hda",           # create
            "add_hda_parm",         # interface
            "collapse_to_subnet",   # edit_loop
            "hda_sections",         # sections
            "install_hda",          # manage
            "expand_hda",           # vcs
            "validate_hda",         # check
        ):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "There are tools the scenario never called. "
            "Add a call to tests/hda/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_collapse_to_subnet_groups_both_nodes(self) -> None:
        children = self.result["collapsed_children"]
        self.assertIn("wall_box", children)
        self.assertIn("spare_sphere", children)

    def test_create_hda_bakes_with_requested_metadata(self) -> None:
        self.assertEqual(self.result["baked_type"], "hdatest::wall_builder::1.0")
        self.assertEqual(self.result["baked_inputs"], {"min": 0, "max": 0})

    def test_add_hda_parm_reports_component_names(self) -> None:
        self.assertEqual(self.result["added_component_names"], ["wall_height"])

    def test_edit_hda_parm_changes_label_in_place(self) -> None:
        self.assertEqual(self.result["edited_label"], "Wall Height (m)")

    def test_promote_parm_links_all_vector_components(self) -> None:
        self.assertEqual(
            sorted(self.result["promoted_component_names"]),
            ["box_sizex", "box_sizey", "box_sizez"],
        )
        self.assertEqual(self.result["promoted_links"], 3)

    def test_reorder_hda_parms_matches_requested_order(self) -> None:
        self.assertEqual(self.result["reorder_now"], ["box_size", "wall_height"])

    def test_remove_hda_parm_removes_requested_name(self) -> None:
        self.assertEqual(self.result["removed_parm"], "wall_height")
        self.assertNotIn("wall_height", self.result["top_level_after_edits"])
        self.assertIn("box_size", self.result["top_level_after_edits"])

    def test_edit_loop_saves_contents_from_unlocked_instance(self) -> None:
        self.assertTrue(self.result["editable"])
        self.assertTrue(self.result["contents_saved_to"])
        self.assertEqual(
            self.result["contents_save_note"], "Add extra detail sphere for variation"
        )

    def test_save_hda_contents_does_not_overwrite_definition_comment(self) -> None:
        # save_hda_contents must put only note in the result, not the definition comment (the asset description)
        # - this catches the regression where note overwrote the definition comment.
        self.assertEqual(
            self.result["comment_before_save"], self.result["comment_after_save"]
        )
        self.assertNotEqual(
            self.result["comment_after_save"], "Add extra detail sphere for variation"
        )

    def test_save_hda_contents_bakes_inner_node_into_definition(self) -> None:
        # Whether it was actually baked into the definition is confirmed by whether extra_detail also
        # appears in another instance of that definition.
        self.assertIn("extra_detail", self.result["new_instance_children"])

    def test_set_hda_options_changes_are_reported(self) -> None:
        self.assertEqual(
            self.result["options_hidden_changed"],
            {
                "preferred": True,
                "hidden": True,
                "tab_submenu": ["Krafton", "Regression"],
            },
        )
        # hidden=True must also apply hou.NodeType.setHidden(True) to the session so it takes
        # effect right away (separate from saving the definition's Tools.shelf).
        self.assertTrue(self.result["options_hidden_session_hidden"])
        self.assertEqual(
            self.result["options_inputs_changed"],
            {
                "hidden": False,
                "tab_submenu": ["Krafton", "Regression"],
                "min_inputs": 1,
                "max_inputs": 1,
                "label": "Wall Builder (Regression)",
                "icon": "SOP_subnet",
            },
        )

    def test_validate_hda_notes_missing_required_input(self) -> None:
        self.assertIn("input", self.result["validate_no_input_note"])

    def test_validate_hda_wires_test_input_directly(self) -> None:
        wired = self.result["validate_test_input_wired"]
        self.assertEqual(len(wired), 1)
        self.assertEqual(wired[0]["kind"], "test_input")
        self.assertTrue(self.result["validate_test_input_cooked"])

    def test_validate_hda_wires_cross_network_input_via_object_merge(self) -> None:
        wired = self.result["validate_cross_input_wired"]
        self.assertEqual(len(wired), 1)
        self.assertEqual(wired[0]["kind"], "object_merge")

    def test_hda_info_reflects_set_hda_options(self) -> None:
        self.assertEqual(self.result["hda_info_inputs"], {"min": 1, "max": 1})
        self.assertTrue(self.result["hda_info_preferred"])
        self.assertEqual(self.result["hda_info_icon"], "SOP_subnet")

    def test_set_hda_section_writes_and_reads_back(self) -> None:
        self.assertIn("greet", self.result["python_module_contents"])

    def test_set_hda_section_warns_on_unknown_event_name(self) -> None:
        self.assertIn("OnCreated", self.result["typo_section_warning"])

    def test_save_as_hda_bumps_version_in_type_name(self) -> None:
        self.assertEqual(self.result["copied_new_type"], "hdatest::wall_builder::2.0")

    def test_install_uninstall_reload_round_trip(self) -> None:
        self.assertIn("hdatest::wall_builder::2.0", self.result["uninstalled_types"])
        self.assertGreaterEqual(self.result["installed_count"], 1)
        self.assertGreaterEqual(self.result["reloaded_count"], 1)
        self.assertGreaterEqual(self.result["listed_matched_files"], 1)

    def test_expand_and_collapse_hda_round_trip(self) -> None:
        self.assertEqual(self.result["expanded_opaque"], [])
        self.assertIn(
            "hdatest::wall_builder::1.0", self.result["roundtrip_type_names"]
        )

    def test_collapse_to_subnet_rejects_taken_name(self) -> None:
        message = self.result["collapse_clash_message"]
        self.assertIn("wall_builder", message)
        self.assertIn("already", message)

    def test_promote_parm_relocks_instance(self) -> None:
        self.assertTrue(self.result["promote_relocked"])
        self.assertFalse(self.result["promote_instance_editable"])
        self.assertTrue(self.result["promote_instance_matches"])

    def test_edit_hda_parm_casts_int_range(self) -> None:
        self.assertEqual(self.result["int_range_after_edit"], [1, 20])

    def test_menu_default_accepts_token_and_index(self) -> None:
        self.assertEqual(self.result["menu_default_after_add"], 1)
        self.assertEqual(self.result["menu_default_after_edit"], 2)
        self.assertEqual(self.result["menu_default_after_index_edit"], 0)
        message = self.result["menu_bad_token_message"]
        self.assertIn("marble", message)
        self.assertIn("stone", message)

    def test_ramp_is_a_leaf_not_a_folder(self) -> None:
        self.assertEqual(self.result["ramp_kind"], "ramp")
        self.assertEqual(self.result["ramp_label"], "Wall Profile")
        self.assertIn("profile", self.result["validate_expected_parms"])
        self.assertFalse(
            [n for n in self.result["validate_expected_parms"] if "#" in n]
        )

    def test_validate_hda_ok_with_ramp_and_menu(self) -> None:
        self.assertEqual(self.result["validate_test_input_missing"], [])
        self.assertTrue(self.result["validate_test_input_ok"])

    def test_help_section_defaults_to_text(self) -> None:
        self.assertEqual(self.result["help_language"], "text")
        self.assertIsNone(self.result["help_is_python_flag"])

    def test_edit_hda_parm_failure_says_what_to_do(self) -> None:
        message = self.result["edit_missing_message"]
        self.assertIn("no_such_parm", message)
        self.assertIn("box_size", message)


if __name__ == "__main__":
    unittest.main()
