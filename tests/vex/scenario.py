"""houdini_mcp_vex regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this
file as a hython subprocess and reads and checks the one JSON line printed at the end.
Same approach as tests/package_order and tests/sop.

What is pinned down here:

  - A VEXpression is translated to plain VEX and compiled with vcc (line/column numbers preserved)
  - If the compile fails, no node is created and the existing code is not overwritten
  - opinputN bindings are cross-checked against the second and later inputs
  - ch()-family calls are auto-created as spare parameters (create_channel_parms). They are made in
    the same folder as the Houdini button (right before the snippet), and after creation the snippet is
    re-entered so the value is actually reflected in the result
    (a parameter made after the code was entered reads 0 until re-entered - Houdini bug #123616)
  - ch() paths pointing to another node (`ch("../ctrl/amp")`) and invalid names are not made into
    spare parameters but reported separately as external_refs/unresolved_channel_refs
    (2026-09 review major #1, #6)
  - Even if the type of channel_values does not match, it is reported via invalid_values without an
    exception and the node stays as it is (2026-09 review major #2)
  - Summaries and argument names are extracted from the installed help (vex.zip/expressions.zip)
  - The two pitfalls of the OpenCL SOP (empty Bindings entry, kernelname mismatch) are
    diagnosed accurately
  - OpenCL compiler diagnostics (`<kernel>:line:col: error: ...`) match the real error
    text and are traced back to the line number in the user's kernelcode, not the line number
    of the generated program (2026-09 review minor #3)
  - unresolved_binds looks for attributes only within the binding's class, and when an
    'Invalid attribute' error occurs the summary prefers that hint
    (2026-09 review minor #4)
  - A wrangle may create attributes freely, but a new float vector/matrix whose name means position, direction,
    normal, rotation or transform is rejected if it has no type info: no node is left (create) and the
    previous code is kept (update). Whoever creates it decides - the rejection message gives the
    setattribtypeinfo line to put in the code, and literal calls in the code count as declarations, even
    "none" and the 0-point case. Writing to something made earlier (the shape create_attributes makes)
    leaves the type info as is

**Every registered tool is called, none left out.** Tools not called are reported as `uncalled`
and the test fails.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "VEXTEST_JSON:"
"""Only the one line with this prefix is read by the test. Because it is mixed with the output of Houdini itself."""

WORKING_KERNEL = """#bind point P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    P[idx] = P[idx] + (float3)(0, 1, 0);
}
"""

SYNTAX_ERROR_KERNEL = """#bind point P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    P[idx].x = P[idx].x +
}
"""
"""The 6th line has only an operator and no operand (measured: clang gives
'expected expression' at the `}` on the next line - so the line number pinned down is 7)."""

AT_SYNTAX_ERROR_KERNEL = """#bind point &P float3

@KERNEL
{
    float3 p = zz;
    p.x += ww;
    p.x += ww;
    @P.set(qq);
}
"""
"""Kernel in @-binding mode. Line 5 is unique, lines 6 and 7 have the same text, and line 8 is
echoed by clang as `AT_P_set(qq);` (measured in the GUI) - all three must be traced back to kernelcode
lines."""

WRITE_MISSING_ATTRIB_KERNEL = """#bind point &missing float3
kernel void k(int nelem, __global float3* missing)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    missing[idx].x = missing[idx].x + 1.0f;
}
"""
"""`missing` is a point attribute that is not on the input. Because it is a write (&) binding, the
`Invalid attribute 'missing'` cook error occurs as measured (a read would leave only a warning and no
error)."""

CLASS_MISMATCH_KERNEL = """#bind prim P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
}
"""
"""`P` is a point attribute, not a primitive attribute - if the class were ignored and it were
looked for in any class, this binding would (wrongly) come out as resolved."""


_FINDERS = {
    "point": "findPointAttrib",
    "prim": "findPrimAttrib",
    "vertex": "findVertexAttrib",
    "detail": "findGlobalAttrib",
}


DECLARE_SNIPPET = (
    '{ vector value = {0, 0, 0}; addattrib(0, "point", "dir", value); '
    'setattribtypeinfo(0, "point", "dir", "vector"); }\n'
    '{ vector value = {0, 0, 0}; addattrib(0, "point", "rest", value); '
    'setattribtypeinfo(0, "point", "rest", "point"); }'
)
"""The shape of the declaration node that create_attributes (sop pack) makes. The vex pack does not know the sop pack, so it is imitated with hou."""


def _typeinfo_steps(hou, call, run, parent: str, box) -> dict[str, object]:
    """Type info rule scenario. Also checks that a rejection leaves no node or code behind."""
    out: dict[str, object] = {}

    def attempt(tool: str, **kwargs) -> str:
        try:
            call[tool](**kwargs)
        except Exception as exc:  # Check that the rejection message says what to do next.
            return str(exc)
        return ""

    def hom_type(path: str, cls: str, name: str) -> str | None:
        attrib = getattr(hou.node(path).geometry(), _FINDERS[cls])(name)
        return None if attrib is None else attrib.options().get("type", "")

    def code_of(path: str) -> str:
        return hou.node(path).parm("snippet").unexpandedString()

    def created(report: dict) -> dict[str, str]:
        return {f"{a['class']}:{a['name']}": a["typeinfo"] for a in report["attributes_created"]}

    inputs = [box.path()]

    # dir and rest look like direction/position but have no type info, so they are rejected and no node is left.
    out["typeinfo_rejected_message"] = attempt(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};\nv@rest = @P;",
        comment="Undeclared direction and position must be rejected (regression)",
        name="dir_undeclared", input_paths=inputs,
    )
    out["typeinfo_rejected_absent"] = hou.node(parent + "/dir_undeclared") is None

    # Writing to something declared earlier passes and the type info stays as is.
    declared = hou.node(parent).createNode("attribwrangle", node_name="declare_dir_rest")
    declared.setInput(0, box)
    declared.parm("class").set(0)
    declared.parm("snippet").set(DECLARE_SNIPPET)
    fill = run(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};\nv@rest = @P;",
        comment="Fill the declared direction and rest position (regression)",
        name="fill_declared", input_paths=[declared.path()],
    )
    out["typeinfo_declared"] = {
        "dir": hom_type(fill["path"], "point", "dir"),
        "rest": hom_type(fill["path"], "point", "rest"),
        "attributes_created": fill["attributes_created"],
        "code": code_of(fill["path"]),
    }

    # Other new attributes are not blocked: scalar, int, string, array, a vector of unknown meaning, color, UV,
    # standard names (they get type info automatically).
    free = run(
        "create_wrangle", parent=parent,
        code=(
            'f@mask = 1;\ni@count = 3;\ns@label = "a";\nf[]@weights = array(1.0, 2.0);\n'
            "v@noise3 = {1, 2, 3};\nv@tint = {1, 0, 0};\nu@uv2 = {0, 0};\n"
            "v@N = {0, 1, 0};\nv@Cd = {1, 0, 0};"
        ),
        comment="Attributes that need no declaration (regression)", name="free_attribs",
        input_paths=inputs,
    )
    out["typeinfo_free"] = created(free)

    # A matrix counts as a transform. A name containing local is relative to a parent, so it does not count.
    out["typeinfo_matrix_message"] = attempt(
        "create_wrangle", parent=parent, code="4@xform = ident();",
        comment="Undeclared transform matrix must be rejected (regression)",
        name="xform_undeclared", input_paths=inputs,
    )
    local = run(
        "create_wrangle", parent=parent, code="4@localxform = ident();",
        comment="Local matrices do not follow the geometry (regression)", name="local_xform",
        input_paths=inputs,
    )
    out["typeinfo_local_matrix"] = created(local)

    # It passes if the creating code sets it via setattribtypeinfo. "none" looks the same in the result as not set,
    # and with no points the call does not run, so literal calls in the code are read and counted as declarations.
    in_code = run(
        "create_wrangle", parent=parent,
        code='v@aim = {1, 0, 0};\nsetattribtypeinfo(0, "point", "aim", "vector");',
        comment="Type info set in the code itself (regression)", name="typeinfo_in_code",
        input_paths=inputs,
    )
    out["typeinfo_in_code"] = created(in_code)
    plain = run(
        "create_wrangle", parent=parent,
        code='v@dir = {0, 1, 0};\nsetattribtypeinfo(0, "point", "dir", "none");',
        comment="Direction-like name declared as plain data (regression)", name="dir_plain_data",
        input_paths=inputs,
    )
    out["typeinfo_none_in_code"] = created(plain)
    no_points = run(
        "create_wrangle", parent=parent,
        code='v@rest = @P;\nsetattribtypeinfo(0, "point", "rest", "point");',
        comment="Declared in code with no points to run over (regression)", name="rest_no_points",
    )
    out["typeinfo_no_points"] = created(no_points)

    # If update newly creates a direction-like attribute, it is rejected and the previous code is left as is.
    before = code_of(free["path"])
    message = attempt("update_wrangle", path=free["path"], code=before + "\nv@offset = {0, 1, 0};")
    out["typeinfo_update_reject"] = {
        "message": message,
        "code_kept": code_of(free["path"]) == before,
        "offset_absent": hom_type(free["path"], "point", "offset") is None,
        "box": box.path(),
    }

    # Generator with no input: the always-present P is not counted as newly created. Creating a position points to an empty Add SOP.
    gen = run(
        "create_wrangle", parent=parent, code="addpoint(0, {0, 0, 0});",
        comment="Generator that only makes points (regression)", name="gen_points",
        run_over="detail",
    )
    out["typeinfo_generator"] = gen["attributes_created"]
    out["typeinfo_generator_message"] = attempt(
        "create_wrangle", parent=parent,
        code='int p = addpoint(0, {0, 0, 0});\nsetpointattrib(0, "center", p, {0, 0, 0});',
        comment="Generator making an undeclared position must be rejected (regression)",
        name="gen_center", run_over="detail",
    )

    # Volume wranglers are not examined.
    volume = run(
        "create_wrangle", parent=parent, code="@density = 1;",
        comment="Volume wrangles are not checked (regression)", name="volume_density",
        node_type="volumewrangle",
    )
    out["typeinfo_volume"] = {
        key: volume.get(key) for key in ("attributes_created", "typeinfo_check")
    }

    # If the cook fails, it is not examined and says so (the node stays).
    broken = hou.node(parent).createNode("attribwrangle", node_name="broken_upstream")
    broken.setInput(0, box)
    broken.parm("snippet").set("@P.y += ;")
    downstream = run(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};",
        comment="Downstream of a broken node (regression)", name="after_broken",
        input_paths=[broken.path()],
    )
    out["typeinfo_unchecked"] = downstream.get("typeinfo_check")

    # A wrangle made without going through the tools is pointed out by diagnose_wrangle.
    raw = hou.node(parent).createNode("attribwrangle", node_name="raw_untyped_dir")
    raw.setInput(0, box)
    raw.parm("snippet").set("v@dir = {0, 1, 0};")
    raw_diag = run("diagnose_wrangle", path=raw.path())
    out["typeinfo_diagnose"] = {
        "missing": raw_diag.get("typeinfo_missing"),
        "hint": raw_diag.get("typeinfo_hint"),
        "summary": raw_diag["summary"],
    }
    return out


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_vex", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all() if spec.package == "houdini_mcp_vex"}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # The test must know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    parent = hou.node("/obj").createNode("geo", node_name="vex_regression").path()

    box = hou.node(parent).createNode("box", node_name="wall_body")
    sphere = hou.node(parent).createNode("sphere", node_name="reference_sphere")

    # --- reference ----------------------------------------------------
    out["contexts"] = run("list_vex_contexts")
    out["contexts_sop"] = run("list_vex_contexts", context="sop")
    out["noise_info"] = run("vex_function_info", name="noise", context="sop")
    out["noise_fuzzy"] = run("vex_function_info", name="nois", context="sop")
    out["search_noise"] = run("vex_function_info", query="curl noise", context="sop")
    out["search_random_point"] = run("vex_function_info", query="random point")
    out["expr_ch"] = run("expression_function_info", name="ch")
    out["expr_search"] = run("expression_function_info", query="clamp value")

    # --- validate (compile only, does not touch the scene) -------------
    out["validate_ok"] = run(
        "validate_vex", code="@P.y += 1;", mode="snippet", context="cvex"
    )
    out["validate_cross_check"] = run(
        "validate_vex", code="@P.y += @nosuch;", input_path=box.path()
    )
    # The pre-compile sees the same thing as the wrangle: it does not reject the $PI that Houdini expands first (H4).
    out["validate_dollar_pi"] = call["validate_vex"](code="@P.y += 2 * $PI;", mode="snippet")["ok"]
    # HScript expressions inside backticks are not executed - a check tool visible even in read-only sessions must not become an execution channel.
    call["validate_vex"](code='string s = "`run("set -g HMCP_BACKTICK = ran")`";', mode="snippet")
    out["validate_backtick_ran"] = hou.text.expandString("$HMCP_BACKTICK")
    # Common compile errors come with how to fix them (H9).
    hinted = call["validate_vex"](
        code="vector c = lerp({0, 0, 0}, {1, 1, 1}, rand(@ptnum));\nfloat s = smoothstep(0, 1, @P.y);",
        mode="snippet",
    )
    out["validate_hints"] = hinted.get("hints", [])
    broken = call["validate_vex"](code="@P.y +=;;; garbage", mode="snippet")
    out["validate_broken_ok"] = broken["ok"]
    out["validate_broken_error_line"] = broken["errors"][0]["line"] if broken["errors"] else None
    called.add("validate_vex")

    # --- create_wrangle: multiple inputs, auto-creating channel parameters -
    wrangle = run(
        "create_wrangle",
        parent=parent,
        code=(
            '@P.y += chf("height") * fit01(rand(@ptnum), 0, 1);\n'
            "@Cd = v@opinput1_P * 0 + 1;"
        ),
        comment="Push wall points up and tint from reference sphere (regression)",
        name="push_and_tint",
        run_over="point",
        input_paths=[box.path(), sphere.path()],
    )
    out["wrangle_created"] = {
        "path": wrangle["path"],
        "channels": wrangle["channels"],
        "channel_parms": wrangle["channel_parms"],
        "cross_check": wrangle["cross_check"],
        "cook_points": wrangle["cook"]["points"],
        "attrib_summary_keys": sorted(wrangle["cook"].get("attrib_summary", {})),
    }

    # --- update_wrangle -------------------------------------------------
    updated = run(
        "update_wrangle",
        path=wrangle["path"],
        code='@P.y += chf("height");\n@Cd = {1, 0, 0};',
        comment="Push wall points up (regression, updated)",
    )
    out["wrangle_updated"] = {
        "channel_parms": updated["channel_parms"],
        "previous_line_count": updated["previous_line_count"],
    }

    # --- create_wrangle: if ch() is a path pointing at another node / an invalid
    # name, no spare parameter is created and it is reported via external_refs
    # (2026-09 review major #1, #6) -----------------------------------------
    ctrl = hou.node(parent).createNode("null", node_name="ctrl_amp")
    ctrl.addSpareParmTuple(hou.FloatParmTemplate("amp", "Amp", 1))
    ctrl.addSpareParmTuple(hou.FloatParmTemplate("offset", "Offset", 3))  # a path that resolves to a ParmTuple
    ext_wrangle = run(
        "create_wrangle",
        parent=parent,
        code=(
            '@P.y += ch("../ctrl_amp/amp") + ch("/obj/nothere/amp") '
            '+ ch("my amp");\n'
            'vector offset = chv("../ctrl_amp/offset");\n'
            '@P += offset;'
        ),
        comment="External ch() references, resolved and unresolved (regression)",
        name="external_channel_refs",
    )
    out["wrangle_external_refs"] = {
        "channel_parms": ext_wrangle["channel_parms"],
        "unresolved_channel_refs": ext_wrangle.get("unresolved_channel_refs"),
    }

    # --- create_wrangle: even if the channel_values type does not match, the node is not
    # left broken (2026-09 review major #2) ---------------------------------
    bad_values_wrangle = run(
        "create_wrangle",
        parent=parent,
        code='@Cd = chv("tint");',
        comment="channel_values type mismatch must not leave a broken node (regression)",
        name="bad_channel_values",
        channel_values={"tint": "not-a-vector"},
    )
    out["wrangle_bad_channel_values"] = {
        "path": bad_values_wrangle["path"],
        "channel_parms": bad_values_wrangle["channel_parms"],
        "node_present": hou.node(bad_values_wrangle["path"]) is not None,
    }

    # --- list_wrangles / diagnose_wrangle -------------------------------
    listed = run("list_wrangles", root=parent)
    out["list_wrangles_count"] = listed["count"]

    diag = run("diagnose_wrangle", path=wrangle["path"], cook=True)
    out["diagnose_summary"] = diag["summary"]

    # Even if the compile fails, no node is created + broken code says
    # what to do next.
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y +=;;; garbage",
            comment="should not be created", name="broken_wrangle",
        )
        out["reject_message"] = ""
    except Exception as exc:
        out["reject_message"] = str(exc)
    out["broken_wrangle_absent"] = hou.node(parent + "/broken_wrangle") is None

    # comment is required
    try:
        call["create_wrangle"](parent=parent, code="@P.y += 1;", comment="   ", name="no_comment")
        out["comment_required_message"] = ""
    except Exception as exc:
        out["comment_required_message"] = str(exc)

    # Wrong input path / missing group parameter: even if it fails after creating the node, no half-made
    # node remains in the scene (2026-09 re-review major).
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y += 1;", comment="bad input path must not leave a node",
            name="bad_input", input_paths=["/obj/nope_not_here"],
        )
        out["bad_input_message"] = ""
    except Exception as exc:
        out["bad_input_message"] = str(exc)
    out["bad_input_absent"] = hou.node(parent + "/bad_input") is None
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y += 1;", comment="setInput failure must not leave a node",
            name="bad_input_index", input_paths=[box.path()] * 4, node_type="attribwrangle",
        )
        out["bad_input_index_raised"] = False
    except Exception:
        out["bad_input_index_raised"] = True
    out["bad_input_index_absent_or_ok"] = (
        not out["bad_input_index_raised"] or hou.node(parent + "/bad_input_index") is None
    )

    # An empty comment in update_wrangle is rejected before the code is changed (re-review minor).
    target = run(
        "create_wrangle", parent=parent, code="@P.y += 1;",
        comment="target for empty comment update", name="empty_comment_target",
    )
    try:
        call["update_wrangle"](path=target["path"], code="@P.y += 2;", comment="  ")
        out["update_empty_comment_message"] = ""
    except Exception as exc:
        out["update_empty_comment_message"] = str(exc)
    out["update_empty_comment_code"] = hou.node(target["path"]).parm("snippet").eval()

    # If the same name is read by ch functions of different shapes, it is not created and is reported via conflicts.
    mixed = run(
        "create_wrangle", parent=parent,
        code='@P.y += chf("k"); @Cd = chv("k");',
        comment="mixed ch functions on the same name", name="mixed_ch",
    )
    out["mixed_ch_parms"] = mixed["channel_parms"]

    # The created ch() parameters actually change the result (top of the box 0.5 + lift). The folder is the same as the Houdini button.
    lift_code = '@P.y += chf("lift");\nv@Cd = vector(chramp("palette", @P.y));'
    lifted = run(
        "create_wrangle", parent=parent, code=lift_code,
        comment="Lift points by a channel and tint by a color ramp (regression)", name="lift_by_channel",
        input_paths=[box.path()], channel_values={"lift": 2.0},
    )
    lifted_node = hou.node(lifted["path"])

    def top() -> float:
        return round(max(p.position()[1] for p in lifted_node.geometry().points()), 4)

    ptg = lifted_node.parmTemplateGroup()
    folder = ptg.find("folder_generatedparms_snippet")
    out["channel_rebind"] = {
        "top_after_create": top(),
        "folder_parms": [t.name() for t in folder.parmTemplates()] if folder else None,
        "folder_label": folder.label() if folder else None,
        "folder_index": list(ptg.findIndices(folder)) if folder else None,
        "snippet_index": list(ptg.findIndices("snippet")),
        "palette_ramp": lifted_node.parm("palette").parmTemplate().parmType().name(),
    }
    run(
        "update_wrangle", path=lifted["path"],
        code='@P.y += chf("lift") + chf("extra");\nv@Cd = vector(chramp("palette", @P.y));',
        channel_values={"extra": 1.0},
    )
    out["channel_rebind"]["top_after_update"] = top()

    # --- type info of new attributes ----------------------------------------
    out.update(_typeinfo_steps(hou, call, run, parent, box))

    # --- diagnose_opencl --------------------------------------------------
    ocl_empty_bindings = hou.node(parent).createNode("opencl", node_name="ocl_empty_bindings")
    ocl_empty_bindings.setInput(0, box)
    ocl_empty_bindings.parm("usecode").set(1)
    ocl_empty_bindings.parm("atbinding").set(1)
    ocl_empty_bindings.parm("kernelname").set("k")
    ocl_empty_bindings.parm("kernelcode").set(WORKING_KERNEL)
    out["opencl_empty_bindings"] = run("diagnose_opencl", path=ocl_empty_bindings.path())

    ocl_working = hou.node(parent).createNode("opencl", node_name="ocl_working")
    ocl_working.setInput(0, box)
    ocl_working.parm("usecode").set(1)
    ocl_working.parm("atbinding").set(1)
    ocl_working.parm("bindings").set(0)
    ocl_working.parm("kernelname").set("k")
    ocl_working.parm("kernelcode").set(WORKING_KERNEL)
    working_diag = call["diagnose_opencl"](path=ocl_working.path(), input_path=box.path())
    called.add("diagnose_opencl")
    out["opencl_working"] = working_diag

    # The real compile error text is parsed into kernel_diagnostics, and traced back to the
    # line number in the user's kernelcode, not the line number of the generated program
    # (thousands of lines) (2026-09 review minor #3).
    ocl_syntax_error = hou.node(parent).createNode("opencl", node_name="ocl_syntax_error")
    ocl_syntax_error.setInput(0, box)
    ocl_syntax_error.parm("usecode").set(1)
    ocl_syntax_error.parm("atbinding").set(1)
    ocl_syntax_error.parm("bindings").set(0)
    ocl_syntax_error.parm("kernelname").set("k")
    ocl_syntax_error.parm("kernelcode").set(SYNTAX_ERROR_KERNEL)
    out["opencl_syntax_error"] = call["diagnose_opencl"](path=ocl_syntax_error.path())

    ocl_at_error = hou.node(parent).createNode("opencl", node_name="ocl_at_error")
    ocl_at_error.setInput(0, box)
    ocl_at_error.parm("usecode").set(1)
    ocl_at_error.parm("atbinding").set(1)
    ocl_at_error.parm("bindings").set(0)
    ocl_at_error.parm("kernelcode").set(AT_SYNTAX_ERROR_KERNEL)
    out["opencl_at_error"] = call["diagnose_opencl"](path=ocl_at_error.path())

    # unresolved_binds shows up in the summary before the 'Invalid attribute' cook error
    # (2026-09 review minor #4).
    ocl_invalid_attr = hou.node(parent).createNode("opencl", node_name="ocl_invalid_attr")
    ocl_invalid_attr.setInput(0, box)
    ocl_invalid_attr.parm("usecode").set(1)
    ocl_invalid_attr.parm("atbinding").set(1)
    ocl_invalid_attr.parm("bindings").set(0)
    ocl_invalid_attr.parm("kernelname").set("k")
    ocl_invalid_attr.parm("kernelcode").set(WRITE_MISSING_ATTRIB_KERNEL)
    out["opencl_invalid_attribute"] = call["diagnose_opencl"](
        path=ocl_invalid_attr.path(), input_path=box.path()
    )

    # unresolved_binds looks for attributes only within the binding's class
    # (2026-09 review minor #4).
    ocl_class_mismatch = hou.node(parent).createNode("opencl", node_name="ocl_class_mismatch")
    ocl_class_mismatch.setInput(0, box)
    ocl_class_mismatch.parm("usecode").set(1)
    ocl_class_mismatch.parm("atbinding").set(1)
    ocl_class_mismatch.parm("bindings").set(0)
    ocl_class_mismatch.parm("kernelname").set("k")
    ocl_class_mismatch.parm("kernelcode").set(CLASS_MISMATCH_KERNEL)
    out["opencl_class_mismatch"] = call["diagnose_opencl"](
        path=ocl_class_mismatch.path(), input_path=box.path()
    )

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
