"""Helpers shared by the whole pack. No tools here.

Four groups of helpers.

1. **Node resolution and snapshots** - take a SOP path, fetch the geometry, and record point/prim counts and
   the bounding box.
2. **Assembly and report** - create and wire a node next to the input SOP (`build`), cook, and produce a
   before/after comparison (`report`). Every manipulation tool of this pack returns its result via report.
3. **Failure rollback** - when a tool fails, `rollback_on_error` deletes the nodes that call created and
   restores the display/render flags to the original node. If half-built nodes were left behind, duplicate
   nodes would pile up each time the model fixes the call and retries.
4. **Attribute lookup and bulk reads** - look up by owner (point/prim/vertex/detail), receive bytes through the
   `*AsString` accessors and load them into numpy. No Python per-point loops.

The parameter helpers (set_parms/set_menu) resemble base's but are copied here.
Packs do not import each other (code duplication is allowed).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import functools
import inspect
from typing import Any, Callable, Sequence, TypeVar

import hou
import numpy

Vec3 = Sequence[float]

F = TypeVar("F", bound=Callable[..., Any])

# Bulk accessor labels. owner name -> (float bytes, int bytes)
_BULK = {
    "point": ("pointFloatAttribValuesAsString", "pointIntAttribValuesAsString"),
    "prim": ("primFloatAttribValuesAsString", "primIntAttribValuesAsString"),
    "vertex": ("vertexFloatAttribValuesAsString", "vertexIntAttribValuesAsString"),
}

OWNERS = tuple(_BULK) + ("detail",)

# owner name -> (attribute lookup, attribute list). detail is global in HOM.
_ATTRIB_ACCESS = {
    "point": ("findPointAttrib", "pointAttribs"),
    "prim": ("findPrimAttrib", "primAttribs"),
    "vertex": ("findVertexAttrib", "vertexAttribs"),
    "detail": ("findGlobalAttrib", "globalAttribs"),
}


# --------------------------------------------------------------------------
# Node resolution and snapshots
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """Get a SOP node. Otherwise fail and say what to pass instead."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network first with list_children."
        )
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass a SOP path, e.g. /obj/castle/wall_body"
        )
    return node


def geometry_of(node: hou.SopNode) -> hou.Geometry:
    """Cook a SOP and fetch its geometry. A cook failure passes the node error through as is."""
    try:
        node.cook()
    except hou.Error as exc:
        raise ValueError(_cook_failure(node, exc)) from exc

    geo = node.geometry()
    if geo is None:
        raise ValueError(
            f"Could not read geometry from {node.path()}. "
            f"{_errors_text(node) or 'Check that its inputs are connected.'}"
        )
    return geo


def geometry_at(path: str) -> tuple[hou.SopNode, hou.Geometry]:
    """Get the node and its geometry together from one path."""
    node = require_sop(path)
    return node, geometry_of(node)


def _cook_failure(node: hou.SopNode, exc: Exception) -> str:
    detail = _errors_text(node) or str(exc)
    return (
        f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
        f"Fix its parameters and input connections, then call again."
    )


def _errors_text(node: hou.SopNode) -> str:
    try:
        return " ".join(node.errors())
    except hou.Error:
        return ""


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """Bounding box in a JSON-serializable shape."""
    if bbox.isValid():
        minvec, maxvec = bbox.minvec(), bbox.maxvec()
        size, center = bbox.sizevec(), bbox.center()
        return {
            "min": [minvec[0], minvec[1], minvec[2]],
            "max": [maxvec[0], maxvec[1], maxvec[2]],
            "size": [size[0], size[1], size[2]],
            "center": [center[0], center[1], center[2]],
        }
    return {"min": [], "max": [], "size": [], "center": []}


def snapshot(geo: hou.Geometry) -> dict[str, Any]:
    """Summary used for before/after comparison. Counts come from bulk counters to avoid point loops."""
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "prim_types": prim_type_counts(geo),
        "bbox": bbox_dict(geo.boundingBox()),
    }


def prim_type_counts(geo: hou.Geometry) -> dict[str, int]:
    """Count per primitive type. Walks hou.primType and counts with countPrimType.

    Counting with `for prim in geo.prims()` runs a Python loop over 100k prims.
    countPrimType counts on the C++ side.
    """
    counts: dict[str, int] = {}
    for name in dir(hou.primType):
        if name.startswith("_") or name == "thisown":
            continue
        value = getattr(hou.primType, name)
        try:
            n = geo.countPrimType(value)
        except (hou.Error, TypeError):
            continue
        if n:
            counts[name] = n
    return counts


# --------------------------------------------------------------------------
# Assembly and report
# --------------------------------------------------------------------------


def build(
    source: hou.SopNode,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    display: bool = False,
) -> hou.SopNode:
    """Create a node next to the input SOP and wire it.

    Sets a comment and shows it in the network view. The display/render flags move to the new node only when
    display=True - by default the currently visible node is left alone (so that a flag the user set at the
    end of a merge is not taken away on every tool call).

    If the name already exists Houdini appends a number (measured in 22.0: dup -> dup1).
    """
    require_comment(comment)

    parent = source.parent()
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with node_type_info that the type exists in that network. ({exc})"
        ) from exc

    node.setFirstInput(source)
    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # Placement has no effect on the result. Even if it fails, do not fail the tool.
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return node


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. State in English what this node is for, "
            'concretely, e.g. "Bevel wall top edges, 0.05 offset".'
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """Set a comment and show it in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """Skip values that are None. Vectors are set through parmTuple.

    If a scalar is given for a vector parameter, or the count is wrong, tell the component names.
    """
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"List its parameter names with list_parms."
            )
        components = [p.name() for p in tuple_parm]
        if not isinstance(value, (list, tuple)) or len(value) != len(components):
            raise ValueError(
                f"{name!r} is a vector parameter with {len(components)} values. "
                f"Pass a list, or set its components instead: {', '.join(components)}"
            )
        tuple_parm.set(tuple(value))


def set_menu(node: hou.Node, parm_name: str, token: str) -> None:
    """Set a menu parameter by token. On a wrong value, tell the usable values.

    Not every parameter with a menu accepts tokens. `hou.MenuParmTemplate`
    does, but a `hou.IntParmTemplate` with a menu (as the method of the Normal SOP is)
    accepts only numbers. So on failure it retries with the menu index.
    """
    parm = node.parm(parm_name)
    if parm is None:
        raise ValueError(f"{node.type().name()} has no parameter {parm_name!r}.")
    items = parm.parmTemplate().menuItems()
    usable = [item for item in items if item != "_separator_"]
    if token not in usable:
        raise ValueError(
            f"{token!r} is not valid for {parm_name}. "
            f"Valid values: {', '.join(usable)}"
        )
    try:
        parm.set(token)
    except TypeError:
        parm.set(items.index(token))


def same_network(first: hou.Node, second: hou.Node) -> bool:
    """Whether two nodes are in the same network. Compared by path.

    HOM hands out a new wrapper object every time, even for the same node. Comparing parents with `is` always
    says they differ (`==` is True for the same node - measured in 22.0). A path comparison
    shows the intent most clearly.
    """
    return first.parent().path() == second.parent().path()


def report(
    node: hou.SopNode, before: dict[str, Any], extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Cook the created node and build the before/after comparison result.

    This is what the manipulation tools return instead of `{"ok": true}`. The model must be able to
    look at the result and decide what to do next.
    """
    geo = geometry_of(node)
    after = snapshot(geo)
    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "before": before,
        "after": after,
        "delta": {
            key: after[key] - before[key] for key in ("points", "prims", "vertices")
        },
        "warnings": list(node.warnings()),
    }
    if extra:
        result.update(extra)
    return result


# --------------------------------------------------------------------------
# Failure rollback
# --------------------------------------------------------------------------


def rollback_on_error(arg: str) -> Callable[[F], F]:
    """When a tool fails, delete the nodes that call created and restore the flags.

    `@undoable` does not undo when an exception is raised. So if copy_to_points is given a wrong
    token, a node that took the display flag is left behind, and when the model fixes the call and retries,
    duplicate nodes pile up. This prevents that.

    It only deletes nodes and restores flags. If the tool changed the connections of other nodes (inserting
    below, etc.), the tool itself must restore those connections before re-raising the exception.

        @tool()
        @undoable("Copy to points")
        @rollback_on_error("source")
        def copy_to_points(source: str, ...):

    Args:
        arg: Name of the argument that tells the network. For a SOP path, its parent is used; for the path of a
            network containing SOPs, the network itself is used.
    """

    def decorate(fn: F) -> F:
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                bound = signature.bind_partial(*args, **kwargs)
            except TypeError:
                return fn(*args, **kwargs)
            network = _network_of(bound.arguments.get(arg))
            if network is None:
                return fn(*args, **kwargs)

            existing = {child.name() for child in network.children()}
            display = _flag_node(network, "displayNode")
            render = _flag_node(network, "renderNode")
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                removed = _discard_new_children(network, existing)
                _restore_flag(display, "setDisplayFlag")
                _restore_flag(render, "setRenderFlag")
                if removed and isinstance(exc, ValueError):
                    raise ValueError(
                        f"{exc} (Nodes created by this call were removed: "
                        f"{', '.join(removed)}; the display flag was restored. "
                        f"Fix the arguments and call the same tool again.)"
                    ) from exc
                raise

        return wrapper  # type: ignore[return-value]

    return decorate


def _network_of(path: Any) -> hou.Node | None:
    if isinstance(path, (list, tuple)):
        # Tools that take a path list, like merge_sops, look at the network of the first path.
        path = path[0] if path else None
    if not isinstance(path, str) or not path:
        return None
    node = hou.node(path)
    if node is None:
        return None
    if isinstance(node, hou.SopNode):
        return node.parent()
    try:
        if node.childTypeCategory() == hou.sopNodeTypeCategory():
            return node
    except hou.Error:
        pass
    return None


def _flag_node(network: hou.Node, getter: str) -> hou.Node | None:
    try:
        return getattr(network, getter)()
    except (AttributeError, hou.Error):
        return None


def _restore_flag(node: hou.Node | None, setter: str) -> None:
    if node is None:
        return
    try:
        getattr(node, setter)(True)
    except (AttributeError, hou.Error, hou.ObjectWasDeleted):
        pass


def _discard_new_children(network: hou.Node, existing: set[str]) -> list[str]:
    created = [child for child in network.children() if child.name() not in existing]
    removed: list[str] = []
    for child in reversed(created):
        name = child.name()
        try:
            child.destroy()
        except hou.Error:
            continue
        removed.append(name)
    return list(reversed(removed))


# --------------------------------------------------------------------------
# Bulk attribute reads
# --------------------------------------------------------------------------


def lookup_attrib(geo: hou.Geometry, owner: str, name: str) -> hou.Attrib | None:
    """Find an attribute. None if missing. owner must be one of OWNERS."""
    if owner not in _ATTRIB_ACCESS:
        raise ValueError(f"owner must be one of {', '.join(OWNERS)}: got {owner!r}")
    return getattr(geo, _ATTRIB_ACCESS[owner][0])(name)


def attrib_names(geo: hou.Geometry, owner: str) -> list[str]:
    """Attribute names on that owner (in geometry order)."""
    return [a.name() for a in getattr(geo, _ATTRIB_ACCESS[owner][1])()]


def find_attrib(geo: hou.Geometry, owner: str, name: str) -> hou.Attrib:
    """Find an attribute. If missing, tell what that owner does have."""
    attrib = lookup_attrib(geo, owner, name)
    if attrib is None:
        existing = attrib_names(geo, owner)
        raise ValueError(
            f"No {owner} attribute {name!r}. "
            f"{owner} attributes on this geometry: {', '.join(existing) or '(none)'}"
        )
    return attrib


def attrib_array(geo: hou.Geometry, owner: str, name: str) -> numpy.ndarray:
    """Numeric attribute as a numpy array. String attributes do not come here.

    Takes the bytes whole via `*AsString` and loads them with `numpy.frombuffer`.
    Faster than `pointFloatAttribValues`, and it does not go through Python tuples.
    """
    attrib = find_attrib(geo, owner, name)
    data_type = attrib.dataType()
    float_getter = getattr(geo, _BULK[owner][0])
    int_getter = getattr(geo, _BULK[owner][1])

    if data_type == hou.attribData.Float:
        raw = float_getter(name, hou.numericData.Float32)
        array = numpy.frombuffer(raw, dtype=numpy.float32)
    elif data_type == hou.attribData.Int:
        raw = int_getter(name, hou.numericData.Int32)
        array = numpy.frombuffer(raw, dtype=numpy.int32)
    else:
        raise ValueError(
            f"{name!r} is a {str(data_type).rsplit('.', 1)[-1]} attribute; statistics "
            f"need a numeric (Float/Int) attribute."
        )

    size = attrib.size()
    return array.reshape(-1, size) if size > 1 else array.reshape(-1, 1)


def vec3(value: Vec3 | None, default: tuple[float, float, float]) -> tuple[float, ...]:
    """Check a length-3 sequence. On a wrong length, tell what to pass."""
    if value is None:
        return default
    if len(value) != 3:
        raise ValueError(
            f"Expected 3 values (x, y, z); got {list(value)} ({len(value)} values)"
        )
    return tuple(float(v) for v in value)
