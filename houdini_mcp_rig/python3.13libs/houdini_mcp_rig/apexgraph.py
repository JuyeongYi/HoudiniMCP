"""Read APEX rig graphs, write them as APEX script, and get compile errors back.

Since Houdini 20, the center of rigging is the APEX graph. **None of the five
existing MCP implementations surveyed touches apex** - they all stop at placing
KineFX SOP nodes. This module is what sets this pack apart.

Two things confirmed by measurement are the premises here.

1. **An APEX graph is geometry.** One point is one graph node, and the content is in the
   `callback`, `name`, `parms`, `tags` and `properties` point attributes.
   `apex.Graph().loadFromGeometry(geo)` reads it into an object.
2. **A graph can be turned back into code.** `apex.graphscript.GraphDecompiler`
   decompiles a graph into APEX script text. A model reads this much better than a
   node-by-node, wire-by-wire listing - this is `apex_rig_script`.

3. **The APEX Script SOP (`apex::script`) compiles code into a graph.** Output 1
   ("Apex Script Graph") is the compiled graph, and syntax errors come out as node
   errors. `apex_script_apply` closes the write -> cook -> collect-errors loop.

`apex.callbackRegistry()` can query callbacks and subgraphs (rig components) down to
signatures and parameter defaults. The count changes between versions, so it is not
written here - see total_registered of apex_callbacks. `findMatchingNames` also
returns subgraph names (measured), so split them by kind.
"""

from __future__ import annotations

import re
from typing import Any, Literal

import apex
import apex.graphscript
import hou

from houdini_mcp import tool, undoable

from ._common import (
    build,
    geometry_at,
    geometry_of,
    node_brief,
    require_comment,
    require_sop,
    set_comment,
)

GRAPH_ATTRIBS = ("callback", "name", "parms")
"""Point attributes that identify an APEX graph geometry. All three must be present."""

MAX_NODES = 200
"""Upper limit on graph nodes returned at once."""

MAX_CALLBACKS = 200
"""Upper limit on callbacks returned at once. The full set is thousands, so it cannot be sent as is."""

SCRIPT_SOP = "apex::script"
"""APEX Script SOP. Output 0 is the execution result, output 1 is the compiled graph (measured)."""

MAX_ERROR_CHARS = 4000

MAX_SCRIPT_CHARS = 60000
"""Upper limit on the decompile result length. For a big rig, narrow it down with a node pattern."""


# --------------------------------------------------------------------------
# Reading the graph
# --------------------------------------------------------------------------


def _load_graph(path: str) -> tuple[hou.SopNode, hou.Geometry, apex.Graph]:
    """Read the geometry a SOP outputs as an APEX graph."""
    node, geo = geometry_at(path)
    missing = [name for name in GRAPH_ATTRIBS if geo.findPointAttrib(name) is None]
    if missing:
        existing = ", ".join(a.name() for a in geo.pointAttribs()) or "(none)"
        raise ValueError(
            f"{path} does not output an APEX graph: it lacks the point attributes "
            f"{', '.join(missing)} that graph geometry carries. Present: {existing}. "
            f"Pass the output of a node such as apex::graph, apex::buildfkgraph or "
            f"apex::autorigcomponent, or build a graph first with build_fk_rig."
        )

    graph = apex.Graph()
    if not graph.loadFromGeometry(geo):
        raise ValueError(
            f"Could not read the geometry of {path} as an APEX graph. The graph is "
            f"corrupt or from an incompatible version. Check upstream errors with node_errors."
        )
    return node, geo, graph


def _jsonify(value: Any) -> Any:
    """Convert an APEX/HOM value so it can go out as JSON.

    Parameters arrive as a mix of `hou.Matrix4`, `hou.Vector3` and `apex.Dict`.
    """
    if isinstance(value, (hou.Matrix4, hou.Matrix3, hou.Matrix2)):
        return [[float(v) for v in row] for row in value.asTupleOfTuples()]
    if isinstance(value, (hou.Vector2, hou.Vector3, hou.Vector4)):
        return [float(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonify(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        return {str(k): _jsonify(v) for k, v in dict(value).items()}
    except (TypeError, ValueError):
        return str(value)


def _node_entry(graph: apex.Graph, node_id: int, with_parms: bool) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": int(node_id),
        "name": graph.nodeName(node_id),
        "callback": graph.callbackName(node_id),
        "path": graph.nodePath(node_id),
        "tags": [str(t) for t in graph.nodeTags(node_id)],
    }
    if with_parms:
        entry["parms"] = _jsonify(graph.getNodeParms(node_id))
        entry["inputs"] = [
            graph.portName(p) for p in graph.getInputPorts(node_id)
        ]
        entry["outputs"] = [
            graph.portName(p) for p in graph.getOutputPorts(node_id)
        ]
    return entry


@tool()
def apex_graph_info(
    path: str,
    nodes: bool = False,
    pattern: str = "*",
    limit: int = 50,
    parms: bool = True,
) -> dict[str, Any]:
    """Summarize an APEX rig graph: node/wire/port counts, callback distribution, errors; optionally list nodes.

    Returns the summary by default, to see what the graph consists of and what is
    wrong. With nodes=True it also lists nodes with callback, tags and parameters
    (filter by name pattern to find a specific joint or control). For the full content
    read it as code with apex_rig_script.

    Args:
        path: SOP node path that outputs the APEX graph.
        nodes: Also return the node list (node_list).
        pattern: With nodes=True, node name pattern (APEX matching syntax), e.g. arm_*, *ik*.
        limit: With nodes=True, max nodes returned. Max 200.
        parms: With nodes=True, also return parameters and port names.
    """
    node, geo, graph = _load_graph(path)
    node_ids = list(graph.allNodes())

    callbacks: dict[str, int] = {}
    for node_id in node_ids:
        name = graph.callbackName(node_id)
        callbacks[name] = callbacks.get(name, 0) + 1

    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "graph_name": graph.name(),
        "stat": {str(k): int(v) for k, v in graph.stat().items()},
        "nodes": len(node_ids),
        "callbacks": dict(sorted(callbacks.items(), key=lambda kv: -kv[1])),
        "graph_inputs": [graph.portName(p) for p in graph.inputPorts()],
        "graph_outputs": [graph.portName(p) for p in graph.outputPorts()],
        "parameters": _jsonify(graph.parameters()),
        "errors": list(graph.errors()),
        "warnings": list(graph.warnings()),
        "node_warnings": list(node.warnings()),
        "geometry_points": int(geo.pointCount()),
    }
    if nodes:
        limit = max(1, min(int(limit), MAX_NODES))
        matched = node_ids if pattern in ("", "*") else list(graph.matchNodes(pattern))
        result.update(
            {
                "pattern": pattern,
                "matched": len(matched),
                "returned": min(len(matched), limit),
                "truncated": len(matched) > limit,
                "node_list": [_node_entry(graph, i, parms) for i in matched[:limit]],
            }
        )
    return result


@tool()
def apex_rig_script(path: str) -> dict[str, Any]:
    """Decompile an APEX graph into APEX script code.

    The best way to read a rig graph: a node list does not reveal what the rig does,
    but code shows how joints connect and which callbacks are called with which values.
    Edit the code and recompile it with apex_script_apply. Output is truncated at
    60000 characters; narrow big rigs with apex_graph_info(nodes=True, pattern=...).

        root_xform, root_localxform = TransformObject(restlocal=Matrix4(...), __name='root')
        mid_xform, mid_localxform = TransformObject(parent=root_xform, ...)

    Args:
        path: SOP node path that outputs the APEX graph.
    """
    node, geo, graph = _load_graph(path)
    try:
        decompiler = apex.graphscript.GraphDecompiler(geo=geo)
        code = decompiler.generateCode()
    except Exception as exc:  # the decompiler raises all sorts of exceptions
        raise ValueError(
            f"Could not decompile the graph of {path}: {type(exc).__name__}: {exc} "
            f"List the nodes directly with apex_graph_info(nodes=True) instead."
        ) from exc

    text = code if isinstance(code, str) else str(code)
    truncated = len(text) > MAX_SCRIPT_CHARS
    return {
        "path": node.path(),
        "comment": node.comment(),
        "graph_name": graph.name(),
        "nodes": len(list(graph.allNodes())),
        "characters": len(text),
        "truncated": truncated,
        "script": text[:MAX_SCRIPT_CHARS],
        "errors": list(graph.errors()),
    }


# --------------------------------------------------------------------------
# Callback registry
# --------------------------------------------------------------------------


@tool()
def apex_callbacks(
    pattern: str = "*",
    limit: int = 50,
    include_hidden: bool = False,
    kind: Literal["callback", "subgraph"] = "callback",
) -> dict[str, Any]:
    """Search the APEX callback/subgraph registry: the operations usable in a rig graph.

    Find a name by pattern first, then read its signature with apex_callback_info.
    kind="subgraph" lists subgraphs such as rig components (component::FKIK,
    component::FBIK). Registered counts are in total_registered / total_subgraphs.

    Args:
        pattern: Name pattern, e.g. *ik*, fbik::*, Transform*, component::*.
        limit: Max entries returned. Max 200.
        include_hidden: Include internal hidden callbacks. Only for kind="callback".
        kind: "callback" (callback operations) or "subgraph" (subgraphs / rig components).
    """
    if kind not in ("callback", "subgraph"):
        raise ValueError(f"kind must be 'callback' or 'subgraph': {kind!r}")
    registry = apex.callbackRegistry()
    limit = max(1, min(int(limit), MAX_CALLBACKS))
    subgraphs = {str(n) for n in registry.subGraphNames()}

    # findMatchingNames also returns subgraph names (measured). Split them by kind.
    names = [str(n) for n in registry.findMatchingNames(pattern)]
    if kind == "subgraph":
        names = [n for n in names if n in subgraphs]
    else:
        names = [n for n in names if n not in subgraphs]
        if not include_hidden:
            names = [n for n in names if not registry.getIsHidden(n)]

    return {
        "pattern": pattern,
        "kind": kind,
        "total_registered": len(registry.callbackDefinitions()),
        "total_subgraphs": len(subgraphs),
        "matched": len(names),
        "returned": min(len(names), limit),
        "truncated": len(names) > limit,
        "callbacks": [_registry_entry(registry, name, kind) for name in names[:limit]],
    }


def _registry_entry(registry: Any, name: str, kind: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name}
    if kind == "subgraph":
        return entry
    entry["hidden"] = bool(registry.getIsHidden(name))
    entry["min_version"] = registry.getMinProductVersion(name) or None
    return entry


@tool()
def apex_callback_info(name: str) -> dict[str, Any]:
    """Signature of one APEX callback or subgraph: input/output names and types, parameter defaults.

    A `*` prefix on a port name marks an in-place argument (the same value is both
    input and output).

    Args:
        name: Callback or subgraph name, exactly as found with apex_callbacks.
    """
    registry = apex.callbackRegistry()
    is_subgraph = name in {str(n) for n in registry.subGraphNames()}
    if not is_subgraph and name not in set(registry.callbackDefinitions()):
        close = [str(n) for n in registry.findMatchingNames(f"*{name}*")][:10]
        hint = ", ".join(close) if close else "(no similar names)"
        raise ValueError(
            f"{name!r} is not a registered APEX callback or subgraph. Similar names: {hint}. "
            f"Search by pattern with apex_callbacks first."
        )

    signature = registry.getSignature(name)
    result: dict[str, Any] = {
        "name": name,
        "kind": "subgraph" if is_subgraph else "callback",
        "inputs": [_parm_entry(p) for p in signature.inputs()],
        "outputs": [_parm_entry(p) for p in signature.outputs()],
    }
    for key, call in (
        ("hidden", lambda: bool(registry.getIsHidden(name))),
        ("min_version", lambda: registry.getMinProductVersion(name) or None),
        ("overloads", lambda: [str(n) for n in registry.getNamesInPrecedenceOrder(name)]),
        ("parm_defaults", lambda: _jsonify(registry.getParmDefaults(name))),
    ):
        try:
            result[key] = call()
        except Exception:  # subgraphs may not accept some queries
            result[key] = None
    return result


def _parm_entry(parm: apex.Parm) -> dict[str, Any]:
    """Unpack an `apex.Parm` into name and type.

    A leading `*` on the name marks an in-place argument - the same value is both
    input and output. When wiring a rig graph, no separate port is made for it.
    """
    entry: dict[str, Any] = {
        "name": str(parm.name),
        "type": str(parm.type_name) or None,
    }
    try:
        entry["in_place"] = bool(parm.isInplace())
    except Exception:  # older-version signatures may not have it
        pass
    return entry


# --------------------------------------------------------------------------
# Building the graph
# --------------------------------------------------------------------------


@tool()
@undoable("Build FK rig graph")
def build_fk_rig(skeleton: str, comment: str, name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Build an APEX FK rig graph from a skeleton (wraps `apex::buildfkgraph`).

    `apex::buildfkgraph` places a `TransformObject` callback node per joint and links
    them parent to child, the starting point of an APEX rig. Read the result with
    apex_rig_script and recompile edited code with apex_script_apply. An empty
    `apex::graph` node is also created as the base graph (input 0; input 1 is the
    skeleton).

    Args:
        skeleton: SOP path of the skeleton; needs a transform attribute (from
            create_skeleton or a node downstream of kinefx::rigdoctor).
        comment: What this rig is, in English. E.g. "FK rig for test tube character".
        name: Node name. Houdini picks one if omitted.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Node info plus base_graph, graph node count, callbacks used and graph errors.
    """
    require_comment(comment)
    skeleton_node = require_sop(skeleton)
    geometry_of(skeleton_node)

    base = skeleton_node.parent().createNode(
        "apex::graph", node_name=f"{name}_base" if name else "rig_graph_base"
    )
    base.setComment(f"{comment.strip()} (empty base graph)")
    base.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    node = build(
        base,
        "apex::buildfkgraph",
        comment,
        name=name,
        extra_inputs=(skeleton_node,),
        display=display,
    )

    geo = geometry_of(node)
    graph = apex.Graph()
    if not graph.loadFromGeometry(geo):
        raise ValueError(
            f"{node.path()} did not output an APEX graph. Check with skeleton_info that "
            f"the skeleton has a transform attribute; kinefx::rigdoctor needs "
            f"Initialize Transforms on."
        )

    node_ids = list(graph.allNodes())
    return {
        **node_brief(node),
        "base_graph": base.path(),
        "skeleton": skeleton_node.path(),
        "graph_nodes": len(node_ids),
        "stat": {str(k): int(v) for k, v in graph.stat().items()},
        "callbacks": sorted({graph.callbackName(i) for i in node_ids}),
        "errors": list(graph.errors()),
    }


# --------------------------------------------------------------------------
# Writing APEX script
# --------------------------------------------------------------------------


@tool()
@undoable("Apply APEX script")
def apex_script_apply(
    path: str, code: str, comment: str, name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Write code into an APEX Script SOP, compile it, and return errors and the resulting graph.

    Closes the decompile -> edit -> recompile loop started by apex_rig_script. Syntax
    and graph errors come back with line numbers; fix and call again.

    APEX script is Python syntax; callbacks are called like functions:
        a = Value_Float(1.0)
        b = a + 2.0
    Find usable callbacks and subgraphs with apex_callbacks / apex_callback_info.

    Args:
        path: An existing apex::script SOP has its code replaced. Any other SOP gets a
            new apex::script wired to input 0 after it. A geo network gets one with no input.
        code: The whole APEX script, replacing any existing code.
        comment: What this script does, in English. E.g. "Add IK solver to arm chain".
        name: Node name when creating a new one; name it by role.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Node info plus created, ok, errors, error_lines (1-based lines within code),
        and on success graph stats (node count, callbacks, errors, warnings).
    """
    require_comment(comment)
    target = hou.node(path)
    if target is None:
        raise ValueError(
            f"No such node: {path}. Pass an apex::script SOP, another SOP, or a geo "
            f"network path."
        )

    created = False
    if target.type().name() == SCRIPT_SOP:
        node = target
        set_comment(node, comment)
    elif isinstance(target, hou.SopNode):
        node = build(target, SCRIPT_SOP, comment, name=name, display=display)
        created = True
    elif target.childTypeCategory() == hou.sopNodeTypeCategory():
        node = target.createNode(SCRIPT_SOP, node_name=name)
        set_comment(node, comment)
        try:
            node.moveToGoodPosition()
        except hou.Error:
            pass
        created = True
    else:
        raise ValueError(
            f"{path} is neither a SOP nor a geo network. Say where to put apex::script, "
            f"e.g. /obj/character or /obj/character/rig_skeleton"
        )

    node.parm("snippet").set(code)
    try:
        node.cook(force=True)
    except hou.Error:
        pass  # Errors are read from the node and graph below.

    errors = [_clip(e) for e in node.errors()]
    result: dict[str, Any] = {
        **node_brief(node),
        "created": created,
        "ok": not errors,
        "errors": errors,
        "error_lines": _error_lines(errors, _header_lines(node)),
        "lines": code.count("\n") + 1,
    }

    graph_geo = node.geometry(1) if not errors else None
    if graph_geo is not None and graph_geo.pointCount():
        graph = apex.Graph()
        if graph.loadFromGeometry(graph_geo):
            node_ids = list(graph.allNodes())
            callbacks: dict[str, int] = {}
            for node_id in node_ids:
                callback = graph.callbackName(node_id)
                callbacks[callback] = callbacks.get(callback, 0) + 1
            result["graph"] = {
                "nodes": len(node_ids),
                "callbacks": dict(sorted(callbacks.items(), key=lambda kv: -kv[1])[:30]),
                "errors": list(graph.errors()),
                "warnings": list(graph.warnings()),
            }
            result["ok"] = not graph.errors()
    invoked = node.geometry(0) if not errors else None
    result["invoked_points"] = int(invoked.pointCount()) if invoked is not None else 0
    return result


def _clip(text: str) -> str:
    return text if len(text) <= MAX_ERROR_CHARS else text[:MAX_ERROR_CHARS] + " ..."


_ERROR_LINE = re.compile(r'File "<unknown>", line (\d+)')


def _header_lines(node: hou.Node) -> int:
    """Number of header lines prepended to the snippet. With the header on, error line numbers shift by that much (measured)."""
    use = node.parm("useheader")
    header = node.parm("header")
    if use is None or header is None or not use.eval():
        return 0
    return len(header.eval().splitlines())


def _error_lines(errors: list[str], offset: int) -> list[int]:
    """Extract the script line number from an error message and return it relative to code (1-based).

    The number in the Python traceback's File "<unknown>", line N counts the header too, so subtract it.
    """
    lines: list[int] = []
    for text in errors:
        for match in _ERROR_LINE.finditer(text):
            number = int(match.group(1)) - offset
            if number >= 1 and number not in lines:
                lines.append(number)
    return lines
