"""Tools that query geometry: nearest, ray, volume.

Prim intrinsics lookup (`prim_intrinsics`) moved to base's geometry module -
it is a context-independent query.

Proximity queries are not done by full Python traversal. `scipy` is not in the bundle, but
`hou.Geometry` already has `nearestPoint` / `nearestPoints` / `nearestPrim` / `intersect`
(confirmed by measurement). All of them use the accelerated structures on the C++ side.

Volumes also do not hand over voxel values wholesale. Only the resolution, voxel size and value range are returned.
Shipping 100k voxels as JSON would only burn the model's context.
"""

from __future__ import annotations

from typing import Any, Sequence

import hou

from houdini_mcp import tool

from ._common import bbox_dict, geometry_at, vec3

MAX_NEAREST = 100
"""Upper limit on the number of nearby points returned at once."""


def _point_entry(point: hou.Point, origin: Sequence[float]) -> dict[str, Any]:
    position = point.position()
    delta = [position[i] - origin[i] for i in range(3)]
    distance = sum(d * d for d in delta) ** 0.5
    return {
        "number": point.number(),
        "P": [position[0], position[1], position[2]],
        "distance": distance,
    }


@tool()
def nearest_point(
    path: str,
    position: Sequence[float],
    count: int = 1,
    max_radius: float | None = None,
    point_group: str | None = None,
) -> dict[str, Any]:
    """Find the points nearest to a given position.

    Uses the acceleration structure of hou.Geometry; it does not iterate over all
    points, so it stays fast with many points.

    Args:
        path: SOP node path.
        position: Reference position (x,y,z).
        count: How many points to find. Maximum 100.
        max_radius: Ignore points beyond this radius. Omit for no limit.
        point_group: Search only inside this group (name or pattern).
    """
    if not 1 <= count <= MAX_NEAREST:
        raise ValueError(f"count must be between 1 and {MAX_NEAREST}: {count}")

    _, geo = geometry_at(path)
    if geo.pointCount() == 0:
        raise ValueError(f"{path} has no points. Check the input geometry.")

    origin = vec3(position, (0.0, 0.0, 0.0))
    radius = 1e18 if max_radius is None else float(max_radius)
    group = point_group or ""

    if count == 1:
        found = geo.nearestPoint(origin, group, radius)
        points = [found] if found is not None else []
    else:
        found = geo.nearestPoints(origin, count, group, radius)
        points = list(found) if found else []

    return {
        "path": path,
        "position": list(origin),
        "total_points": geo.pointCount(),
        "found": len(points),
        "points": [_point_entry(p, origin) for p in points],
    }


@tool()
def nearest_prim(path: str, position: Sequence[float]) -> dict[str, Any]:
    """Find the primitive nearest to a given position and the closest point on it.

    Also returns the surface coordinates (u, v). Use it to decide what to attach to
    which face.

    Args:
        path: SOP node path.
        position: Reference position (x,y,z).
    """
    _, geo = geometry_at(path)
    if geo.primCount() == 0:
        raise ValueError(f"{path} has no primitives. Check the input geometry.")

    origin = vec3(position, (0.0, 0.0, 0.0))
    prim, distance, u, v = geo.nearestPrim(origin)
    if prim is None:
        return {"path": path, "position": list(origin), "found": False}

    surface = prim.positionAtInterior(u, v, 0.0)
    return {
        "path": path,
        "position": list(origin),
        "found": True,
        "prim": {
            "number": prim.number(),
            "type": prim.type().name(),
            "vertices": prim.numVertices(),
        },
        "distance": float(distance),
        "uv": [float(u), float(v)],
        "surface_position": [surface[0], surface[1], surface[2]],
    }


@tool()
def ray_intersect(
    path: str,
    origin: Sequence[float],
    direction: Sequence[float],
    max_distance: float | None = None,
) -> dict[str, Any]:
    """Cast a ray at the geometry and find where it hits.

    Use it for questions like "where is the ground if I shoot down from this
    point", e.g. to decide a placement height.

    Args:
        path: SOP node path.
        origin: Ray start point (x,y,z).
        direction: Ray direction (x,y,z). Need not be normalized.
        max_distance: Only look this far. Omit for no limit.
    """
    _, geo = geometry_at(path)
    start = hou.Vector3(vec3(origin, (0.0, 0.0, 0.0)))
    ray = hou.Vector3(vec3(direction, (0.0, -1.0, 0.0)))
    if ray.length() == 0.0:
        raise ValueError("direction is a zero vector. Pass a direction, e.g. [0, -1, 0]")

    hit_position, hit_normal, hit_uvw = hou.Vector3(), hou.Vector3(), hou.Vector3()
    prim_number = geo.intersect(
        start,
        ray,
        hit_position,
        hit_normal,
        hit_uvw,
        max_hit=1e18 if max_distance is None else float(max_distance),
    )
    if prim_number < 0:
        return {
            "path": path,
            "origin": list(start),
            "direction": list(ray),
            "hit": False,
        }

    return {
        "path": path,
        "origin": list(start),
        "direction": list(ray),
        "hit": True,
        "prim": prim_number,
        "position": [hit_position[0], hit_position[1], hit_position[2]],
        "normal": [hit_normal[0], hit_normal[1], hit_normal[2]],
        "uvw": [hit_uvw[0], hit_uvw[1], hit_uvw[2]],
        "distance": float((hit_position - start).length()),
    }


@tool()
def volume_info(path: str, prim_number: int | None = None) -> dict[str, Any]:
    """Return resolution, voxel size and value range of volume/VDB primitives.

    Voxel values themselves are not returned: even 32^3 is 32768 values, too many
    for a response. The value range and average are enough for most decisions.

    Reads volume/VDB primitives (`hou.Volume`/`hou.VDB`) in SOP geometry. A field
    pulled out of a simulation with a DOP Import SOP can be inspected here once it
    sits on the SOP side. Fields still living **inside** a DOP network (not yet
    brought out to SOPs) are not visible to this tool; use `field_stats` (dop package).

    Args:
        path: SOP node path.
        prim_number: Primitive number to inspect. Omit to return all volume prims.
    """
    _, geo = geometry_at(path)
    if prim_number is not None and not 0 <= prim_number < geo.primCount():
        raise ValueError(
            f"prim_number {prim_number} is out of range. "
            f"{path} has {geo.primCount()} primitive(s)"
            f"{f' (0 to {geo.primCount() - 1})' if geo.primCount() else ''}. "
            f"Omit prim_number to return all volume prims."
        )
    candidates = (
        [geo.prim(prim_number)]
        if prim_number is not None
        else [p for p in geo.prims() if isinstance(p, (hou.Volume, hou.VDB))]
    )
    if prim_number is not None and not isinstance(candidates[0], (hou.Volume, hou.VDB)):
        raise ValueError(
            f"Primitive {prim_number} of {path} is "
            f"{candidates[0].type().name()}, not a volume. "
            f"Find which prims are volumes with prim_types from geometry_stats."
        )
    if not candidates:
        raise ValueError(
            f"{path} has no volume or VDB primitives. "
            f"Create a volume first, e.g. a vdbfrompolygons or isooffset node with create_node, "
            f"then call volume_info on that node."
        )

    return {
        "path": path,
        "count": len(candidates),
        "volumes": [_volume_entry(prim) for prim in candidates],
    }


def _volume_entry(prim: hou.Prim) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "number": prim.number(),
        "type": prim.type().name(),
        "resolution": list(prim.resolution()),
        "voxel_size": list(prim.voxelSize()),
        "bbox": bbox_dict(prim.boundingBox()),
        "values": {
            "min": float(prim.volumeMin()),
            "max": float(prim.volumeMax()),
            "average": float(prim.volumeAverage()),
        },
        "is_sdf": bool(prim.isSDF()),
        "is_height_field": bool(prim.isHeightField()),
    }
    name = prim.attribValue("name") if prim.geometry().findPrimAttrib("name") else ""
    if name:
        entry["name"] = name
    if isinstance(prim, hou.VDB):
        entry["vdb_type"] = str(prim.vdbType()).rsplit(".", 1)[-1]
        entry["active_voxels"] = prim.activeVoxelCount()
    else:
        entry["storage"] = str(prim.storageType()).rsplit(".", 1)[-1]
    return entry
