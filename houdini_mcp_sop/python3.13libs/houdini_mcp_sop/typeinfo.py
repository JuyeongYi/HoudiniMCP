"""Set the type info (meaning) of attributes that already exist, with one detail wrangle.

The principle is that whoever creates an attribute also decides its type info - create_attributes does it by data, create_wrangle
of the vex pack by the setattribtypeinfo in its own code (it refuses when that is missing on new position/direction-like attributes).
This module fixes the meaning of attributes that other nodes already created - a `rest` made in VEX has no type info, so
Transform does not move it like a position (measured). The shared vocabulary and readout are in _attribtypes.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._attribtypes import _CLASS_ALIASES, _FITS, TYPE_INFOS, TypeInfo, _fits, _needs, _shape, type_info_of
from ._common import (
    OWNERS,
    attrib_names,
    build,
    find_attrib,
    geometry_at,
    lookup_attrib,
    report,
    require_comment,
    rollback_on_error,
    set_menu,
    snapshot,
)


@tool()
@undoable("Set attribute type info")
@rollback_on_error("path")
def set_attrib_typeinfo(
    path: str,
    typeinfo: dict[str, TypeInfo],
    comment: str,
    name: str | None = None,
    insert: bool = True,
    display: bool = False,
) -> dict[str, Any]:
    """Set the type info (meaning) of existing attributes with one detail wrangle wired after the SOP.

    Use it to fix the meaning of attributes that other nodes made. Type info
    decides how the Transform SOP and other nodes that move geometry treat the
    values, and which primvar role USD export writes. VEX leaves new attributes
    without type info except well-known names such as P, N, v, up, Cd, orient and
    uv, so a `rest` made in VEX has none and a Transform SOP leaves it behind instead of
    moving it like a position; mark it "point" if it must follow. VEX gives new int
    attributes "integer". Whoever creates an attribute sets its type info:
    create_attributes takes it as data, and a wrangle (vex package) sets it in its own
    code with setattribtypeinfo(). Use this tool for attributes made by other nodes.

    Values and the attributes they fit:

    - none (any attribute): don't transform.
    - point (3 floats): apply scale, rotation and translation.
    - hpoint (4 floats): apply scale, rotation and translation to a homogeneous position.
    - vector (3 floats): apply scale and rotation, no translation.
    - normal (3 floats): apply rotation; scale by the inverse transpose.
    - color (3 or 4 floats): don't transform.
    - matrix (9 or 16 floats): apply scale, rotation and translation to the matrix.
    - quaternion (4 floats, x y z w): apply rotations.
    - indexpair (int): don't transform; index pairs.
    - integer (int): do not blend when points are averaged (ids, classes).
    - integer-blend (int): integers that blend when points are averaged.
    - texturecoord (2 or 3 floats): don't transform, keep seams, show in the UV viewport menu.

    The new attribwrangle runs over detail and only calls setattribtypeinfo. With
    insert=True the nodes that read the output of `path` are rewired to read the
    new node, so the chain continues through it (`rewired` lists them). The result
    gives each attribute's type info before and after, read back from the cooked
    node. If anything fails, the node is deleted and the wiring is restored.

    Args:
        path: SOP whose output attributes get the type info; the new node is wired after it.
        typeinfo: {attribute: value}, e.g. {"rest": "point", "aim": "vector"}. Keys are
            attribute names on the output of path; the class (point/prim/vertex/detail)
            is looked up. When a name exists on several classes, write the key as
            "class:name", e.g. {"prim:N": "normal"}.
        comment: Required. Why the type info is set, in English, e.g. "Mark rest as a
            position so the Transform moves it".
        name: Node name that shows its role. Defaults to <source name>_typeinfo.
        insert: If True, move the downstream connections of path (nodes reading its
            output 0) onto the new node. If False, the new node is a side branch.
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if not typeinfo:
        raise ValueError(
            'typeinfo is empty. Pass {attribute: value}, e.g. {"rest": "point"}. '
            f"Values: {', '.join(TYPE_INFOS)}."
        )
    source, geo = geometry_at(path)
    targets = _typeinfo_targets(path, geo, typeinfo)
    before = snapshot(geo)
    # Read before creating the new node. After it is created the new node also receives the output of path.
    downstream = _consumers(source)
    moved = downstream if insert else []

    node = build(
        source,
        "attribwrangle",
        comment,
        name or f"{source.name()}_typeinfo",
        display=display,
    )
    try:
        set_menu(node, "class", "detail")
        node.parm("snippet").set(_typeinfo_snippet(targets))
        _connect(moved, node)
        result = report(node, before)
        entries = _read_back(node, targets)
    except Exception:
        # Node deletion and flag restoration are done by rollback_on_error. Connections are restored here -
        # deleting the new node would leave the inputs of the nodes below disconnected.
        _connect(moved, source, quiet=True)
        raise

    result["attributes"] = entries
    result["rewired"] = [_connection_entry(item, index) for item, index in moved]
    if not insert and downstream:
        result["notes"] = [
            f"insert=False: {', '.join(_connection_entry(i, n)['path'] for i, n in downstream)} "
            f"still read {source.path()}, without the new type info. Wire them to "
            f"{node.path()} with connect_nodes if they need it."
        ]
    return result


def _typeinfo_targets(
    path: str, geo: hou.Geometry, typeinfo: dict[str, str]
) -> list[dict[str, str]]:
    """Resolve keys to (class, name) and check that the values fit the attributes. Problems are reported all at once."""
    problems: list[str] = []
    targets: list[dict[str, str]] = []
    seen: dict[tuple[str, str], str] = {}
    for key, value in typeinfo.items():
        if value not in _FITS:
            problems.append(
                f"{key!r}: unknown type info {value!r}. Valid values: {', '.join(TYPE_INFOS)}."
            )
            continue
        try:
            klass, attrib = _resolve_key(path, geo, key)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        where = (klass, attrib.name())
        if where in seen:
            problems.append(
                f"{klass} attribute {attrib.name()!r} is given twice (as {seen[where]!r} and "
                f"{key!r}). Pass it once."
            )
            continue
        seen[where] = key
        if not _fits(value, attrib):
            fitting = [v for v in TYPE_INFOS if _fits(v, attrib)]
            problems.append(
                f"{klass} attribute {attrib.name()!r} is {_shape(attrib)}; {value!r} needs "
                f"{_needs(value)}. Values that fit it: {', '.join(fitting)}."
            )
            continue
        targets.append(
            {"class": klass, "name": attrib.name(), "value": value, "before": type_info_of(attrib)}
        )
    if problems:
        raise ValueError(" ".join(problems))
    return targets


def _resolve_key(path: str, geo: hou.Geometry, key: str) -> tuple[str, hou.Attrib]:
    """One typeinfo key to (class, attribute). If it is not "class:name", look up the class."""
    if ":" in key:
        raw_class, attrib_name = (part.strip() for part in key.split(":", 1))
        klass = _CLASS_ALIASES.get(raw_class.lower())
        if klass is None:
            raise ValueError(
                f"{key!r}: unknown attribute class {raw_class!r}. Write the key as "
                f'"point:name", "prim:name", "vertex:name" or "detail:name".'
            )
        return klass, find_attrib(geo, klass, attrib_name)

    found = [
        (klass, attrib)
        for klass in OWNERS
        if (attrib := lookup_attrib(geo, klass, key)) is not None
    ]
    if not found:
        listing = "; ".join(
            f"{klass}: {', '.join(attrib_names(geo, klass)) or '(none)'}" for klass in OWNERS
        )
        raise ValueError(
            f"No attribute {key!r} on the output of {path}. Attributes there - {listing}. "
            f"Check the name, or set the type info after the node that creates it."
        )
    if len(found) > 1:
        classes = [klass for klass, _ in found]
        raise ValueError(
            f"{key!r} exists on several classes of {path}: {', '.join(classes)}. Write the key "
            f'as "class:name" to pick one, e.g. "{classes[0]}:{key}".'
        )
    return found[0]


def _typeinfo_snippet(targets: list[dict[str, str]]) -> str:
    """VEX that runs once over the detail. The names were read from the geometry, so no quotes get mixed in."""
    lines = ["// Set attribute type info (how Transform and other nodes treat these values)."]
    lines += [
        f'setattribtypeinfo(0, "{t["class"]}", "{t["name"]}", "{t["value"]}");'
        for t in targets
    ]
    return "\n".join(lines) + "\n"


def _read_back(node: hou.SopNode, targets: list[dict[str, str]]) -> list[dict[str, str]]:
    """Re-read the type info from the cooked result. Fail if it differs from the request (the caller rolls back)."""
    geo = node.geometry()
    entries: list[dict[str, str]] = []
    wrong: list[str] = []
    for target in targets:
        attrib = find_attrib(geo, target["class"], target["name"])
        after = type_info_of(attrib)
        if after != target["value"]:
            wrong.append(f"{target['class']}:{target['name']} is {after!r}, not {target['value']!r}")
        entries.append(
            {
                "class": target["class"],
                "name": target["name"],
                "before": target["before"],
                "after": after,
            }
        )
    if wrong:
        raise ValueError(
            f"The type info did not take on {node.path()}: {'; '.join(wrong)}. Check the "
            f"node's errors with sop_report, or set the type info where the attributes are "
            f"created (create_attributes' typeinfo, or setattribtypeinfo in the wrangle)."
        )
    return entries


def _consumers(source: hou.SopNode) -> list[tuple[Any, int]]:
    """Whatever receives output 0 of source: (node, input number) or (network dot, 0).

    Read **before** creating the new node - after it is created the new node also receives source.
    `outputs()` skips dots and gives the node behind them (measured in 22.0). To move connections the dot
    itself must be reconnected, so read with outputConnections.
    """
    return [
        (connection.outputItem(), connection.inputIndex())
        for connection in source.outputConnections()
        if connection.outputIndex() == 0
    ]


def _connect(
    targets: list[tuple[Any, int]], upstream: hou.SopNode, quiet: bool = False
) -> None:
    """Connect the inputs of targets to output 0 of upstream.

    quiet=True is for rollback. Even if one fails, connect the rest, and do not mask the original exception.
    """
    for item, index in targets:
        try:
            if isinstance(item, hou.NetworkDot):
                item.setInput(upstream, 0)
            else:
                item.setInput(index, upstream, 0)
        except (hou.Error, hou.ObjectWasDeleted):
            if not quiet:
                raise


def _connection_entry(item: Any, index: int) -> dict[str, Any]:
    return {"path": item.path(), "input": index}
