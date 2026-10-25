"""Inspect geometry: counts, bounding box, attributes, groups.

Use this to check numerically that what was built is correct. Looking at it by eye is the job of viewport_snapshot
in the viewport module. Distribution stats, group members, intrinsics and time trends are in the geostats module.

Accepts: SOP nodes (including SOP-level solvers and DOP Import). Given an OBJ node, it reads the display
SOP inside it. Look at DOP objects with the query tools of houdini_mcp_dop.

Every tool accepts `frame`. When given, that frame is cooked and read (`geometryAtFrame`),
and the user's current frame is not changed - animation and sim results can be
checked numerically at frame N.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

from ._common import bbox_dict, jsonable, resolve_geometry, typeinfo

MAX_SAMPLE = 200
"""Upper limit on elements returned at once. More would only make the response heavy and go unread."""

Owner = Literal["point", "prim", "vertex", "detail"]

PRIM_TYPES = tuple(
    (name, getattr(hou.primType, name))
    for name in dir(hou.primType)
    if not name.startswith("_") and name != "thisown"
)
"""All members of hou.primType. Those countPrimType does not accept are filtered out at call time."""

_COUNTS = {
    "point": "pointCount",
    "prim": "primCount",
    "vertex": "vertexCount",
}

_BULK = {
    (hou.attribData.Float, "point"): "pointFloatAttribValues",
    (hou.attribData.Int, "point"): "pointIntAttribValues",
    (hou.attribData.String, "point"): "pointStringAttribValues",
    (hou.attribData.Float, "prim"): "primFloatAttribValues",
    (hou.attribData.Int, "prim"): "primIntAttribValues",
    (hou.attribData.String, "prim"): "primStringAttribValues",
    (hou.attribData.Float, "vertex"): "vertexFloatAttribValues",
    (hou.attribData.Int, "vertex"): "vertexIntAttribValues",
    (hou.attribData.String, "vertex"): "vertexStringAttribValues",
}

def _attribs_of(geo: hou.Geometry, owner: str):
    """Used to show what exists in error messages."""
    return {
        "point": geo.pointAttribs,
        "prim": geo.primAttribs,
        "vertex": geo.vertexAttribs,
        "detail": geo.globalAttribs,
    }[owner]()


def _element_count(geo: hou.Geometry, owner: str) -> int:
    """Element count. Counts without building points() - the difference is large at 100k points."""
    return getattr(geo, _COUNTS[owner])()


def _prim_type_counts(geo: hou.Geometry) -> dict[str, int]:
    """Count per primitive type.

    countPrimType counts in C++, so it is constant regardless of the primitive count.
    Looping over prims() in Python is proportional to the prim count (measured: 11.7ms
    versus 0.3ms at 6,144 prims).
    """
    counts: dict[str, int] = {}
    for name, value in PRIM_TYPES:
        try:
            total = geo.countPrimType(value)
        except TypeError:
            # Members that cannot be counted, like Unknown, are mixed in.
            continue
        if total:
            counts[name] = total
    return counts


def _array_values(
    geo: hou.Geometry, owner: str, attrib: hou.Attrib, start: int, count: int
) -> tuple[int, list[Any]]:
    """Array attributes (float[], int[], string[]) have no bulk read, so they are read element by element.

    count is at most 200, so per-element calls are affordable. For vertex, it counts while looping over prims.
    """
    total = _element_count(geo, owner)
    values: list[Any] = []
    name = attrib.name()
    if owner == "vertex":
        index = 0
        for prim in geo.iterPrims():
            for vertex in prim.vertices():
                if index >= start + count:
                    return total, values
                if index >= start:
                    values.append(list(vertex.attribValue(name)))
                index += 1
        return total, values
    getter = geo.point if owner == "point" else geo.prim
    for number in range(start, min(start + count, total)):
        values.append(list(getter(number).attribValue(name)))
    return total, values


def _bulk_values(
    geo: hou.Geometry, owner: str, attrib: hou.Attrib, start: int, count: int
) -> tuple[int, list[Any]]:
    """Read attribute values in bulk and return (total count, truncated values).

    Does not call attribValue per element. Receives the flat array in one go
    and groups it by component count (size).
    """
    if attrib.isArrayType():
        return _array_values(geo, owner, attrib, start, count)
    getter = _BULK.get((attrib.dataType(), owner))
    if getter is None:
        raise ValueError(
            f"{owner} attribute {attrib.name()!r} has type {str(attrib.dataType()).rsplit('.', 1)[-1]} "
            f"and cannot be read as values (e.g. dict). Use list_attributes for its type."
        )

    flat = getattr(geo, getter)(attrib.name())
    size = attrib.size()
    total = _element_count(geo, owner)
    chunk = flat[start * size : (start + count) * size]
    if size == 1:
        return total, list(chunk)
    return total, [list(chunk[i : i + size]) for i in range(0, len(chunk), size)]


def _source(path: str, node: hou.Node, frame: float | None) -> dict[str, Any]:
    out: dict[str, Any] = {"path": path}
    if node.path() != path:
        out["read_from"] = node.path()
    if frame is not None:
        out["frame"] = frame
    return out


@tool()
def geometry_stats(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """Point, primitive and vertex counts, per-primitive-type counts, and bounding box.

    Use it to check that what you built has the intended size and count.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read. E.g. /obj/castle/castle_wall
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame. The user's current frame is not changed.
    """
    node, geo = resolve_geometry(path, output, frame)
    return {
        **_source(path, node, frame),
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "prim_types": _prim_type_counts(geo),
        "bbox": bbox_dict(geo.boundingBox()),
    }


@tool()
def list_attributes(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """List the geometry's attributes by class (point/prim/vertex/detail) with type, size and type info.

    `typeinfo` is the attribute's semantic meaning, in VEX vocabulary (point, vector, normal,
    color, quaternion, matrix, texturecoord, hpoint, integer, integer-blend, indexpair); it is
    omitted when none. It decides how transforms treat the attribute and which USD role it
    exports with. Attributes with custom names made in VEX (e.g. `rest`, `dir`) have none
    unless it was declared.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame.
    """
    node, geo = resolve_geometry(path, output, frame)

    def describe(attribs) -> list[dict[str, Any]]:
        out = []
        for attrib in attribs:
            entry: dict[str, Any] = {
                "name": attrib.name(),
                "type": str(attrib.dataType()).rsplit(".", 1)[-1],
                "size": attrib.size(),
            }
            if attrib.isArrayType():
                entry["array"] = True
            kind = typeinfo(attrib)
            if kind != "none":
                entry["typeinfo"] = kind
            out.append(entry)
        return out

    return {
        **_source(path, node, frame),
        "point": describe(geo.pointAttribs()),
        "prim": describe(geo.primAttribs()),
        "vertex": describe(geo.vertexAttribs()),
        "detail": describe(geo.globalAttribs()),
    }


@tool()
def list_groups(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """List the geometry's groups by class (point/prim/vertex/edge) with member counts.

    For the member indices use group_members.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        output: Output port to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    node, geo = resolve_geometry(path, output, frame)
    return {
        **_source(path, node, frame),
        "point": [{"name": g.name(), "count": g.pointCount()} for g in geo.pointGroups()],
        "prim": [{"name": g.name(), "count": len(g.prims())} for g in geo.primGroups()],
        "vertex": [{"name": g.name(), "count": len(g.vertices())} for g in geo.vertexGroups()],
        "edge": [{"name": g.name(), "count": g.edgeCount()} for g in geo.edgeGroups()],
    }


@tool()
def attribute_values(
    path: str,
    name: str,
    owner: Owner = "point",
    count: int = 10,
    start: int = 0,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """Read a few attribute values. Point positions: name="P".

    Use it to check placement that statistics cannot show. For the overall distribution use attrib_stats.
    Array attributes (float[] etc.) are read as per-element lists.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        name: Attribute name. E.g. P, Cd, name
        owner: point / prim / vertex / detail. UVs are usually vertex.
        count: Number of values to read. Max 200. Ignored for detail (a single value).
        start: Index of the first element to read.
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame.
    """
    if count < 1 or count > MAX_SAMPLE:
        raise ValueError(f"count must be between 1 and {MAX_SAMPLE}: {count}")

    node, geo = resolve_geometry(path, output, frame)
    finders = {
        "point": geo.findPointAttrib,
        "prim": geo.findPrimAttrib,
        "vertex": geo.findVertexAttrib,
        "detail": geo.findGlobalAttrib,
    }
    if owner not in finders:
        raise ValueError(f"owner must be one of {', '.join(finders)}: {owner!r}")

    attrib = finders[owner](name)
    if attrib is None:
        have = [a.name() for a in _attribs_of(geo, owner)]
        elsewhere = [o for o, f in finders.items() if o != owner and f(name) is not None]
        hint = f" It exists on {', '.join(elsewhere)} - change owner." if elsewhere else ""
        raise ValueError(
            f"{path} has no {owner} attribute {name!r}.{hint} "
            f"Available {owner} attributes: {', '.join(have) if have else 'none'}"
        )

    base = {**_source(path, node, frame), "name": name, "owner": owner}
    if owner == "detail":
        return {**base, "value": jsonable(geo.attribValue(name))}

    total = _element_count(geo, owner)
    if start < 0 or (total and start >= total):
        raise ValueError(f"start is out of range: {start} ({total} {owner} elements, valid 0 to {total - 1})")

    total, values = _bulk_values(geo, owner, attrib, start, count)
    return {
        **base,
        "size": attrib.size(),
        "total": total,
        "start": start,
        "values": values,
    }
