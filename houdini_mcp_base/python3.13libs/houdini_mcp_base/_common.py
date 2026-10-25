"""Helpers shared by the base modules. Has no tools, so it is not listed in TOOL_MODULES.

The `_require` / `_walk` / `_messages` that each module kept separately were gathered here
(a smell: the same logic in three or more places). Other packs do not import this module -
packs are independent of each other and copy it into their own pack if needed.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from typing import Any, Iterable, Iterator

import hou

MAX_TEXT = 1200
"""How many characters of an error or warning line to include."""


# --------------------------------------------------------------------------
# Finding nodes
# --------------------------------------------------------------------------


def require(path: str, hint: str = "Check the path with list_children or find_nodes first.") -> hou.Node:
    """Find a node by path. If absent, fail while saying what to do."""
    node = hou.node(path) if path else None
    if node is None:
        raise ValueError(f"No such node: {path}. {hint}")
    return node


def walk(root: hou.Node, depth: int, limit: int) -> Iterator[tuple[hou.Node, int]]:
    """Scan nodes under root breadth-first with depth and count limits."""
    stack: list[tuple[hou.Node, int]] = [(child, 1) for child in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node, level
        seen += 1
        if seen >= limit:
            return
        if level < depth:
            stack.extend((child, level + 1) for child in node.children())


def suggest(word: str, candidates: Iterable[str], count: int = 5) -> list[str]:
    """Similar-name candidates. Looks at close spellings and partial matches together."""
    pool = sorted(set(candidates))
    lowered = word.lower()
    close = difflib.get_close_matches(word, pool, n=count, cutoff=0.6)
    for name in pool:
        if len(close) >= count:
            break
        if lowered and lowered in name.lower() and name not in close:
            close.append(name)
    return close[:count]


# --------------------------------------------------------------------------
# Comments
# --------------------------------------------------------------------------


def require_comment(comment: str | None, what: str = "this node") -> str:
    if not comment or not comment.strip():
        raise ValueError(
            f"comment is empty. Write in English why {what} exists."
        )
    return comment.strip()


def set_comment(node: hou.Node, comment: str) -> None:
    """Attach a comment and make it show in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


# --------------------------------------------------------------------------
# Flags and messages
# --------------------------------------------------------------------------

FLAG_GETTERS = (
    ("display", "isDisplayFlagSet"),
    ("render", "isRenderFlagSet"),
    ("bypass", "isBypassed"),
    ("template", "isTemplateFlagSet"),
    ("hard_locked", "isHardLocked"),
    ("soft_locked", "isSoftLocked"),
)


def node_flags(node: hou.Node) -> dict[str, bool]:
    """Flags on the node and their values. Differs per context, so absent ones are left out."""
    flags: dict[str, bool] = {}
    for name, getter in FLAG_GETTERS:
        method = getattr(node, getter, None)
        if method is None:
            continue
        try:
            flags[name] = bool(method())
        except hou.OperationFailed:
            continue
    return flags


def messages(node: hou.Node) -> dict[str, Any]:
    """Errors and warnings attached to the node. May be empty for a node that has not cooked."""
    out: dict[str, Any] = {}
    for kind in ("errors", "warnings"):
        method = getattr(node, kind, None)
        if method is None:
            continue
        try:
            items = [t.strip() for t in method() if t and t.strip()]
        except hou.OperationFailed:
            items = []
        if items:
            out[kind] = [t[:MAX_TEXT] for t in items[:5]]
    return out


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------


def resolve_geometry(
    path: str, output: int = 0, frame: float | None = None
) -> tuple[hou.Node, hou.Geometry]:
    """Get the geometry to read from a path. (node that supplied the geometry, geometry).

    Accepts SOP nodes (including SOP-level solvers and DOP Import). Given an OBJ node, it reads
    the display SOP inside it - passing `/obj/geo1` is the most common case.
    Geometry of DOP objects is not read here (use the query tools of houdini_mcp_dop).

    With frame given, that frame is cooked with `geometryAtFrame` and read. The user's
    current frame is not changed.

    Some nodes have several outputs - for the RBD Bullet Solver, output 1 is the constraints; for Voronoi
    Fracture, output 1 is the constraint geometry. Choose with output.
    """
    node = require(path)
    source = node
    if getattr(node, "geometry", None) is None:
        display = getattr(node, "displayNode", None)
        shown = display() if display is not None else None
        if shown is None or getattr(shown, "geometry", None) is None:
            category = node.type().category().name()
            where = (
                " For DOP objects use the dop package inspection tools or a DOP Import SOP."
                if category == "Dop"
                else ""
            )
            raise ValueError(
                f"{path} has no geometry (it is a {category} node). "
                f"Pass a SOP node or an OBJ node that has a display SOP.{where}"
            )
        source = shown

    if output:
        labels = list(source.outputLabels()) if hasattr(source, "outputLabels") else []
        if output < 0 or (labels and output >= len(labels)):
            listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels)) or "none"
            raise ValueError(f"{source.path()} has no output {output}. Output ports: {listed}")

    try:
        if frame is not None:
            geo = source.geometryAtFrame(float(frame), output)
        else:
            geo = source.geometry(output) if output else source.geometry()
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not read geometry of {source.path()} ({exc}). Check the cook errors "
            f"with node_errors."
        ) from exc
    if geo is None:
        raise ValueError(
            f"Could not read geometry of {source.path()}. The node may not be cooked. "
            f"Cook it first with cook_node."
        )
    return source, geo


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """Bounding box in a JSON-serializable shape. An empty list for empty geometry."""
    if not bbox.isValid():
        return {"min": [], "max": [], "size": [], "center": []}
    minvec, maxvec = bbox.minvec(), bbox.maxvec()
    size, center = bbox.sizevec(), bbox.center()
    return {
        "min": [minvec[0], minvec[1], minvec[2]],
        "max": [maxvec[0], maxvec[1], maxvec[2]],
        "size": [size[0], size[1], size[2]],
        "center": [center[0], center[1], center[2]],
    }


def geo_summary(geo: hou.Geometry) -> dict[str, Any]:
    """Element counts and bounding box. Counts come from C++ counters to avoid a point loop."""
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "bbox": bbox_dict(geo.boundingBox()),
    }


def jsonable(value: Any) -> Any:
    """hou values (Vector, Matrix, Ramp, etc.) in a JSON-serializable shape."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, hou.Ramp):
        return ramp_keys(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, hou.Node):
        return value.path()
    try:
        return [jsonable(item) for item in value]
    except TypeError:
        return str(value)


def ramp_keys(ramp: hou.Ramp) -> dict[str, Any]:
    """Ramp value as a key list. In a shape that can be passed straight back to set_ramp."""
    bases = [str(b).rsplit(".", 1)[-1].lower() for b in ramp.basis()]
    keys = []
    for pos, value, interp in zip(ramp.keys(), ramp.values(), bases):
        keys.append({
            "pos": float(pos),
            "value": list(value) if isinstance(value, (tuple, list)) else float(value),
            "interp": interp,
        })
    return {"is_color": bool(ramp.isColor()), "keys": keys}


# --------------------------------------------------------------------------
# Network boxes and sticky notes - explanations people leave on the graph
# --------------------------------------------------------------------------

NOTE_PREVIEW = 400
"""How many characters of note text the read tools include."""


def item_rect(item: Any) -> tuple[float, float, float, float]:
    """(x0, y0, x1, y1) of a network item (node, note, box). position() is the lower left (measured in 22.0)."""
    position, size = item.position(), item.size()
    return position[0], position[1], position[0] + size[0], position[1] + size[1]


def _nearest_node(network: hou.Node, item: Any) -> str | None:
    """Name of the node nearest to item. Lets one guess what the note is talking about."""
    x0, y0, x1, y1 = item_rect(item)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    best: tuple[float, str] | None = None
    for child in network.children():
        a0, b0, a1, b1 = item_rect(child)
        distance = ((a0 + a1) / 2 - cx) ** 2 + ((b0 + b1) / 2 - cy) ** 2
        if best is None or distance < best[0]:
            best = (distance, child.name())
    return best[1] if best else None


def network_annotations(network: hou.Node) -> dict[str, list[dict[str, Any]]]:
    """Boxes and notes of one network. An empty dict if none - so empty lists are not put in the result."""
    out: dict[str, list[dict[str, Any]]] = {}
    try:
        boxes, notes = network.networkBoxes(), network.stickyNotes()
    except (AttributeError, hou.OperationFailed):
        return out
    if boxes:
        out["network_boxes"] = []
        for box in boxes:
            entry: dict[str, Any] = {
                "network": network.path(),
                "name": box.name(),
                "title": box.comment(),
                "items": [item.name() for item in box.items()],
            }
            if box.isMinimized():
                entry["minimized"] = True
            out["network_boxes"].append(entry)
    if notes:
        out["sticky_notes"] = []
        for note in notes:
            text = note.text()
            entry = {"network": network.path(), "name": note.name(), "text": text[:NOTE_PREVIEW]}
            if len(text) > NOTE_PREVIEW:
                entry["truncated"] = True
            near = _nearest_node(network, note)
            if near:
                entry["near"] = near
            holder = note.parentNetworkBox()
            if holder is not None:
                entry["in_box"] = holder.name()
            out["sticky_notes"].append(entry)
    return out


# --------------------------------------------------------------------------
# Attribute type info
# --------------------------------------------------------------------------

_TYPEINFO_FROM_HOM = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""Tokens HOM returns that differ from VEX names. The rest (point, vector, normal ...) are the same (measured)."""


def typeinfo(attrib: hou.Attrib) -> str:
    """Return the type info of an attribute in VEX vocabulary (none, point, vector, normal, color ...).

    This reads metadata, so it is done with HOM. Setting is done with nodes (attribcreate, wrangle's
    setattribtypeinfo). If empty (nothing set, or none), "none".
    """
    try:
        raw = attrib.options().get("type", "")
    except hou.Error:
        raw = ""
    return _TYPEINFO_FROM_HOM.get(raw, raw) or "none"
