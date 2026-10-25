"""Create, update, list and diagnose wrangle nodes (VEX is compile-checked before it enters the scene).

create_wrangle and update_wrangle **compile the code before putting it into the scene.**
If the compile fails, they neither create the node nor overwrite the existing code. This is so the
model does not leave broken VEX in the scene.

SOP geometry wrangles are filtered once more: attributes may be created freely, but if a new float
vector/matrix whose name means position, direction, normal, rotation or transform has no type info, the node
is deleted (create) or the previous code is restored (update). Whoever creates it also decides the type info -
put a setattribtypeinfo line in that code. See `typeinfo` for details.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Iterator

import hou

from houdini_mcp import codeguard, tool, undoable

from . import channels
from . import snippet
from . import typeinfo
from .validate import (
    DEFAULT_CONTEXT,
    ElementClass,
    VexType,
    check,
    cross_check,
    format_errors,
    geometry_attribs,
)

SNIPPET_PARMS = ("snippet", "vexsnippet")
"""Names of the string parameter that holds the VEX snippet. Differs by node type (measured)."""

VOP_CODE_TYPES = frozenset({"snippet", "inline"})
"""Types in the VOP category that hold VEX in the `code` parameter."""

RUN_OVER_INDEX = {"detail": 0, "prim": 1, "primitive": 1, "point": 2, "vertex": 3}
"""Menu order of the class parameter of attribwrangle."""

MAX_NODES = 500
MAX_PREVIEW = 240
MAX_INPUTS = 4
"""Upper limit on the inputs a SOP-family wrangle accepts (measured: attribwrangle.maxNumInputs() == 4)."""

def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. Check the path with list_children or find_nodes."
        )
    return node


def _walk(root: hou.Node, depth: int) -> Iterator[hou.Node]:
    stack: list[tuple[hou.Node, int]] = [(c, 1) for c in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node
        seen += 1
        if seen >= MAX_NODES:
            return
        if level < depth:
            stack.extend((c, level + 1) for c in node.children())


def snippet_parm(node: hou.Node) -> hou.Parm | None:
    """Find the VEX snippet parameter on the node. None if it is not a wrangle."""
    names: list[str] = list(SNIPPET_PARMS)
    category = node.type().category().name()
    if category == "Vop" and node.type().name() in VOP_CODE_TYPES:
        names.append("code")
    for name in names:
        parm = node.parm(name)
        if parm is None:
            continue
        if parm.parmTemplate().type() == hou.parmTemplateType.String:
            return parm
    return None


def _require_snippet_parm(node: hou.Node) -> hou.Parm:
    parm = snippet_parm(node)
    if parm is None:
        raise ValueError(
            f"{node.path()} is not a wrangle (type {node.type().name()}). "
            f"It has no VEX snippet parameter ({', '.join(SNIPPET_PARMS)}). "
            f"Use list_wrangles to find the wrangles in the scene first."
        )
    return parm


def _run_over_of(node: hou.Node, fallback: str = "point") -> str:
    """Read the element it runs over from the node's class parameter. fallback if absent."""
    parm = node.parm("class")
    if parm is None:
        return fallback
    index = parm.eval()
    for name, value in RUN_OVER_INDEX.items():
        if value == index and name != "primitive":
            return name
    return fallback


# ---- input attributes ---------------------------------------------------


def _connected_input_attribs(node: hou.Node) -> dict[int, dict[str, dict[str, str]]]:
    """geometry_attribs for each connected input. Only the non-empty ones are included.

    The index is directly the N of `@opinput{N}_attr` (input 0 is used plainly as `@attr`).
    """
    result: dict[int, dict[str, dict[str, str]]] = {}
    for index, upstream in enumerate(node.inputs()):
        if upstream is None:
            continue
        attribs = geometry_attribs(upstream)
        if attribs:
            result[index] = attribs
    return result


# ---- cook ----------------------------------------------------------------


def _cook_report(
    node: hou.Node,
    *,
    run_over: str = "point",
    write_names: tuple[str, ...] = (),
    force: bool = True,
) -> dict[str, Any]:
    """Cook and summarize the result. So there is never a case of creating something without knowing whether it works.

    Uses pointCount()/primCount() - len(geo.points()) pulls the whole point array up into a
    Python list and then measures the length, so it is slow on large geometry (the measured
    difference is proportional to geometry size).

    force=False is used right after the type info check (typeinfo.enforce) has just cooked. If the
    code or values changed since, the node is dirty and cooks again; otherwise the same cook is not
    done twice (measured: cook(force=False) cooks only when needsToCook()).
    """
    report: dict[str, Any] = {}
    try:
        node.cook(force=force)
    except hou.OperationFailed as exc:
        report["cook_failed"] = str(exc).splitlines()[0]

    for kind in ("errors", "warnings"):
        method = getattr(node, kind, None)
        if method is None:
            continue
        try:
            items = [t.strip() for t in method() if t and t.strip()]
        except hou.OperationFailed:
            items = []
        if items:
            report[kind] = [t[:600] for t in items[:5]]

    getter = getattr(node, "geometry", None)
    if getter is None:
        return report
    try:
        geo = getter()
    except hou.OperationFailed:
        geo = None
    if geo is None:
        return report

    report["points"] = geo.pointCount()
    report["prims"] = geo.primCount()

    if write_names:
        summaries: dict[str, Any] = {}
        for name in write_names:
            summary = channels.summarize_attrib(geo, run_over, name)
            if summary is not None:
                summaries[name] = summary
        if summaries:
            report["attrib_summary"] = summaries
    return report


def _reject_on_error(result: dict[str, Any], what: str) -> None:
    if result["ok"]:
        return
    raise ValueError(
        f"The VEX does not compile, so {what}. Fix the errors below and call again.\n"
        f"{format_errors(result)}"
    )


def _recook(node: hou.Node) -> None:
    """Cook again with the restored code. Even if the restored state has errors, they were there originally."""
    try:
        node.cook(force=True)
    except hou.OperationFailed:
        pass


# ---- tools ---------------------------------------------------------------


@tool()
@undoable("Create wrangle")
def create_wrangle(
    parent: str,
    code: str,
    comment: str,
    node_type: str = "attribwrangle",
    name: str | None = None,
    run_over: ElementClass = "point",
    group: str | None = None,
    input_paths: list[str] | None = None,
    attrib_types: dict[str, VexType] | None = None,
    create_channel_parms: bool = True,
    channel_values: dict[str, Any] | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create a wrangle node with VEX code, compile-checking the code first.

    This is the tool for real VEX work: values computed per element, geometry edits,
    logic. To only add attributes with constant values (pscale, orient, a matrix, a
    label), use create_attributes (sop package) instead - it takes the class, data type
    and type info as data and writes the VEX itself.

    If compilation fails, no node is created and the errors come back with line
    and column numbers, so broken code never enters the scene.

    After creation the node is cooked and the result is returned (point/prim
    counts, node errors, min/max/mean of written attributes). With inputs
    connected, it also checks that the attributes the code reads exist. The
    node is placed at a good spot in the network. The display flag moves to this
    node only with display=True (SOP only); by default the currently displayed
    node is left alone.

    New attributes (SOP geometry wrangles such as attribwrangle): whoever creates
    an attribute sets its type info - create_attributes (sop package) takes it as
    data, a wrangle sets it in its own code with setattribtypeinfo(). Type info
    tells the Transform SOP and other nodes that move geometry how to change an
    attribute; without it the values stay put while the geometry moves. Standard
    names (P, N, v, up, orient, Cd, uv) get it automatically, and most new
    attributes need none. A new vector or matrix attribute whose name means a
    position, direction, normal, orientation or transform (rest, restP, center,
    dir, aim, offset, tangentu, restN, xform ...) must get it: if the code leaves
    it out, the call is rejected (no node is created) and the message gives the
    setattribtypeinfo lines to add. A literal call in the code counts, "none"
    included. Writing an attribute that already exists keeps its type info. The
    result lists attributes_created (class, name, type, size, typeinfo).

    Give name a role-revealing value; defaults like attribwrangle1 make the
    graph unreadable later. Good: scatter_noise, orient_to_normal.

    Args:
        parent: Parent network path, e.g. /obj/geo1.
        code: Wrangle snippet, using `@` syntax as is: `@P.y += 1;`.
        comment: What this wrangle does. Required. Stored in the scene, so write
            it in English, e.g. "Push points up by noise".
        node_type: Node type to create: attribwrangle, pointwrangle,
            volumewrangle, deformationwrangle, popwrangle, geometrywrangle,
            channelwrangle, etc.
        name: Node name, in English, revealing the role. Houdini picks one if omitted.
        run_over: Element class it runs over: "point", "prim", "vertex" or
            "detail". Applies only to nodes with a class parameter.
        group: Group to process. Omit for all.
        input_paths: Node paths to connect as inputs 0, 1, 2, 3 in order (max 4;
            connecting fails if the node type accepts fewer). Read inputs after
            the first in code as `@opinput1_P`.
        attrib_types: Types for attributes written without a prefix,
            e.g. {"myvec": "vector"}.
        create_channel_parms: Create a spare parameter of the matching type for
            each `ch()`/`chf()`/`chv()`/`chi()`/`chs()`/`chramp()` call, the way the
            button next to the snippet does: in the "Generated Channel Parameters"
            folder above the code (`vector(chramp(...))` makes a color ramp), and the
            code is set again so the node picks the new parameters up. Default
            True; without it ch() silently reads 0 until the parameter exists.
            Paths to other nodes like `ch("../other/amp")` are not created;
            they are reported in channel_parms.external_refs. A name read by
            functions of different shapes (chf("k") and chv("k")) is not
            created and is reported in channel_parms.conflicts.
        channel_values: Initial values for the created (or existing) channel
            parameters, e.g. {"scale": 0.5}. Unknown names go to
            skipped_values; wrongly typed values (e.g. a string for a vector
            parm) go to invalid_values without raising.
        display: True moves the display and render flags to this node (SOP
            only). Default False leaves the currently displayed node alone.
    """
    # The snippet goes through Houdini string expansion when cooked - HScript inside backticks runs (codeguard).
    codeguard.check_text("The wrangle code", code)
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Describe what this wrangle does."
        )
    if run_over not in RUN_OVER_INDEX:
        raise ValueError(
            f"run_over must be one of {', '.join(sorted(RUN_OVER_INDEX))}: "
            f"{run_over!r}"
        )
    if input_paths and len(input_paths) > MAX_INPUTS:
        raise ValueError(
            f"At most {MAX_INPUTS} inputs are allowed: got {len(input_paths)}."
        )

    parent_node = _require(parent)
    # Resolve all input paths before creating the node - so a half-made node does not
    # remain in the scene because of a wrong path.
    input_nodes = [_require(ref) for ref in (input_paths or [])]
    result = check(code, context=DEFAULT_CONTEXT, attrib_types=attrib_types)
    _reject_on_error(result, "no node was created")

    try:
        node = parent_node.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent}. Check that the type "
            f"is usable in that network: attribwrangle for SOP, geometrywrangle "
            f"for DOP. ({exc})"
        ) from exc

    parm = snippet_parm(node)
    if parm is None:
        node.destroy()
        raise ValueError(
            f"{node_type!r} has no VEX snippet parameter. Pick a wrangle node "
            f"type: attribwrangle, pointwrangle, volumewrangle, "
            f"deformationwrangle, popwrangle, geometrywrangle, channelwrangle."
        )

    # From here on, if anything fails the node is deleted. @undoable only closes the Undo group
    # and does not undo, so a half-made node with no comment would remain in the scene.
    try:
        parm.set(code)
        class_parm = node.parm("class")
        if class_parm is not None:
            class_parm.set(RUN_OVER_INDEX[run_over])
        if group:
            group_parm = node.parm("group")
            if group_parm is None:
                raise ValueError(
                    f"{node_type!r} has no group parameter. Call again without group."
                )
            group_parm.set(group)

        for index, (ref, upstream) in enumerate(zip(input_paths or [], input_nodes)):
            try:
                node.setInput(index, upstream)
            except hou.OperationFailed as exc:
                raise ValueError(
                    f"Could not connect {ref} to input {index}. "
                    f"Check that {node_type!r} accepts at least {index + 1} inputs. "
                    f"({exc})"
                ) from exc

        node.setComment(comment.strip())
        node.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    except Exception:
        node.destroy()
        raise

    node.moveToGoodPosition()

    # Channel parameters and the type info check. The type info check runs after the channel parameters are attached (the
    # same cook as the real one). If either fails, the whole node is deleted - if a half-made node remained, calling
    # again would pile up copies with a number after the name. The display flag is moved after that for this reason.
    verdict = None
    try:
        channel_report = channels.channel_report(
            node, result["channels"], create_channel_parms, channel_values, parm.name()
        )
        if typeinfo.applies_to(node):
            verdict = typeinfo.enforce(node, code, what="so no node was created", retry="create_wrangle")
    except Exception:
        node.destroy()
        raise

    if display and node.type().category().name() == "Sop":
        node.setDisplayFlag(True)
        node.setRenderFlag(True)

    checked = verdict is not None and verdict.checked
    report = _report(node, parm, result, run_over=_run_over_of(node, run_over), force_cook=not checked)
    if channel_report is not None:
        report["channel_parms"] = channel_report
    if verdict is not None:
        report.update(typeinfo.report_fields(node, verdict))
    return report


@tool()
@undoable("Update wrangle code")
def update_wrangle(
    path: str,
    code: str,
    comment: str | None = None,
    attrib_types: dict[str, VexType] | None = None,
    create_channel_parms: bool = True,
    channel_values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replace the VEX code of a wrangle, compile-checking the new code first.

    If compilation fails, the existing code is kept and only the errors are
    returned, so a failed edit never makes things worse.

    The new-attribute rule of create_wrangle applies (SOP geometry wrangles): if
    the new code creates a vector or matrix attribute whose name means a
    position, direction, normal, orientation or transform without setting its
    type info, the update is rejected, the previous code is kept, and the
    message gives the setattribtypeinfo lines to add. The result lists
    attributes_created.

    Args:
        path: Wrangle node path.
        code: New snippet.
        comment: Also replace the comment; update it when what the node does
            has changed. Stored in the scene, so write it in English.
        attrib_types: Types for attributes written without a prefix.
        create_channel_parms: Create spare parameters for each ch()-family call
            in the new code. Default True. Same as in create_wrangle.
        channel_values: Values to set on channel parameters, e.g. {"scale": 0.5}.
            Wrongly typed values go to invalid_values without raising.
    """
    # The snippet goes through Houdini string expansion when cooked - HScript inside backticks runs (codeguard).
    codeguard.check_text("The wrangle code", code)
    node = _require(path)
    parm = _require_snippet_parm(node)
    # Check before changing the code - if it fails after changing, only the scene changes and an error is raised.
    if comment is not None and not comment.strip():
        raise ValueError(
            "comment is empty. Omit comment to keep the current one, or describe "
            "what this wrangle does (in English) to replace it."
        )
    previous = typeinfo.raw_code(parm)
    result = check(code, context=DEFAULT_CONTEXT, attrib_types=attrib_types)
    _reject_on_error(result, "the code was not changed")

    parm.set(code)
    verdict = None
    # The type info check runs before touching the channel parameters - on rejection only the code needs restoring. The code is
    # also restored if the channel parameter step fails (the spare parameters already created are harmless, so they are kept).
    try:
        if typeinfo.applies_to(node):
            verdict = typeinfo.enforce(node, code, what="so the code was not changed", retry="update_wrangle")
        channel_report = channels.channel_report(
            node, result["channels"], create_channel_parms, channel_values, parm.name()
        )
    except Exception:
        parm.set(previous)
        _recook(node)
        raise

    if comment is not None:
        node.setComment(comment.strip())
        node.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    checked = verdict is not None and verdict.checked
    report = _report(node, parm, result, run_over=_run_over_of(node), force_cook=not checked)
    report["previous_line_count"] = len(previous.splitlines())
    if channel_report is not None:
        report["channel_parms"] = channel_report
    if verdict is not None:
        report.update(typeinfo.report_fields(node, verdict))
    return report


def _report(
    node: hou.Node,
    parm: hou.Parm,
    result: dict[str, Any],
    *,
    run_over: str,
    force_cook: bool = True,
) -> dict[str, Any]:
    """The state after creating or fixing, as one chunk. So the model can decide what comes next."""
    report: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "snippet_parm": parm.name(),
        "line_count": result["line_count"],
        "bindings": result["bindings"],
        "run_over": run_over,
    }
    if result["warnings"]:
        report["warnings"] = result["warnings"]
    for key in ("assumed_float", "type_conflicts"):
        if result.get(key):
            report[key] = result[key]

    ch_calls = result["channels"]
    if ch_calls:
        report["channels"] = ch_calls
        missing = channels.missing_local(node, ch_calls)
        if missing:
            report["missing_channel_parms"] = missing
            report["channel_hint"] = (
                "A parameter referenced by ch() does not exist on the node. It reads "
                "as 0, so there is no error. Call again with create_channel_parms=True "
                "(if it was not created because of a conflict, see channel_parms.conflicts), "
                "or write the value in the code."
            )
        external = channels.unresolved_external(node, ch_calls)
        if external:
            report["unresolved_channel_refs"] = external
            report["external_ref_hint"] = (
                "ch() points to another node's parameter that cannot be found, or "
                "the name is invalid. create_channel_parms cannot fix this: a "
                "parameter created on this node does not resolve a reference to "
                "another node. Check the path and parameter name."
            )

    code = parm.evalAsString()
    _body, bindings, _conflicts = snippet.translate(code)
    write_names = tuple(sorted({b.name for b in bindings if b.write}))
    report["cook"] = _cook_report(
        node, run_over=run_over, write_names=write_names, force=force_cook
    )

    inputs = node.inputs()
    if inputs and inputs[0] is not None:
        report["input"] = {"path": inputs[0].path(), "comment": inputs[0].comment()}
    input_attribs = _connected_input_attribs(node)
    if 0 in input_attribs:
        report["cross_check"] = cross_check(
            bindings, input_attribs[0], run_over=run_over, input_attribs=input_attribs
        )
    return report


@tool()
def list_wrangles(root: str = "/obj", depth: int = 3, contains: str | None = None) -> dict[str, Any]:
    """Scan wrangles under a root and preview their code.

    Use it to see where and how much VEX the scene holds. Only the start of
    each code is shown; use diagnose_wrangle for the full code of one node.

    Args:
        root: Path to start scanning from.
        depth: How many levels of subnetworks to descend into.
        contains: Keep only wrangles whose code contains this string, e.g. "@Cd".
    """
    scope = _require(root)
    found: list[dict[str, Any]] = []
    scanned = 0
    for node in _walk(scope, depth):
        scanned += 1
        # A wrangle contains internal nodes such as attribvop inside. The inside of a locked HDA
        # is not something the user can fix, so it is left out of the list.
        if getattr(node, "isInsideLockedHDA", lambda: False)():
            continue
        parm = snippet_parm(node)
        if parm is None:
            continue
        code = parm.evalAsString()
        if contains and contains not in code:
            continue
        stripped = code.strip()
        found.append(
            {
                "path": node.path(),
                "type": node.type().name(),
                "comment": node.comment(),
                "snippet_parm": parm.name(),
                "line_count": len(code.splitlines()),
                "empty": not stripped,
                "preview": stripped[:MAX_PREVIEW],
                "truncated": len(stripped) > MAX_PREVIEW,
                "has_errors": bool(node.errors()),
            }
        )
    return {
        "root": scope.path(),
        "scanned": scanned,
        "count": len(found),
        "wrangles": found,
        "truncated": scanned >= MAX_NODES,
    }


@tool()
def diagnose_wrangle(path: str, cook: bool = True) -> dict[str, Any]:
    """Diagnose one wrangle from three angles: compile errors, cook errors and attributes.

    Seeing all three at once is the point. A wrangle that compiles but produces
    nothing usually reads a missing attribute or a ch() parameter that does not
    exist. Neither is an error; the node silently reads 0.

    With cook=True on a SOP geometry wrangle, the result also lists
    attributes_created (class, name, type, size, typeinfo) and, in
    typeinfo_missing, created vectors or matrices that look like positions or
    directions but have no type info, with the setattribtypeinfo lines to add in
    typeinfo_hint.

    Args:
        path: Wrangle node path.
        cook: Also cook the node to see real errors and statistics of written
            attributes. Set False if cooking is heavy.
    """
    node = _require(path)
    parm = _require_snippet_parm(node)
    code = parm.evalAsString()

    run_over = _run_over_of(node)
    result = check(code, context=DEFAULT_CONTEXT)

    report: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "snippet_parm": parm.name(),
        "run_over": run_over,
        "code": code,
        "compile": {
            "ok": result["ok"],
            "errors": result["errors"],
            "warnings": result["warnings"],
            "summary": result["summary"],
        },
        "bindings": result["bindings"],
    }
    for key in ("assumed_float", "type_conflicts"):
        if result.get(key):
            report[key] = result[key]

    ch_calls = result["channels"]
    if ch_calls:
        report["channels"] = ch_calls
        missing = channels.missing_local(node, ch_calls)
        if missing:
            report["missing_channel_parms"] = missing
        external = channels.unresolved_external(node, ch_calls)
        if external:
            report["unresolved_channel_refs"] = external

    _body, bindings, _conflicts = snippet.translate(code)

    inputs = node.inputs()
    if not inputs or inputs[0] is None:
        report["input"] = None
    else:
        report["input"] = {"path": inputs[0].path(), "comment": inputs[0].comment()}
        input_attribs = _connected_input_attribs(node)
        if 0 in input_attribs:
            report["cross_check"] = cross_check(
                bindings, input_attribs[0], run_over=run_over, input_attribs=input_attribs
            )

    if cook:
        write_names = tuple(sorted({b.name for b in bindings if b.write}))
        report["cook"] = _cook_report(node, run_over=run_over, write_names=write_names)
        if typeinfo.applies_to(node):
            # Read only the metadata from the result of the cook just done - values are not pulled up, so it is cheap.
            report.update(typeinfo.diagnose_fields(node, typeinfo.raw_code(parm)))

    report["summary"] = _diagnosis(report)
    return report


def _diagnosis(report: dict[str, Any]) -> str:
    """One line on what to fix first."""
    compile_result = report["compile"]
    if not compile_result["ok"]:
        return compile_result["summary"]
    cooked = report.get("cook", {})
    if cooked.get("errors"):
        return f"It compiles but the cook fails: {cooked['errors'][0]}"
    missing = report.get("cross_check", {}).get("missing") or []
    if missing:
        names = ", ".join(entry["name"] for entry in missing)
        return (
            f"Reads attributes missing from the input: {names}. They read as 0, so there is no "
            f"error, but the result may look empty."
        )
    if report.get("missing_channel_parms"):
        names = ", ".join(entry["name"] for entry in report["missing_channel_parms"])
        return (
            f"Parameters referenced by ch() do not exist on the node: {names}. They read "
            f"as 0. Call create_wrangle/update_wrangle again with create_channel_parms=True."
        )
    if report.get("unresolved_channel_refs"):
        names = ", ".join(entry["name"] for entry in report["unresolved_channel_refs"])
        return (
            f"Parameters on other nodes referenced by ch() cannot be found: {names}. "
            f"They read as 0. create_channel_parms cannot fix this (it cannot create "
            f"parameters on other nodes); check the path and parameter name."
        )
    mismatched = report.get("cross_check", {}).get("type_mismatch") or []
    if mismatched:
        first = mismatched[0]
        return (
            f"Type mismatch: {first['name']} is {first['geometry_type']} on the input "
            f"but the code reads it as {first['snippet_type']}. Fix the prefix."
        )
    untyped = report.get("typeinfo_missing") or []
    if untyped:
        names = ", ".join(f"{entry['class']}:{entry['name']}" for entry in untyped)
        return (
            f"Creates attributes that look like positions or directions but have no type info: "
            f"{names}. Transforms leave them behind. Add the setattribtypeinfo lines in typeinfo_hint "
            f"with update_wrangle."
        )
    return "No problems in compile, cook or attributes."
