"""houdini_mcp_sop regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this file as
a hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/package_order.

What is checked here is not "a node was created" but **whether the cooked result is the expected value**.
If a node type or parameter name changes as the Houdini version goes up, it breaks here.

**Every registered tool is called, without exception.** Tools that were not called are reported as
`uncalled` and the test fails. If you add a tool and forget to put it in the scenario, that tool
would be shipped silently unverified - this is meant to prevent that.

The base geometry (box, sphere, line) is created directly with hou. The wrapper tools that place a single node were
removed from this pack - the user does the same job with base's create_node + set_parms.

Pack independence (not importing base) is checked by test_sop_tools.py by reading the source.
A Houdini package in the user's environment may already have loaded base, so it cannot
be judged by whether the import works here.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "SOPTEST_JSON:"
"""Only the one line with this prefix is read by the test. Because it is mixed with Houdini's own output."""


def _message(fn, **kwargs) -> str:
    """Error message of a call that must fail. Empty string if it does not fail."""
    try:
        fn(**kwargs)
    except Exception as exc:  # we want to inspect the message content.
        return str(exc)
    return ""


def _sop(network, node_type: str, name: str, source=None, **parms):
    """Create a SOP, wire it and set parameters. Tuple values are set with parmTuple.

    For menu parameters, the token is given first, and for a menu that accepts only numbers it is retried with the index.
    """
    node = network.createNode(node_type, node_name=name)
    if source is not None:
        node.setFirstInput(source)
    for key, value in parms.items():
        if isinstance(value, tuple):
            node.parmTuple(key).set(value)
            continue
        parm = node.parm(key)
        try:
            parm.set(value)
        except TypeError:
            parm.set(parm.parmTemplate().menuItems().index(value))
    return node


def _typeinfo(attrib) -> str:
    """Type info as read by HOM (none if empty). Looked at directly without going through the tool."""
    return attrib.options().get("type") or "none"


def _rounded(values) -> list[float]:
    return [round(float(v), 4) for v in values]


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack
    from houdini_mcp.registry import tool_schema

    registered = set(register_pack("houdini_mcp_sop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """Call one tool and record that it was called.

        The tools use `name` as an argument themselves, so the parameter here must be tool_name.
        """
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # the test must know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    parent = hou.node("/obj").createNode("geo", node_name="regression").path()
    network = hou.node(parent)
    tmp = Path(tempfile.mkdtemp())

    # --- base geometry ----------------------------------------------------
    box = _sop(network, "box", "wall_body", size=(2.0, 2.0, 2.0), t=(0.0, 1.0, 0.0))
    sphere = _sop(network, "sphere", "window_cutter", type="poly",
                  rad=(0.3, 0.3, 0.3), t=(0.0, 1.0, 0.0))
    curve = _sop(network, "line", "tower_profile", points=3)

    # --- schema: class and type required per element, typeinfo optional ----------------------
    create_schema = tool_schema("create_attributes")["input_schema"]
    typeinfo_schema = tool_schema("set_attrib_typeinfo")["input_schema"]
    spec_schema = create_schema.get("$defs", {}).get("AttributeSpec", {})
    out["schema"] = {
        "create_required": sorted(create_schema.get("required", [])),
        "spec_required": sorted(spec_schema.get("required", [])),
        "spec_typeinfo_enum": spec_schema.get("properties", {}).get("typeinfo", {}).get("enum"),
        "spec_type_enum": spec_schema.get("properties", {}).get("type", {}).get("enum"),
        "typeinfo_required": typeinfo_schema.get("required", []),
        "typeinfo_values": typeinfo_schema["properties"]["typeinfo"]
        .get("additionalProperties", {}).get("enum"),
    }

    # --- creating attributes: one detail wrangle, a {} block per attribute -------------
    tricky = 'brick "A" $HIP `echo x` C:\\tex'
    made = run("create_attributes", path=box.path(), comment="Copy and lookdev attributes",
               name="set_attribs", attributes=[
                   {"name": "pscale", "class": "point", "type": "float", "value": 0.25},
                   {"name": "orient", "class": "point", "type": "vector4", "typeinfo": "quaternion"},
                   {"name": "up", "class": "point", "type": "vector", "typeinfo": "vector", "value": [0, 1, 0]},
                   {"name": "N", "class": "point", "type": "vector", "value": [0, 1, 0]},
                   {"name": "anchor", "class": "point", "type": "vector", "typeinfo": "point", "value": 0},
                   {"name": "wind", "class": "point", "type": "vector", "value": [1, 0, 0]},
                   {"name": "Cd", "class": "prim", "type": "vector4", "typeinfo": "color", "value": [1, 0, 0, 1]},
                   {"name": "homogeneous", "class": "point", "type": "vector4", "typeinfo": "hpoint"},
                   {"name": "uv", "class": "vertex", "type": "vector2", "typeinfo": "texturecoord",
                    "value": [0.5, 0.5]},
                   {"name": "xform", "class": "prim", "type": "matrix", "typeinfo": "matrix"},
                   {"name": "rot", "class": "point", "type": "matrix3", "typeinfo": "matrix",
                    "value": [[1, 0, 0], [0, 2, 0], [0, 0, 3]]},
                   {"name": "piece", "class": "point", "type": "int", "typeinfo": "integer-blend", "value": 3},
                   {"name": "variant", "class": "prim", "type": "string", "value": tricky},
                   {"name": "ids", "class": "point", "type": "int[]", "value": [1, 2, 3]},
                   {"name": "tags", "class": "prim", "type": "string[]", "value": ["a", "b"]},
                   {"name": "label", "class": "detail", "type": "string", "value": "castle"},
               ])
    chain = made["path"]
    out["created"] = {a["name"]: {"type": a["type"], "size": a["size"], "typeinfo": a["typeinfo"]}
                      for a in made["attributes"]}
    out["create_notes"] = made.get("notes", [])
    out["create_blocks"] = hou.node(chain).parm("snippet").unexpandedString().count("\n{")
    out["create_class"] = hou.node(chain).parm("class").evalAsString()
    last = hou.node(chain).geometry()
    # Read directly from the geometry, not from the result, to check that the tool's report is true.
    out["created_on_geometry"] = {
        "up": _typeinfo(last.findPointAttrib("up")),
        "N": _typeinfo(last.findPointAttrib("N")),
        "wind": _typeinfo(last.findPointAttrib("wind")),
        "Cd": _typeinfo(last.findPrimAttrib("Cd")),
        "uv": _typeinfo(last.findVertexAttrib("uv")),
        "xform": _typeinfo(last.findPrimAttrib("xform")),
        "rot": _typeinfo(last.findPointAttrib("rot")),
        "piece": _typeinfo(last.findPointAttrib("piece")),
    }
    out["created_values"] = {
        "pscale": last.point(7).attribValue("pscale"),
        "homogeneous": list(last.point(0).attribValue("homogeneous")),
        "xform": list(last.prim(0).attribValue("xform")),
        "rot": list(last.point(0).attribValue("rot")),
        "variant_ok": last.prim(0).attribValue("variant") == tricky,
        "ids": list(last.point(5).attribValue("ids")),
        "tags": list(last.prim(1).attribValue("tags")),
        "label": last.attribValue("label"),
    }
    again = run("create_attributes", path=chain, comment="Bigger copies", name="bigger_copies",
                attributes=[{"name": "pscale", "class": "point", "type": "float", "value": 1.0}])
    overwritten = hou.node(again["path"]).geometry()
    out["overwrite"] = {
        "first": overwritten.point(0).attribValue("pscale"),
        "last": overwritten.point(7).attribValue("pscale"),
        "existed": again["attributes"][0]["existed"],
    }

    def bad_create(label, attributes):
        return _message(call["create_attributes"], path=box.path(), comment=f"bad {label}",
                        name=f"bad_{label}", attributes=attributes)

    out["create_bad_messages"] = {
        "quaternion_on_vector": bad_create("aim", [
            {"name": "aim", "class": "point", "type": "vector", "typeinfo": "quaternion"}]),
        "normal_on_int": bad_create("piece", [
            {"name": "piece", "class": "point", "type": "int", "typeinfo": "normal"}]),
        "existing_type": bad_create("p4", [{"name": "P", "class": "point", "type": "vector4"}]),
        "bad_name": bad_create("name", [{"name": "my attr", "class": "point", "type": "float"}]),
        "duplicate": bad_create("dup", [
            {"name": "a", "class": "point", "type": "float"}, {"name": "a", "class": "point", "type": "float"}]),
        "matrix_size": bad_create("m3", [
            {"name": "m", "class": "point", "type": "matrix3", "value": [1, 2, 3]}]),
        "group_key": bad_create("group", [
            {"name": "lift", "class": "point", "type": "float", "value": 2.0, "group": "0-3"}]),
    }

    exported = run("export_attribute", path=box.path(), name="P", file_path=str(tmp / "P"))
    out["export_attribute"] = {"shape": exported["shape"], "dtype": exported["dtype"]}

    # --- copy -------------------------------------------------------------
    display_before_copy = network.displayNode().path()
    copied = run("copy_to_points", source=sphere.path(), target=made["path"],
                 comment="Scatter cutters on wall points", name="copy_cutters")
    out["copy_to_points"] = {"inputs": copied["inputs"], "after": copied["after"]}
    # The default (display=False) leaves the node the user was looking at alone.
    out["display_kept_by_default"] = network.displayNode().path() == display_before_copy

    # --- merge -------------------------------------------------------------
    colored = network.createNode("color", "cd_only_on_sphere")
    colored.setFirstInput(sphere)
    merged = run("merge_sops", inputs=[colored.path(), box.path()],
                 comment="Merge sphere and box", name="merge_parts", display=True)
    out["merge"] = {
        "inputs": [i["path"] for i in merged["inputs"]],
        "points": merged["after"]["points"],
        "sum_points": merged["before"]["points"],
        "mismatch": [(m["class"], m["name"], m["missing_in"]) for m in merged["attribute_mismatch"]],
        "is_display": hou.node(merged["path"]).isDisplayFlagSet(),
    }
    out["merge_cross_network_message"] = _message(
        call["merge_sops"], inputs=[box.path(), "/obj"], comment="bad merge",
    )

    # --- UV ---------------------------------------------------------------
    # UVUnwrap is a box projection, so each face of the box becomes an island.
    unwrapped = _sop(network, "uvunwrap", "uv_box", source=box)
    uv = run("uv_report", path=unwrapped.path())
    out["uv"] = {"owner": uv["owner"], "islands": uv["islands"], "count": uv["count"]}
    out["uv_missing_message"] = _message(call["uv_report"], path=box.path())

    # --- loop blocks ----------------------------------------------------------
    pieces = run("create_loop_block", path=box.path(), comment="Per face loop",
                 kind="pieces", name="face_loop", display=True)
    pieces_end_is_display = hou.node(pieces["loop"]["end"]).isDisplayFlagSet()
    feedback = run("create_loop_block", path=box.path(), comment="Repeat three times",
                   kind="feedback", iterations=3, name="grow_loop")
    count = run("create_loop_block", path=box.path(), comment="Four copies",
                kind="count", iterations=4, name="copies_loop")
    out["loops"] = {
        "pieces": {"prims": pieces["after"]["prims"],
                   "iterations": pieces["loop"]["iterations"],
                   "piece": pieces["loop"]["piece"],
                   "end_is_display": pieces_end_is_display},
        "feedback": {"prims": feedback["after"]["prims"],
                     "iterations": feedback["loop"]["iterations"]},
        "count": {"prims": count["after"]["prims"],
                  "iterations": count["loop"]["iterations"]},
    }
    out["loop_bad_attrib"] = _message(
        call["create_loop_block"], path=box.path(), comment="bad attrib", kind="pieces",
        piece_attrib="no_such_attrib", name="bad_loop",
    )

    # --- inspection -------------------------------------------------------------
    closed = run("mesh_report", path=box.path())
    dropped = _sop(network, "blast", "drop_bottom", source=box, group="0", grouptype="prims")
    opened = run("mesh_report", path=dropped.path())
    inside_out = network.createNode("reverse", node_name="inside_out_wall")
    inside_out.setFirstInput(box)
    inverted = run("mesh_report", path=inside_out.path())
    # Flipping just one face makes its four edges run in the same direction as the neighbor.
    one_face = network.createNode("reverse", node_name="one_face_flipped")
    one_face.setFirstInput(box)
    one_face.parm("group").set("0")
    flipped = run("mesh_report", path=one_face.path())
    doubled = network.createNode("merge", node_name="doubled_wall")
    doubled.setInput(0, box)
    doubled.setInput(1, box)
    duplicated = run("mesh_report", path=doubled.path())
    curve_report = run("mesh_report", path=curve.path())
    out["mesh"] = {
        "closed": {key: closed[key] for key in (
            "clean", "closed", "open_edges", "inverted", "inconsistent_winding_edges",
            "non_manifold_edges", "degenerate_prims", "duplicate_points")},
        "opened": {"open_edges": opened["open_edges"]["count"], "clean": opened["clean"],
                   "samples": opened["open_edges"]["samples"]},
        "inverted": {"inverted": inverted["inverted"],
                     "signed_volume": inverted["signed_volume"]},
        "flipped": flipped["inconsistent_winding_edges"],
        "duplicated": duplicated["duplicate_points"],
        "curve": {"skipped": curve_report["skipped_prims"],
                  "open_edges": curve_report["open_edges"]["count"]},
        "notes": opened.get("notes", []),
    }

    # A node made by a person (or by base create_node) also gets before/after via sop_report.
    manual = network.createNode("attribcreate::2.0", node_name="manual_mass")
    manual.setFirstInput(box)
    manual.parm("name1").set("mass")
    report = run("sop_report", path=manual.path())
    out["sop_report"] = {"delta": report["delta"], "changes": report["changes"],
                         "compare_to": report["compare_to"], "cook_ok": report["cook_ok"]}
    standalone = run("sop_report", path=box.path())
    out["sop_report_generator"] = standalone["before"]
    # Giving a prim number range to an edge bevel makes the cook fail.
    broken = network.createNode("polybevel", node_name="broken_bevel")
    broken.setFirstInput(box)
    broken.parm("grouptype").set("edges")
    broken.parm("group").set("0-11")
    broken_report = call["sop_report"](path=broken.path())
    out["sop_report_broken"] = {"cook_ok": broken_report["cook_ok"],
                                "has_notes": bool(broken_report.get("notes"))}

    # --- queries -------------------------------------------------------------
    nearest = run("nearest_point", path=box.path(), position=[0, 3, 0], count=3)
    out["nearest"] = {"found": nearest["found"],
                      "first_distance": nearest["points"][0]["distance"]}
    run("nearest_prim", path=box.path(), position=[0, 3, 0])
    run("ray_intersect", path=box.path(), origin=[0, 10, 0], direction=[0, -1, 0])

    vdb = network.createNode("vdbfrompolygons", node_name="sphere_vdb")
    vdb.setFirstInput(sphere)
    volume = run("volume_info", path=vdb.path())
    out["volume"] = {"count": volume["count"],
                     "is_sdf": volume["volumes"][0]["is_sdf"]}
    out["volume_range_message"] = _message(call["volume_info"], path=vdb.path(),
                                           prim_number=99)
    out["volume_missing_message"] = _message(call["volume_info"], path=box.path())

    # --- setting type info -------------------------------------------------------
    # Attributes made by VEX: rest / aim have no type info and int is integer (measured).
    # facing exists on both point and prim, so it must be picked with "class:name".
    vex_made = _sop(network, "attribwrangle", "vex_made_attribs", source=box,
                    snippet="v@rest = @P; v@aim = {1, 0, 0}; i@piece = @ptnum % 2; "
                            "v@facing = {0, 1, 0};")
    faced = _sop(network, "attribwrangle", "prim_facing", source=vex_made,
                 snippet="v@facing = {0, 0, 1};", **{"class": "primitive"})
    spin = _sop(network, "xform", "spin_and_shift", source=faced, ry=90.0, tx=10.0)
    dot = network.createNetworkDot()
    dot.setInput(faced, 0)
    after_dot = network.createNode("null", node_name="after_dot")
    after_dot.setInput(0, dot, 0)

    vex_geo = faced.geometry()
    out["vex_made_typeinfo"] = {
        name: _typeinfo(vex_geo.findPointAttrib(name)) for name in ("rest", "aim", "piece")
    }
    spun = spin.geometry().point(0)
    out["transform_before_typeinfo"] = {
        "P": _rounded(spun.attribValue("P")),
        "rest": _rounded(spun.attribValue("rest")),
        "aim": _rounded(spun.attribValue("aim")),
    }

    labels_before = hou.undos.undoLabels()
    typed = run("set_attrib_typeinfo", path=faced.path(),
                typeinfo={"aim": "vector", "rest": "point", "piece": "integer-blend",
                          "prim:facing": "normal"},
                comment="Mark VEX-made attributes so Transform treats them right")
    labels_after = hou.undos.undoLabels()
    typed_node = hou.node(typed["path"])
    spin.cook(force=True)
    spun = spin.geometry().point(0)
    out["set_typeinfo"] = {
        "path": typed["path"],
        "attributes": {f"{a['class']}:{a['name']}": [a["before"], a["after"]]
                       for a in typed["attributes"]},
        "rewired": sorted((r["path"], r["input"]) for r in typed["rewired"]),
        "spin_input": spin.inputs()[0].path(),
        "dot_input": dot.inputItem().path(),
        "after_dot_input": after_dot.inputs()[0].path(),
        "class": typed_node.parm("class").evalAsString(),
        "snippet": typed_node.parm("snippet").eval(),
        "comment": typed_node.comment(),
        "is_display": typed_node.isDisplayFlagSet(),
        "delta": typed["delta"],
    }
    out["transform_after_typeinfo"] = {
        "P": _rounded(spun.attribValue("P")),
        "rest": _rounded(spun.attribValue("rest")),
        "aim": _rounded(spun.attribValue("aim")),
    }
    out["set_typeinfo_undo"] = {
        "top": labels_after[0] if labels_after else None,
        "one_step": tuple(labels_after[1:2]) == tuple(labels_before[:1]),
    }
    hou.undos.performUndo()
    out["set_typeinfo_undone"] = {
        "node_gone": hou.node(typed["path"]) is None,
        "spin_input": spin.inputs()[0].path(),
        "dot_input": dot.inputItem().path(),
    }

    # --- failure messages and rollback ---------------------------------------------
    display_before = network.displayNode().path()
    children_before = sorted(child.name() for child in network.children())
    out["bad_pivot_message"] = _message(
        call["copy_to_points"], source=sphere.path(), target=box.path(),
        comment="bad pivot", pivot="wobbly", name="bad_copy",
    )
    out["bad_vector4_message"] = _message(
        call["create_attributes"], path=box.path(), comment="bad orient", name="bad_orient",
        attributes=[{"name": "orient", "class": "point", "type": "vector4", "typeinfo": "quaternion",
                     "value": [0, 0, 1]}],
    )
    out["typeinfo_bad_messages"] = {
        "quaternion_on_vector": _message(
            call["set_attrib_typeinfo"], path=faced.path(), typeinfo={"aim": "quaternion"},
            comment="bad quaternion", name="bad_quaternion"),
        "ambiguous": _message(
            call["set_attrib_typeinfo"], path=faced.path(), typeinfo={"facing": "normal"},
            comment="ambiguous facing", name="bad_ambiguous"),
        "unknown": _message(
            call["set_attrib_typeinfo"], path=faced.path(),
            typeinfo={"no_such_attrib": "vector"}, comment="unknown", name="bad_unknown"),
        "string": _message(
            call["set_attrib_typeinfo"], path=chain, typeinfo={"label": "vector"},
            comment="vector on a string", name="bad_string"),
    }

    # Make the read-back deliberately mismatch to produce a failure after the node is created. The connections and display flag
    # must return to their state before the call.
    import houdini_mcp_sop.typeinfo as attribs_module

    original = attribs_module.type_info_of
    attribs_module.type_info_of = lambda attrib: "none"
    try:
        out["typeinfo_atomic_message"] = _message(
            call["set_attrib_typeinfo"], path=faced.path(), typeinfo={"aim": "vector"},
            comment="Forced read-back failure", name="forced_failure", display=True,
        )
    finally:
        attribs_module.type_info_of = original
    out["typeinfo_atomic"] = {
        "node_gone": hou.node(f"{network.path()}/forced_failure") is None,
        "spin_input": spin.inputs()[0].path(),
        "dot_input": dot.inputItem().path(),
    }
    out["rollback"] = {
        "children_same": sorted(c.name() for c in network.children()) == children_before,
        "display_same": network.displayNode().path() == display_before,
    }
    out["faced_path"] = faced.path()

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
