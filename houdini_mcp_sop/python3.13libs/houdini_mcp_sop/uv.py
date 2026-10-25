"""Tools that check UV quality.

Placing a node does not make a UV done - if it leaks outside 0-1, islands overlap, or
it is stretched, the texture is misaligned. To see that you have to read the UVs.

The thin wrappers that create UVs (uv_project, auto_uv) were removed. Create uvproject / uvflatten +
uvlayout / uvunwrap nodes with base's create_node + set_parms and inspect them here with uv_report.
The inspection uses the numpy bulk path and the SOP verb (UV connectivity of connectivity).
Island overlap is not measured yet - only occupancy and the excursion outside 0-1 are looked at.
"""

from __future__ import annotations

from typing import Any

import hou
import numpy

from houdini_mcp import tool

from ._common import attrib_array, find_attrib, geometry_at

OCCUPANCY_GRID = 64
"""Grid resolution for dividing UV space. Counts the cells the vertices touch."""

OCCUPANCY_MIN_SAMPLES = OCCUPANCY_GRID * OCCUPANCY_GRID // 4
"""Minimum number of UV vertices for which occupancy can be trusted.

Occupancy counts only the cells the vertices touch, so on a sparse mesh it comes out far smaller than the actual area.
E.g. a single box (24 vertices) gets an occupancy of 0.3%. If the sample is smaller than this,
it is marked reliable=false and no warning is based on that value."""

def _uv_array(geo: hou.Geometry, uv_attrib: str) -> tuple[numpy.ndarray, str]:
    """Look for UVs on vertex first, and on point if not found.

    UVs are usually a vertex attribute (because a point has several UVs at a seam).
    But they are also commonly on points, so both are checked.
    """
    for owner in ("vertex", "point"):
        try:
            find_attrib(geo, owner, uv_attrib)
        except ValueError:
            continue
        return attrib_array(geo, owner, uv_attrib), owner
    raise ValueError(
        f"Attribute {uv_attrib!r} exists on neither vertices nor points. Create UVs first: "
        f"add a uvproject, uvflatten + uvlayout, or uvunwrap node with create_node, "
        f"then call uv_report on it."
    )


def _island_count(geo: hou.Geometry, uv_attrib: str) -> int | None:
    """Number of UV islands. Runs the connectivity verb by UV connection and takes the maximum class.

    Creates no nodes in the scene. None if there are no polygons or the verb fails.
    """
    if geo.primCount() == 0:
        return None
    verb = hou.sopNodeTypeCategory().nodeVerb("connectivity")
    # connecttype: 0 point, 1 prim. byuv cuts prim connections at UV seams.
    verb.setParms(
        {"connecttype": 1, "byuv": 1, "uvattrib": uv_attrib, "attribname": "__uv_island"}
    )
    out = hou.Geometry()
    try:
        verb.execute(out, [geo])
    except hou.Error:
        return None
    if out.findPrimAttrib("__uv_island") is None:
        return None
    islands = numpy.frombuffer(
        out.primIntAttribValuesAsString("__uv_island"), dtype=numpy.int32
    )
    return int(islands.max()) + 1 if islands.size else 0


def _uv_metrics(geo: hou.Geometry, uv_attrib: str) -> dict[str, Any]:
    """UV quality metrics. All numpy bulk operations, so there are no point loops."""
    array, owner = _uv_array(geo, uv_attrib)
    uv = array[:, :2].astype(numpy.float64, copy=False)
    if uv.size == 0:
        return {"attribute": uv_attrib, "owner": owner, "count": 0}

    umin, vmin = uv.min(axis=0)
    umax, vmax = uv.max(axis=0)
    outside = numpy.count_nonzero(
        (uv[:, 0] < 0.0) | (uv[:, 0] > 1.0) | (uv[:, 1] < 0.0) | (uv[:, 1] > 1.0)
    )

    # Estimate how much of UV space is used by grid occupancy. Measuring the area exactly would need
    # the UV polygon area per prim, which calls a Python prim loop.
    # Here a lower bound is made from the vertex positions alone - so on a sparse mesh it comes out
    # smaller than the real value, and below OCCUPANCY_MIN_SAMPLES it is marked reliable=false.
    inside = uv[(uv[:, 0] >= 0.0) & (uv[:, 0] <= 1.0) & (uv[:, 1] >= 0.0) & (uv[:, 1] <= 1.0)]
    if inside.size:
        cells = numpy.clip((inside * OCCUPANCY_GRID).astype(numpy.int32), 0, OCCUPANCY_GRID - 1)
        occupied = numpy.unique(cells[:, 0] * OCCUPANCY_GRID + cells[:, 1]).size
    else:
        occupied = 0

    return {
        "attribute": uv_attrib,
        "owner": owner,
        "count": int(uv.shape[0]),
        "islands": _island_count(geo, uv_attrib),
        "bbox": {"min": [float(umin), float(vmin)], "max": [float(umax), float(vmax)]},
        "outside_unit_square": {
            "count": int(outside),
            "fraction": float(outside) / float(uv.shape[0]),
        },
        "occupancy": {
            "grid": OCCUPANCY_GRID,
            "cells_used": int(occupied),
            "fraction": float(occupied) / float(OCCUPANCY_GRID * OCCUPANCY_GRID),
            "reliable": bool(uv.shape[0] >= OCCUPANCY_MIN_SAMPLES),
        },
    }


def _uv_notes(metrics: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    outside = metrics.get("outside_unit_square", {})
    if outside.get("count"):
        notes.append(
            f"{outside['fraction']:.1%} of the UVs lie outside 0-1. Unless tiling is "
            f"intended, redo the layout: add a uvlayout node after it with create_node."
        )
    occupancy = metrics.get("occupancy", {})
    if occupancy.get("reliable") and occupancy.get("fraction", 0.0) < 0.05:
        notes.append(
            f"The UVs use only {occupancy['fraction']:.1%} of the 0-1 space, wasting "
            f"texture resolution. Lay them out with a uvlayout node (create_node), or raise "
            f"the scale parameter of the existing uvlayout with set_parms."
        )
    return notes


@tool()
def uv_report(path: str, uv_attrib: str = "uv") -> dict[str, Any]:
    """Check that UVs are laid out properly.

    Returns the UV bounding box, the fraction outside 0-1, the occupancy grid usage
    and the UV island count. Island overlap is not measured; if overlap is
    suspected, re-lay out with a uvlayout node (create_node; UVLayout places islands
    without overlap). "A uvproject was added" does not mean "the UVs are usable":
    run this after making UVs with uvproject / uvflatten + uvlayout / uvunwrap.

    Occupancy counts only grid cells touched by UV vertices, so it is a lower bound
    of the real area. With few samples occupancy.reliable is false; do not judge by
    that value then.

    Args:
        path: SOP node path.
        uv_attrib: UV attribute name. Default uv. Looked up on vertices first, then points.
    """
    _, geo = geometry_at(path)
    metrics = _uv_metrics(geo, uv_attrib)
    result: dict[str, Any] = {"path": path, **metrics}
    notes = _uv_notes(metrics)
    if notes:
        result["notes"] = notes
    return result
