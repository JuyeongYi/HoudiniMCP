"""houdini_mcp_hda regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this
file as a hython subprocess and reads and checks the one JSON line printed at the end.
Same approach as tests/sop and tests/package_order.

The hda pack does not import base (pack independence). Only houdini_mcp and
houdini_mcp_hda are put on PYTHONPATH too - the fact that base is no longer referenced is itself a regression
check (if it were imported, it would show up right here as an ImportError).

**Every registered tool is called, none left out.** Tools not called are reported as `uncalled`
and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "HDATEST_JSON:"
"""Only the one line with this prefix is read by the test. Because it is mixed with the output of Houdini itself."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_hda", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """Call one tool and record that it was called."""
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # The test must know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp())

    # --- preparation before baking: two SOPs to wrap into a subnet --------
    geo = hou.node("/obj").createNode("geo", node_name="hda_regression")
    box = geo.createNode("box", node_name="wall_box")
    box.setDisplayFlag(True)
    box.setRenderFlag(True)
    sphere = geo.createNode("sphere", node_name="spare_sphere")

    collapsed = run(
        "collapse_to_subnet",
        paths=[box.path(), sphere.path()],
        name="wall_builder",
        comment="Builds a wall box with a spare sphere alongside",
    )
    out["collapsed_children"] = collapsed["children"]

    # Wrapping under a name that already exists must be rejected, not quietly changed to wall_builder1.
    stray = geo.createNode("null", node_name="stray_null")
    try:
        call["collapse_to_subnet"](
            paths=[stray.path()], name="wall_builder", comment="Name clash probe"
        )
        out["collapse_clash_message"] = ""
    except Exception as exc:
        out["collapse_clash_message"] = str(exc)

    # --- baking -----------------------------------------------------------
    baked = run(
        "create_hda",
        path=collapsed["path"],
        name="wall_builder",
        hda_file=str(tmp / "wall_builder.hda"),
        comment="Regression test asset: emits a wall box",
        namespace="hdatest",
        version="1.0",
        label="Wall Builder",
        icon="SOP_box",
        min_inputs=0,
        max_inputs=0,
    )
    asset_path = baked["path"]
    out["baked_type"] = baked["definition"]["type_name"]
    out["baked_inputs"] = baked["inputs"]

    # --- interface: add -> modify -> promote -> reorder -> delete ----------
    added = run(
        "add_hda_parm",
        target=asset_path,
        kind="float",
        name="wall_height",
        label="Wall Height",
        default=2.0,
        min_value=0.1,
        max_value=10.0,
        disable_when="{ locked == 1 }",
        hide_when="{ mode != 0 }",
        help_text="Height of the wall in meters",
    )
    out["added_component_names"] = added["component_names"]

    edited = run(
        "edit_hda_parm",
        target=asset_path,
        name="wall_height",
        label="Wall Height (m)",
        default=3.0,
        min_value=0.0,
        max_value=20.0,
        help_text="Height of the wall, meters",
        script_callback=None,
    )
    out["edited_label"] = edited["edited"]["label"]

    promoted = run(
        "promote_parm",
        path=asset_path,
        inner="wall_box",
        parm="size",
        name="box_size",
        label="Box Size",
    )
    out["promoted_component_names"] = promoted["component_names"]
    out["promoted_links"] = len(promoted["links"])
    # An instance that was locked must be locked again after promotion so it keeps following definition updates.
    out["promote_relocked"] = promoted["relocked"]
    out["promote_instance_editable"] = hou.node(asset_path).isEditable()
    out["promote_instance_matches"] = hou.node(asset_path).matchesCurrentDefinition()

    reordered = run(
        "reorder_hda_parms", target=asset_path, order=["box_size", "wall_height"]
    )
    out["reorder_now"] = reordered["now"]

    removed_parm = run("remove_hda_parm", target=asset_path, name="wall_height")
    out["removed_parm"] = removed_parm["removed"]["name"]

    # Even if a float is given for an int range, it does not die with a SWIG TypeError and is fitted to an integer.
    run("add_hda_parm", target=asset_path, kind="int", name="brick_count",
        label="Brick Count", default=4, min_value=0, max_value=10)
    int_edit = run("edit_hda_parm", target=asset_path, name="brick_count",
                   min_value=1.5, max_value=20.5)
    out["int_range_after_edit"] = [int_edit["edited"]["min"], int_edit["edited"]["max"]]

    # A menu default accepts both a token string and an index.
    menu_added = run("add_hda_parm", target=asset_path, kind="menu", name="wall_style",
                     label="Wall Style", menu_items=["plain", "brick", "stone"],
                     default="brick")
    out["menu_default_after_add"] = menu_added["added"]["default"]
    menu_edit = run("edit_hda_parm", target=asset_path, name="wall_style", default="stone")
    out["menu_default_after_edit"] = menu_edit["edited"]["default"]
    menu_edit_index = run("edit_hda_parm", target=asset_path, name="wall_style", default=0)
    out["menu_default_after_index_edit"] = menu_edit_index["edited"]["default"]
    try:
        call["edit_hda_parm"](target=asset_path, name="wall_style", default="marble")
        out["menu_bad_token_message"] = ""
    except Exception as exc:
        out["menu_bad_token_message"] = str(exc)

    # A ramp is a single leaf, not a folder (H22 RampParmTemplate has parmTemplates).
    run("add_hda_parm", target=asset_path, kind="ramp_float", name="profile",
        label="Profile")
    ramp_edit = run("edit_hda_parm", target=asset_path, name="profile",
                    label="Wall Profile")
    out["ramp_kind"] = ramp_edit["edited"]["kind"]
    out["ramp_label"] = ramp_edit["edited"]["label"]

    interface = run("hda_interface", target=asset_path)
    out["top_level_after_edits"] = interface["top_level"]

    # --- edit loop: unlock -> fix inside -> bake into the definition -------
    editable = run("set_hda_editable", path=asset_path, editable=True)
    out["editable"] = editable["editable"]

    instance_node = hou.node(asset_path)
    instance_node.createNode("sphere", node_name="extra_detail")

    comment_before_save = run("hda_info", target=asset_path)["definition"]["comment"]

    saved_contents = run(
        "save_hda_contents",
        path=asset_path,
        note="Add extra detail sphere for variation",
        relock=True,
    )
    out["contents_children_after_save"] = saved_contents["interface_parm_count"]
    out["contents_saved_to"] = bool(saved_contents["saved_to"])
    out["contents_save_note"] = saved_contents["note"]

    # Check that save_hda_contents does not touch the definition comment (the asset description) - this catches
    # the regression where note was overwritten into the definition comment slot.
    comment_after_save = run("hda_info", target=asset_path)["definition"]["comment"]
    out["comment_before_save"] = comment_before_save
    out["comment_after_save"] = comment_after_save

    # Check that save_hda_contents actually bakes the internal nodes into the definition - place one more
    # new instance and confirm by whether extra_detail is inside it (to see that updateFromNode
    # changed the definition itself and not only that instance).
    other_instance = geo.createNode(instance_node.type().name(), node_name="wall_builder_check")
    # A freshly made locked instance looks empty in its contents until matchCurrentDefinition is called
    # (measured) - that is only a circumstance of the verification tool; what save_hda_contents
    # bakes is the definition, not this instance, so it does not matter.
    other_instance.matchCurrentDefinition()
    out["new_instance_children"] = sorted(child.name() for child in other_instance.children())

    # --- Tab menu / input count options -------------------------------------
    options_hidden = run(
        "set_hda_options",
        target=asset_path,
        preferred=True,
        hidden=True,
        tab_submenu=["Krafton", "Regression"],
    )
    out["options_hidden_changed"] = options_hidden["changed"]
    out["options_hidden_session_hidden"] = options_hidden["session_hidden"]

    options_inputs = run(
        "set_hda_options",
        target=asset_path,
        hidden=False,
        min_inputs=1,
        max_inputs=1,
        label="Wall Builder (Regression)",
        icon="SOP_subnet",
    )
    out["options_inputs_changed"] = options_inputs["changed"]

    # --- validation: no input (note) / test_input / inputs (object_merge) --
    validate_no_input = run("validate_hda", target=asset_path)
    out["validate_no_input_note"] = validate_no_input.get("input_note", "")

    validate_test_input = run(
        "validate_hda", target=asset_path, test_input="box", parms={"box_size": [1, 2, 3]}
    )
    out["validate_test_input_wired"] = validate_test_input["wired_inputs"]
    out["validate_test_input_cooked"] = validate_test_input["cooked"]
    out["validate_test_input_ok"] = validate_test_input["ok"]
    out["validate_test_input_missing"] = validate_test_input["missing_parms"]
    out["validate_expected_parms"] = validate_test_input["expected_parms"]

    other_geo = hou.node("/obj").createNode("geo", node_name="other_source")
    other_box = other_geo.createNode("box", node_name="external_box")
    validate_cross_input = run(
        "validate_hda", target=asset_path, inputs=[other_box.path()]
    )
    out["validate_cross_input_wired"] = validate_cross_input["wired_inputs"]

    info = run("hda_info", target=asset_path)
    out["hda_info_inputs"] = info["inputs"]
    out["hda_info_preferred"] = info["preferred"]
    out["hda_info_icon"] = info["icon"]

    # --- sections -----------------------------------------------------------
    run(
        "set_hda_section",
        target=asset_path,
        name="PythonModule",
        contents="def greet():\n    return 'hi from wall_builder'\n",
        language="python",
    )
    got_section = run("get_hda_section", target=asset_path, name="PythonModule")
    out["python_module_contents"] = got_section["contents"]

    typo_section = run(
        "set_hda_section",
        target=asset_path,
        name="OnCreate",
        contents="# typo for OnCreated\n",
        language="python",
    )
    out["typo_section_warning"] = typo_section.get("warning", "")

    # A Help with language omitted is text - the IsPython flag is not written.
    help_section = run("set_hda_section", target=asset_path, name="Help",
                       contents="= Wall Builder =" + chr(10) + "Builds a wall." + chr(10))
    out["help_language"] = help_section["language"]
    out["help_is_python_flag"] = run(
        "get_hda_section", target=asset_path, name="Help"
    )["language"]

    removed_section = run("remove_hda_section", target=asset_path, name="OnCreate")
    out["removed_section"] = removed_section["removed"]

    listed_sections = run("hda_sections", target=asset_path)
    out["known_event_sections"] = sorted(listed_sections["known_event_sections"])

    # --- management: copy version -> uninstall -> reinstall -> reload -> list -
    copied = run(
        "save_as_hda",
        target=asset_path,
        hda_file=str(tmp / "wall_builder_v2.hda"),
        version="2.0",
        install=True,
    )
    out["copied_new_type"] = copied["new_type_name"]

    uninstalled = run(
        "uninstall_hda", file_path=str(tmp / "wall_builder_v2.hda"), force=False
    )
    out["uninstalled_types"] = uninstalled["uninstalled"]

    installed = run("install_hda", file_path=str(tmp / "wall_builder_v2.hda"))
    out["installed_count"] = installed["count"]

    reloaded = run("reload_hda", file_path=str(tmp / "wall_builder.hda"))
    out["reloaded_count"] = reloaded["count"]

    listed = run("list_installed_hdas", pattern="*wall_builder*")
    out["listed_matched_files"] = listed["matched_files"]

    # --- round trip through a Git-friendly directory -----------------------
    expanded = run(
        "expand_hda",
        file_path=str(tmp / "wall_builder.hda"),
        directory=str(tmp / "wall_builder_expanded"),
        uncompress_contents=True,
    )
    out["expanded_opaque"] = expanded["opaque"]

    collapsed_back = run(
        "collapse_hda",
        directory=str(tmp / "wall_builder_expanded"),
        file_path=str(tmp / "wall_builder_roundtrip.hda"),
        install=True,
    )
    out["roundtrip_type_names"] = [
        d["type_name"] for d in collapsed_back["definitions"]
    ]

    # --- whether failure messages say what to do next ----------------------
    try:
        call["edit_hda_parm"](target=asset_path, name="no_such_parm")
        out["edit_missing_message"] = ""
    except Exception as exc:
        out["edit_missing_message"] = str(exc)

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
