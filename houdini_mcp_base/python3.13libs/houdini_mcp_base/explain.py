"""Explain one node in a single call: type, comment, changed parameters, connections, errors, cook and geometry.

Understanding one node used to take five questions - `node_info` for the type and
connections, `list_parms` for changed values, `node_type_info` for what node this is,
`node_errors` for why nothing comes out, `geometry_stats` for how much result came out.
The more round trips, the more the model misses.

`explain_node` gathers those five in one call. **It creates no new information** -
it reads the same things the existing tools read, merged into a single call. If you need a
particular item in detail, call the dedicated tool then.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from . import helpdocs
from ._common import messages as _messages
from .context import _references

MAX_PARMS = 60
"""Upper limit on non-default parameters shown. Beyond this, defer to list_parms."""

MAX_HELP = 700
"""How many characters of type help to include. Enough to tell what the node is."""


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. Check the path with list_children or find_nodes first."
        )
    return node


def _purpose(node: hou.Node, max_help: int) -> dict[str, Any]:
    """What node this is. Type label plus help summary, tags and input descriptions.

    Compiled built-ins have empty built-in help (measured). Read it from nodes.zip of the install
    (helpdocs). If that is missing too, at least give the doc URL - saying only "none" leaves nothing to do next.
    """
    node_type = node.type()
    out: dict[str, Any] = {"label": node_type.description()}
    if node_type.deprecated():
        out["deprecated"] = True
    doc = helpdocs.node_help(node_type)
    if doc is not None:
        summary = doc["summary"][:max_help]
        if summary:
            out["summary"] = summary
        if doc["tags"]:
            out["tags"] = doc["tags"]
        if doc["inputs"]:
            out["inputs"] = [{"label": i["label"], "help": i["help"][:200]} for i in doc["inputs"]][:8]
        out["help_source"] = doc["source"]
        out["help_more"] = (
            f"For parameter descriptions use node_type_info(category={node_type.category().name()!r}, "
            f"type_name={node_type.name()!r}, include_help='parms')."
        )
    else:
        try:
            url = node_type.defaultHelpUrl() or ""
        except hou.OperationFailed:
            url = ""
        if url:
            out["help_url"] = url
    return out


def _changed_parms(node: hou.Node) -> dict[str, Any]:
    """Only parameters that deviate from the default.

    Each node has hundreds of parameters. Giving all of them is unreadable, and giving none
    leaves what this node does unknown. What was touched is exactly what this node does.
    """
    changed: list[dict[str, Any]] = []
    for parm in node.parms():
        expression = None
        try:
            expression = parm.expression()
        except hou.OperationFailed:
            pass
        # If an expression is attached, it counts as touched even when the value equals the default.
        if parm.isAtDefault() and not expression:
            continue
        entry: dict[str, Any] = {
            "name": parm.name(),
            "label": parm.parmTemplate().label(),
            "value": parm.eval(),
        }
        if expression:
            entry["expression"] = expression
        if parm.isLocked():
            entry["locked"] = True
        keys = len(parm.keyframes())
        if keys:
            entry["keyframes"] = keys
        changed.append(entry)

    out: dict[str, Any] = {"count": len(changed), "parms": changed[:MAX_PARMS]}
    if len(changed) > MAX_PARMS:
        out["truncated"] = (
            f"Showing {MAX_PARMS} of {len(changed)}. "
            f"See the rest with list_parms(changed_only=True)."
        )
    return out


def _connections(node: hou.Node) -> dict[str, Any]:
    """Input/output connections. If input labels exist, also say which number is what."""
    try:
        labels = list(node.inputLabels())
    except hou.OperationFailed:
        labels = []

    inputs: list[dict[str, Any]] = []
    for index, source in enumerate(node.inputs()):
        entry: dict[str, Any] = {
            "index": index,
            "from": source.path() if source else None,
        }
        if index < len(labels) and labels[index]:
            entry["label"] = labels[index]
        if source is not None:
            entry["type"] = source.type().name()
            entry["comment"] = source.comment()
        inputs.append(entry)

    outputs = []
    for connection in node.outputConnections():
        target = connection.outputItem()
        outputs.append(
            {
                "to": target.path(),
                "to_input": connection.inputIndex(),
                "comment": target.comment(),
            }
        )
    return {"inputs": inputs, "outputs": outputs}


def _cook(node: hou.Node) -> dict[str, Any]:
    """Cook state. Contains only measured values - anything absent is not put in.

    Note: the elapsed time is `lastCookTime()`, not `cookTime()`.
    `cookTime` does not exist in this version of HOM (confirmed by measurement).
    """
    out: dict[str, Any] = {}
    for key, attr in (
        ("count", "cookCount"),
        ("last_seconds", "lastCookTime"),
        ("needs_cook", "needsToCook"),
        ("time_dependent", "isTimeDependent"),
    ):
        method = getattr(node, attr, None)
        if method is None:
            continue
        try:
            out[key] = method()
        except hou.OperationFailed:
            pass
    return out


def _flags(node: hou.Node) -> dict[str, bool]:
    """Only the flags that are on. A list where everything is False gets in the way of reading."""
    out: dict[str, bool] = {}
    for name, getter in (
        ("display", "isDisplayFlagSet"),
        ("render", "isRenderFlagSet"),
        ("bypass", "isBypassed"),
        ("template", "isTemplateFlagSet"),
        ("hard_locked", "isHardLocked"),
        ("soft_locked", "isSoftLocked"),
    ):
        method = getattr(node, getter, None)
        if method is None:
            continue
        try:
            if method():
                out[name] = True
        except hou.OperationFailed:
            pass
    return out


def _geometry(node: hou.Node) -> dict[str, Any] | None:
    """Result geometry stats. None for a node with no geometry."""
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        geo = getter()
    except hou.OperationFailed as exc:
        # If the cook fails, geometry cannot be read. That fact itself is information.
        return {"unavailable": str(exc).splitlines()[0][:300]}
    if geo is None:
        return None

    size = geo.boundingBox().sizevec()
    groups = [g.name() for g in geo.primGroups()] + [g.name() for g in geo.pointGroups()]
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "point_attribs": [a.name() for a in geo.pointAttribs()],
        "prim_attribs": [a.name() for a in geo.primAttribs()],
        "detail_attribs": [a.name() for a in geo.globalAttribs()],
        "groups": groups,
        "bbox_size": [size[0], size[1], size[2]],
    }


@tool()
def explain_node(path: str, max_help_chars: int = MAX_HELP) -> dict[str, Any]:
    """Explain one node comprehensively. Call this first when you need to understand a node.

    Returns in one call:

      - What it is: type, label, built-in help
      - Why it exists: comment
      - What it does: **only parameters that differ from default** (what was touched is what it does)
      - What it connects to: input/output wires and indirect references (Object Merge, parameter expressions)
      - Whether it works: errors and warnings, cook count and time
      - How much it produces: point/primitive counts, attributes, bounding box

    For more detail call the dedicated tools: all parameters `list_parms`, parameter
    descriptions `node_type_info(include_help="parms")`, attribute values `attribute_values`.

    Does not change the scene, but reading geometry may cook a node that was not cooked yet.

    Args:
        path: Node path, e.g. /obj/castle/wall_body.
        max_help_chars: Max characters of the type help summary.
    """
    node = _require(path)
    parent = node.parent()

    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "category": node.type().category().name(),
        "comment": node.comment(),
        "parent": parent.path() if parent is not None else None,
        "purpose": _purpose(node, max(1, max_help_chars)),
        "changed_parms": _changed_parms(node),
        "connections": _connections(node),
    }

    if not node.comment().strip():
        result["comment_missing"] = (
            "No comment, so it is unclear why this node exists. "
            "Add one with set_comment."
        )

    # References made by parameters/expressions rather than input connections. Why that result appears is here.
    indirect = [ref for ref in _references(node) if ref["kind"] != "input"]
    if indirect:
        result["indirect_references"] = indirect

    flags = _flags(node)
    if flags:
        result["flags"] = flags

    children = node.children()
    if children:
        result["children"] = {
            "count": len(children),
            "display": next(
                (
                    child.path()
                    for child in children
                    if getattr(child, "isDisplayFlagSet", lambda: False)()
                ),
                None,
            ),
        }

    messages = _messages(node)
    result["problems"] = messages or None

    cook = _cook(node)
    if cook:
        result["cook"] = cook

    geometry = _geometry(node)
    if geometry is not None:
        result["geometry"] = geometry

    return result
