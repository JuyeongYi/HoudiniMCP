"""Mesh validity computation. No tools; not listed in TOOL_MODULES.

Used by the `mesh_report` tool.

Creates no nodes in the scene. Copies the geometry, runs SOP verbs (blast,
attribpromote, measure, fuse) on the standalone geometry, receives the results through bulk accessors
and counts them with numpy. There are no Python loops over points or prims.

attribwrangle has no verb (measured in 22.0 - nodeVerb("attribwrangle") is None).
So edge topology is computed from a vertex->point array instead of the VEX half-edge functions.

The edge check looks only at **closed polygons**. Edges of open polylines are not shared by nature, so
counting them as open edges would be a false alarm. Other prims (volume, packed, NURBS, etc.) are also excluded -
their count is given in `skipped_prims`.
"""

from __future__ import annotations

import itertools
from typing import Any

import hou
import numpy

MAX_SAMPLES = 8
"""How many problem edges to show as examples. In a shape that can be passed directly to an edge group pattern
(the group of groupcreate, polybevel)."""

_OPEN_OR_OTHER = "@intrinsic:typename!=Poly @intrinsic:closed==0"
"""What blast deletes - prims that are not polygons or not closed (blank = union).
The group syntax `@intrinsic:` also works in verbs (measured)."""


def _verb(name: str, parms: dict[str, Any], *inputs: hou.Geometry) -> hou.Geometry:
    verb = hou.sopNodeTypeCategory().nodeVerb(name)
    verb.setParms(parms)
    out = hou.Geometry()
    verb.execute(out, list(inputs))
    return out


def _ints(data: bytes) -> numpy.ndarray:
    return numpy.frombuffer(data, dtype=numpy.int32)


def _topology(
    geo: hou.Geometry,
) -> tuple[numpy.ndarray, numpy.ndarray, int, hou.Geometry]:
    """Per-vertex (point number, prim number) arrays of closed polygons, the number of excluded prims, and the geometry with only closed polygons kept.

    Plants the original point/prim numbers as attributes, deletes out-of-scope prims with blast,
    demotes the point number to vertex, and promotes it back to a prim array.

    Reading a vertex attribute in bulk comes out in **vertex offset order, not winding order**
    (measured in 22.0: a Reversed face is also read in its original order). Then flipped faces cannot be
    detected. The array mode of attribpromote (vertex -> prim) stores
    them in the prim's winding order (measured).
    """
    work = hou.Geometry()
    work.merge(geo)
    work.addAttrib(hou.attribType.Point, "__mr_pt", 0)
    work.setPointIntAttribValuesFromString(
        "__mr_pt", numpy.arange(work.pointCount(), dtype=numpy.int32).tobytes()
    )
    work.addAttrib(hou.attribType.Prim, "__mr_prim", 0)
    work.setPrimIntAttribValuesFromString(
        "__mr_prim", numpy.arange(work.primCount(), dtype=numpy.int32).tobytes()
    )

    # Delete prims that are not polygons or are open. Keep the points (removegrp=0).
    # blast grouptype 4 = prims.
    polys = _verb("blast", {"group": _OPEN_OR_OTHER, "grouptype": 4, "removegrp": 0}, work)
    skipped = work.primCount() - polys.primCount()
    empty = numpy.zeros(0, dtype=numpy.int32)
    if polys.primCount() == 0:
        return empty, empty, skipped, polys

    # inclass/outclass: 0 detail, 1 primitive, 2 point, 3 vertex. method 10 = array.
    on_vertices = _verb(
        "attribpromote", {"inname": "__mr_pt", "inclass": 2, "outclass": 3}, polys
    )
    on_prims = _verb(
        "attribpromote",
        {"inname": "__mr_pt", "inclass": 3, "outclass": 1, "method": 10},
        on_vertices,
    )
    loops = on_prims.primIntListAttribValues("__mr_pt")
    counts = numpy.fromiter(map(len, loops), dtype=numpy.int64, count=len(loops))
    vertex_points = numpy.fromiter(
        itertools.chain.from_iterable(loops), dtype=numpy.int32, count=int(counts.sum())
    )
    prim_ids = _ints(on_prims.primIntAttribValuesAsString("__mr_prim"))
    vertex_prims = numpy.repeat(prim_ids, counts)
    return vertex_points, vertex_prims, skipped, polys


def _edges(vertex_points: numpy.ndarray, vertex_prims: numpy.ndarray) -> dict[str, Any]:
    """Build directed edges from the vertex array and count shared edges and winding directions."""
    count = vertex_points.size
    index = numpy.arange(count)
    # First vertex position of each prim. If the next vertex belongs to another prim, wrap to that prim's first vertex.
    starts = numpy.flatnonzero(numpy.r_[True, vertex_prims[1:] != vertex_prims[:-1]])
    first_of = numpy.repeat(starts, numpy.diff(numpy.r_[starts, count]))
    last = numpy.r_[vertex_prims[1:] != vertex_prims[:-1], True]
    following = numpy.where(last, first_of, index + 1)

    src = vertex_points
    dst = vertex_points[following]
    zero_length = src == dst

    low, high = numpy.minimum(src, dst), numpy.maximum(src, dst)
    keys = low.astype(numpy.int64) * (int(vertex_points.max()) + 1) + high
    valid = ~zero_length
    keys_v, forward_v = keys[valid], (src < dst)[valid]

    order = numpy.argsort(keys_v, kind="stable")
    sorted_keys = keys_v[order]
    unique, first_index, counts = numpy.unique(
        sorted_keys, return_index=True, return_counts=True
    )

    # An edge shared by two prims must run in opposite directions. If the directions are the same, one
    # of the faces is flipped.
    pair_starts = first_index[counts == 2]
    forward_sorted = forward_v[order]
    inconsistent = int(
        numpy.count_nonzero(forward_sorted[pair_starts] == forward_sorted[pair_starts + 1])
    )

    span = int(vertex_points.max()) + 1
    return {
        "edges": int(unique.size),
        "open": unique[counts == 1],
        "non_manifold": unique[counts > 2],
        "inconsistent_winding": inconsistent,
        "zero_length_prims": numpy.unique(vertex_prims[zero_length]),
        "span": span,
    }


def _edge_samples(keys: numpy.ndarray, span: int) -> list[str]:
    """Edge key in the `p3-7` shape for an edge group pattern."""
    return [f"p{int(k // span)}-{int(k % span)}" for k in keys[:MAX_SAMPLES]]


def _prim_samples(numbers: numpy.ndarray) -> list[int]:
    return [int(n) for n in numbers[:MAX_SAMPLES]]


def _small_area_prims(polys: hou.Geometry, threshold: float) -> numpy.ndarray:
    """Original numbers of closed polygons whose area is at most threshold. Measured with the measure verb.

    polys is what `_topology` left with only closed polygons. The original numbers are in `__mr_prim`.
    """
    if polys.primCount() == 0:
        return numpy.zeros(0, dtype=numpy.int64)
    # measure: 0 perimeter, 1 area, 2 volume
    measured = _verb("measure::2.0", {"measure": 1, "attribname": "__mr_area"}, polys)
    if measured.findPrimAttrib("__mr_area") is None:
        return numpy.zeros(0, dtype=numpy.int64)
    areas = numpy.frombuffer(
        measured.primFloatAttribValuesAsString("__mr_area", hou.numericData.Float32),
        dtype=numpy.float32,
    )
    original = _ints(measured.primIntAttribValuesAsString("__mr_prim"))
    return original[areas <= threshold].astype(numpy.int64)


def _signed_volume(polys: hou.Geometry) -> float:
    """Signed volume of a closed mesh. If negative, the normals point inward (measured: a Reversed box gives -1)."""
    measured = _verb(
        "measure::2.0",
        {
            "measure": 2,
            "attribname": "__mr_volume",
            "usetotalattrib": 1,
            "totalattribname": "__mr_total_volume",
        },
        polys,
    )
    if measured.findGlobalAttrib("__mr_total_volume") is None:
        return 0.0
    return float(measured.attribValue("__mr_total_volume"))


def _duplicate_points(geo: hou.Geometry, tolerance: float) -> int:
    """Number of points overlapping within tolerance. It is the amount reduced after merging with the Fuse verb."""
    if geo.pointCount() < 2:
        return 0
    fused = _verb(
        "fuse::2.0",
        {
            "tol3d": float(tolerance),
            "usetol3d": 1,
            "consolidatesnappedpoints": 1,
            "deldegen": 0,
            "deldegenpoints": 0,
            "delunusedpoints": 0,
        },
        geo,
    )
    return max(0, geo.pointCount() - fused.pointCount())


def mesh_metrics(geo: hou.Geometry, tolerance: float) -> dict[str, Any]:
    """All mesh validity metrics. The result dict can be emitted as JSON as is."""
    vertex_points, vertex_prims, skipped, polys = _topology(geo)
    result: dict[str, Any] = {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "checked_prims": geo.primCount() - skipped,
        "skipped_prims": skipped,
        "tolerance": float(tolerance),
        "unused_points": int(geo.countUnusedPoints()),
        "duplicate_points": _duplicate_points(geo, tolerance),
    }
    if vertex_points.size == 0:
        result.update(
            {
                "edges": 0,
                "open_edges": {"count": 0, "samples": []},
                "non_manifold_edges": {"count": 0, "samples": []},
                "inconsistent_winding_edges": 0,
                "degenerate_prims": {"count": 0, "samples": []},
                "closed": False,
                "signed_volume": None,
                "inverted": None,
            }
        )
        return result

    edges = _edges(vertex_points, vertex_prims)
    small = _small_area_prims(polys, float(tolerance) ** 2)
    too_few = _too_few_points(vertex_points, vertex_prims)
    degenerate = numpy.union1d(
        numpy.union1d(edges["zero_length_prims"], small), too_few
    ).astype(numpy.int64)

    closed = edges["open"].size == 0 and edges["non_manifold"].size == 0
    volume = _signed_volume(polys) if closed else None
    result.update(
        {
            "edges": edges["edges"],
            "open_edges": {
                "count": int(edges["open"].size),
                "samples": _edge_samples(edges["open"], edges["span"]),
            },
            "non_manifold_edges": {
                "count": int(edges["non_manifold"].size),
                "samples": _edge_samples(edges["non_manifold"], edges["span"]),
            },
            "inconsistent_winding_edges": edges["inconsistent_winding"],
            "degenerate_prims": {
                "count": int(degenerate.size),
                "samples": _prim_samples(degenerate),
            },
            "closed": bool(closed),
            "signed_volume": volume,
            "inverted": None if volume is None else bool(volume < 0.0),
        }
    )
    return result


def _too_few_points(vertex_points: numpy.ndarray, vertex_prims: numpy.ndarray) -> numpy.ndarray:
    """Numbers of polygons with fewer than 3 distinct points. A polygon with only two vertices is also caught here."""
    pairs = numpy.unique(
        vertex_prims.astype(numpy.int64) * (int(vertex_points.max()) + 1) + vertex_points
    )
    span = int(vertex_points.max()) + 1
    prims, counts = numpy.unique(pairs // span, return_counts=True)
    return prims[counts < 3]


def mesh_notes(metrics: dict[str, Any]) -> list[str]:
    """What to do next for each metric. Gives concrete tool names and node types."""
    notes: list[str] = []
    if metrics["open_edges"]["count"]:
        notes.append(
            f"{metrics['open_edges']['count']} open edge(s). To close holes add a polyfill "
            f"with create_node; if the split comes from coincident points add fuse::2.0. "
            f"Then re-check with mesh_report."
        )
    if metrics["non_manifold_edges"]["count"]:
        notes.append(
            f"{metrics['non_manifold_edges']['count']} non-manifold edge(s) shared by three or "
            f"more faces. Booleans, remeshing and export may break. To inspect them, select "
            f"the edges in samples with a groupcreate node (create_node; the samples are a "
            f"valid edge group pattern)."
        )
    if metrics["inconsistent_winding_edges"]:
        notes.append(
            f"{metrics['inconsistent_winding_edges']} edge(s) wind opposite to the neighbouring "
            f"face, so some face normals are flipped. Use polydoctor (winding fix), or "
            f"select only the flipped faces and add a reverse."
        )
    if metrics.get("inverted"):
        notes.append(
            "The closed mesh has negative signed volume: all normals point inward. "
            "Add a reverse node."
        )
    if metrics["degenerate_prims"]["count"]:
        notes.append(
            f"{metrics['degenerate_prims']['count']} degenerate prim(s) (zero area or fewer "
            f"than 3 distinct points). Remove them with clean or "
            f"fuse::2.0 (Remove Degenerate)."
        )
    if metrics["duplicate_points"]:
        notes.append(
            f"{metrics['duplicate_points']} point(s) coincide within tolerance. "
            f"Merge them with fuse::2.0."
        )
    if metrics["unused_points"]:
        notes.append(
            f"{metrics['unused_points']} point(s) are used by no prim. Unless this is an "
            f"intended point cloud, remove them with Delete Unused Points on an add node, "
            f"or with clean."
        )
    return notes
