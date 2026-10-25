"""Shared helper 2 for the whole pack - reads the state of a cooked sim.

The side that builds the scene is in `_common.py`. This is **read-only**.

1. **Reading sim state** - summarizes `hou.DopSimulation` / `hou.DopObject` / records.
2. **Field statistics** - compresses volume fields into statistics. The voxel
   arrays are not exported as is.
3. **Frame advance and divergence detection** - advances one frame at a time, records
   the state each frame, and catches values that blow up or become NaN.

Confirmed by measurement (Houdini 22.0.368):

- `hou.DopSimulation.setTime` raises `hou.PermissionError` on a sim owned by a
  dopnet. Advancing frames is correctly done with `hou.setFrame` + `dopnet.cook()`.
- `hou.DopObject.geometry()` is in **object space**. The world position comes from
  `transform()`. For objects without geometry, such as smoke, it is None.
- Rigid bodies have no point velocity (`v`). The velocity is in `vel` / `angvel` of the
  Position subdata (RBD_State).
- If NaN gets mixed into a field, `hou.Volume.volumeAverage()` returns NaN, and if Inf
  gets mixed in, `volumeMax()` returns Inf. Divergence can be caught without reading
  every voxel into numpy.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable, Sequence

import hou
import numpy

# --------------------------------------------------------------------------
# Reading sim state
# --------------------------------------------------------------------------

# Temporary fields the solver uses internally. If mixed into the statistics, they are not read.
_TEMP_FIELD_PREFIX = "__tempfield"

_FIELD_TYPES = ("ScalarField", "VectorField", "IndexField", "MatrixField")


def is_field(data: hou.DopData) -> bool:
    return any(kind in data.dataType() for kind in _FIELD_TYPES)


def field_names(obj: hou.DopObject, include_temp: bool = False) -> list[str]:
    """Field names this object has. Temporary fields are excluded by default."""
    names = []
    for name, data in obj.subData().items():
        if not include_temp and name.startswith(_TEMP_FIELD_PREFIX):
            continue
        if is_field(data):
            names.append(name)
    return sorted(names)


def record_dict(record: hou.DopRecord | None) -> dict[str, Any]:
    """DopRecord as a JSON-serializable dict. Fields that cannot be read are skipped."""
    if record is None:
        return {}
    out: dict[str, Any] = {}
    for name in record.fieldNames():
        try:
            value = record.field(name)
        except (hou.Error, TypeError):
            continue
        out[name] = _jsonable(value)
    return out


def _jsonable(value: Any) -> Any:
    if isinstance(value, (hou.Vector2, hou.Vector3, hou.Vector4)):
        return [float(v) for v in value]
    if isinstance(value, hou.Matrix4):
        return [float(v) for row in value.asTupleOfTuples() for v in row]
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def memory_of(data: hou.DopData) -> int:
    """Bytes used by DOP data. The memusage of a Basic record."""
    try:
        record = data.record("Basic")
    except hou.Error:
        return 0
    if record is None:
        return 0
    try:
        return int(record.field("memusage"))
    except (hou.Error, TypeError, ValueError):
        return 0


def object_summary(obj: hou.DopObject, with_fields: bool = True) -> dict[str, Any]:
    """Summary of one sim object. Does not hand over the point coordinates whole."""
    geo = obj.geometry()
    transform = obj.transform()
    translate = transform.extractTranslates()
    options = record_dict(obj.options())

    summary: dict[str, Any] = {
        "name": obj.name(),
        "objid": obj.objid(),
        "data_type": obj.dataType(),
        "world_position": [float(v) for v in translate],
        "memory_bytes": memory_of(obj),
        "affectors": options.get("affectors", ""),
        "groups": options.get("groups", ""),
        "creator": _creator_path(obj),
        "source_type": creator_type(obj),
    }
    if geo is not None:
        summary["points"] = geo.pointCount()
        summary["prims"] = geo.primCount()
        summary["bbox_local"] = _bbox(geo.boundingBox())
    else:
        # An object that has fields instead of geometry, like a smoke or FLIP container.
        summary["points"] = None
        summary["prims"] = None
    if with_fields:
        summary["fields"] = field_names(obj)
    return summary


def _creator_path(data: hou.DopData) -> str:
    basic = record_dict(data.record("Basic"))
    return str(basic.get("creator", ""))


# Object types for which not moving is normal. Do not warn that a collider is standing still.
PASSIVE_TYPES = ("staticobject", "terrainobject")


def creator_type(obj: hou.DopObject) -> str:
    """Type of the DOP node that made this object.

    creator points **inside** a DOP node, like `/obj/sim/ground_static/emptyobject1`.
    What we want to know is the type of its parent, ground_static.
    """
    path = _creator_path(obj)
    if not path:
        return ""
    node = hou.node(path.rsplit("/", 1)[0])
    return node.type().name() if node is not None else ""


def _bbox(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    if not bbox.isValid():
        return {"min": [], "max": [], "size": []}
    minvec, maxvec, size = bbox.minvec(), bbox.maxvec(), bbox.sizevec()
    return {
        "min": [minvec[0], minvec[1], minvec[2]],
        "max": [maxvec[0], maxvec[1], maxvec[2]],
        "size": [size[0], size[1], size[2]],
    }


# --------------------------------------------------------------------------
# Field statistics
# --------------------------------------------------------------------------


def field_volumes(obj: hou.DopObject, name: str) -> list[hou.Volume]:
    """Volume prims of a field. One for a scalar, three for a vector (MAC staggered)."""
    if name not in obj.subData():
        raise ValueError(
            f"{obj.name()} has no field {name!r}. "
            f"Existing fields: {', '.join(field_names(obj)) or '(none)'}"
        )
    geo = obj.fieldGeometry(name)
    if geo is None:
        raise ValueError(
            f"{name!r} on {obj.name()} is not a volume field "
            f"({obj.findSubData(name).dataType()}). "
            f"Check the field kinds with list_dop_fields."
        )
    return [prim for prim in geo.prims() if isinstance(prim, hou.Volume)]


def cheap_stats(volume: hou.Volume) -> dict[str, Any]:
    """Statistics obtained without reading voxels in Python. Counted in one go on the C++ side.

    If NaN is mixed in, average comes out NaN; if Inf is mixed in, max comes out Inf (measured).
    So divergence can be caught from just these three values.
    """
    low, high, avg = volume.volumeMin(), volume.volumeMax(), volume.volumeAverage()
    resolution = volume.resolution()
    return {
        "resolution": [int(v) for v in resolution],
        "voxels": int(resolution[0]) * int(resolution[1]) * int(resolution[2]),
        "min": _finite(low),
        "max": _finite(high),
        "mean": _finite(avg),
        "finite": math.isfinite(low) and math.isfinite(high) and math.isfinite(avg),
    }


def _finite(value: float) -> Any:
    """Turn NaN/Inf, which cannot go out as JSON, into strings. Does not discard information."""
    return float(value) if math.isfinite(value) else str(float(value))


def deep_stats(volume: hou.Volume, bins: int = 16) -> dict[str, Any]:
    """Take the voxels as numpy and go as far as a histogram. Expensive on a large field.

    Takes the bytes whole with `allVoxelsAsString` and drops them in with `numpy.frombuffer`.
    Building a Python tuple with `allVoxels()` takes several seconds for a million voxels.
    """
    stats = cheap_stats(volume)
    raw = volume.allVoxelsAsString()
    array = numpy.frombuffer(raw, dtype=numpy.float32)
    nan_count = int(numpy.isnan(array).sum())
    inf_count = int(numpy.isinf(array).sum())
    finite = array[numpy.isfinite(array)]

    stats["nan_voxels"] = nan_count
    stats["inf_voxels"] = inf_count
    stats["nonzero_voxels"] = int(numpy.count_nonzero(finite))
    if finite.size:
        data = finite.astype(numpy.float64, copy=False)
        quantiles = numpy.quantile(data, [0.05, 0.5, 0.95])
        stats["std"] = float(data.std())
        stats["quantiles"] = {
            "p05": float(quantiles[0]),
            "p50": float(quantiles[1]),
            "p95": float(quantiles[2]),
        }
        stats["histogram"] = _histogram(data, bins)
    return stats


def _histogram(values: numpy.ndarray, bins: int) -> dict[str, Any]:
    low, high = float(values.min()), float(values.max())
    if low == high:
        return {"edges": [low, high], "counts": [int(values.size)], "constant": True}
    counts, edges = numpy.histogram(values, bins=bins, range=(low, high))
    return {
        "edges": [float(e) for e in edges],
        "counts": [int(c) for c in counts],
        "constant": False,
    }


def point_health(geo: hou.Geometry | None) -> dict[str, Any] | None:
    """Soundness of point coordinates and velocity. Taken through bulk accessors and inspected with numpy."""
    if geo is None or geo.pointCount() == 0:
        return None
    health: dict[str, Any] = {}
    positions = _bulk_point(geo, "P")
    if positions is not None:
        finite = numpy.isfinite(positions).all()
        health["position_finite"] = bool(finite)
        if finite:
            health["max_distance"] = float(numpy.linalg.norm(positions, axis=1).max())
    velocities = _bulk_point(geo, "v")
    if velocities is not None:
        finite = numpy.isfinite(velocities).all()
        health["velocity_finite"] = bool(finite)
        if finite:
            health["max_speed"] = float(numpy.linalg.norm(velocities, axis=1).max())
    return health or None


def body_health(obj: hou.DopObject) -> dict[str, Any] | None:
    """Velocity of an object without point velocity, such as a rigid body. Read from the Position subdata.

    For a rigid body the geometry does not move and only the transform changes. So there is
    no point velocity (`v`), and the velocity is in `vel` and `angvel` of the Position
    subdata (RBD_State / SIM_Motion) (measured). Without looking at this, a rigid body flying off is missed.
    """
    position = obj.findSubData("Position")
    if position is None:
        return None
    try:
        record = position.options()
    except hou.Error:
        return None
    if record is None:
        return None

    health: dict[str, Any] = {}
    for field, key in (("vel", "body_speed"), ("angvel", "body_spin")):
        try:
            value = record.field(field)
        except (hou.Error, TypeError):
            continue
        components = [float(v) for v in value]
        if all(math.isfinite(v) for v in components):
            health[key] = math.sqrt(sum(v * v for v in components))
        else:
            health[f"{key}_finite"] = False
    return health or None


def _bulk_point(geo: hou.Geometry, name: str) -> numpy.ndarray | None:
    attrib = geo.findPointAttrib(name)
    if attrib is None or attrib.dataType() != hou.attribData.Float:
        return None
    raw = geo.pointFloatAttribValuesAsString(name, hou.numericData.Float32)
    array = numpy.frombuffer(raw, dtype=numpy.float32)
    size = attrib.size()
    return array.reshape(-1, size) if size > 1 else array.reshape(-1, 1)


# --------------------------------------------------------------------------
# Frame advance and divergence detection
# --------------------------------------------------------------------------


def frame_state(dopnet: hou.Node, deep: bool = False) -> dict[str, Any]:
    """Sim state at the current frame. Per-object element counts and field statistics."""
    sim = dopnet.simulation()
    objects = []
    for obj in sim.objects():
        source_type = creator_type(obj)
        entry: dict[str, Any] = {
            "name": obj.name(),
            "objid": obj.objid(),
            "source_type": source_type,
            "passive": source_type in PASSIVE_TYPES,
            "memory_bytes": memory_of(obj),
        }
        geo = obj.geometry()
        health: dict[str, Any] = {}
        if geo is not None:
            entry["points"] = geo.pointCount()
            entry["prims"] = geo.primCount()
            bbox = geo.boundingBox()
            if bbox.isValid():
                # Cloth and particles move by points, not by transform. Look at motion via the center.
                entry["geometry_center"] = [round(float(v), 6) for v in bbox.center()]
            health.update(point_health(geo) or {})
        health.update(body_health(obj) or {})
        if health:
            entry["health"] = health
        translate = obj.transform().extractTranslates()
        entry["world_position"] = [round(float(v), 6) for v in translate]

        fields = {}
        for name in field_names(obj):
            try:
                volumes = field_volumes(obj, name)
            except (ValueError, hou.Error):
                continue
            if not volumes:
                continue
            stats = [deep_stats(v) if deep else cheap_stats(v) for v in volumes]
            fields[name] = stats[0] if len(stats) == 1 else {"components": stats}
        if fields:
            entry["fields"] = fields
        objects.append(entry)

    return {
        "sim_time": round(float(sim.time()), 6),
        "memory_bytes": int(sim.memoryUsage()),
        "objects": objects,
    }


def divergence_warnings(state: dict[str, Any], speed_limit: float) -> list[str]:
    """Find signs of divergence in this frame. Values that are not finite or too fast.

    It is normal for a sim to blow up; knowing that it blew up is everything.
    """
    warnings: list[str] = []
    for entry in state["objects"]:
        name = entry["name"]
        health = entry.get("health", {})
        if health.get("position_finite") is False:
            warnings.append(f"{name}: point positions contain NaN or infinity")
        if health.get("velocity_finite") is False:
            warnings.append(f"{name}: point velocities contain NaN or infinity")
        if health.get("body_speed_finite") is False:
            warnings.append(f"{name}: rigid body velocity is NaN or infinity")
        if health.get("body_spin_finite") is False:
            warnings.append(f"{name}: rigid body angular velocity is NaN or infinity")
        for key, label in (("max_speed", "point speed"), ("body_speed", "body speed")):
            speed = health.get(key)
            if speed is not None and speed > speed_limit:
                warnings.append(
                    f"{name}: max {label} {speed:.1f} exceeds {speed_limit:.0f}"
                )
        for field, stats in entry.get("fields", {}).items():
            parts = stats.get("components", [stats])
            for index, part in enumerate(parts):
                if not part.get("finite", True):
                    suffix = f"[{index}]" if len(parts) > 1 else ""
                    warnings.append(
                        f"{name}.{field}{suffix}: field values are not finite "
                        f"(min={part['min']}, max={part['max']}, mean={part['mean']})"
                    )
    return warnings


def run_frames(
    dopnet: hou.Node,
    start: int,
    end: int,
    deep: bool = False,
    speed_limit: float = 1.0e5,
    on_frame: Callable[[int, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Advance one frame at a time and record the state each frame.

    `hou.DopSimulation.setTime` is rejected on a sim owned by a dopnet, so
    we go with `hou.setFrame` + `dopnet.cook()` (measured). A sim depends on the
    previous frame, so it runs sequentially without skipping.

    When done, the original frame is restored, so as not to leave the
    user's timeline moved.
    """
    original_frame = hou.frame()
    frames: list[dict[str, Any]] = []

    try:
        for frame in range(start, end + 1):
            hou.setFrame(frame)
            began = time.perf_counter()
            cook_errors: list[str] = []
            try:
                dopnet.cook()
            except hou.Error as exc:
                cook_errors.append(str(exc))
            elapsed = time.perf_counter() - began
            cook_errors.extend(dopnet.errors())
            record = frame_record(dopnet, frame, elapsed, cook_errors, deep, speed_limit)
            frames.append(record)
            if on_frame is not None:
                on_frame(frame, record)
    finally:
        hou.setFrame(original_frame)

    return summarize(frames)


def frame_record(
    dopnet: hou.Node,
    frame: int,
    elapsed: float,
    cook_errors: list[str],
    deep: bool = False,
    speed_limit: float = 1.0e5,
) -> dict[str, Any]:
    """Record of one already-cooked frame. Shared by run_frames and the Dynamics ROP bake."""
    state = frame_state(dopnet, deep=deep)
    record: dict[str, Any] = {
        "frame": frame,
        "cook_seconds": round(elapsed, 4),
        "sim_time": state["sim_time"],
        "memory_bytes": state["memory_bytes"],
        "objects": state["objects"],
    }
    warnings = divergence_warnings(state, speed_limit)
    if warnings:
        record["divergence"] = warnings
    if cook_errors:
        record["errors"] = list(cook_errors)
    return record


def summarize(frames: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Frame record list as a report. Attaches the first error frame and a summary."""
    first = next((f for f in frames if f.get("errors")), None)
    return {
        "frames": list(frames),
        "first_error_frame": first["frame"] if first else None,
        "first_errors": first["errors"] if first else [],
        "summary": _run_summary(frames),
    }


def _run_summary(frames: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summary to take in at a glance for the frame records. Total time, memory growth, first divergence."""
    if not frames:
        return {"frames": 0}
    total = sum(f["cook_seconds"] for f in frames)
    slowest = max(frames, key=lambda f: f["cook_seconds"])
    first_diverged = next((f["frame"] for f in frames if "divergence" in f), None)
    memory = [f["memory_bytes"] for f in frames]
    counts = _element_trend(frames)
    return {
        "frames": len(frames),
        "total_cook_seconds": round(total, 3),
        "mean_cook_seconds": round(total / len(frames), 4),
        "slowest_frame": {
            "frame": slowest["frame"],
            "cook_seconds": slowest["cook_seconds"],
        },
        "memory_bytes": {"start": memory[0], "end": memory[-1], "growth": memory[-1] - memory[0]},
        "first_divergence_frame": first_diverged,
        "element_trend": counts,
        "field_trend": _field_trend(frames),
    }


def _element_trend(frames: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """How each object's point count and world position changed.

    Point count alone is not enough. For a rigid body, an unchanged point count is normal, and whether it moved can
    only be known from the transform (world position). Cloth (Vellum) is the opposite: the transform stays and the points
    move, so the geometry center is also looked at. For particles and FLIP, the point count must grow for the source to have taken.
    """
    trend: dict[str, dict[str, Any]] = {}
    for record in frames:
        for entry in record["objects"]:
            slot = trend.setdefault(
                entry["name"],
                {"points": [], "positions": [], "centers": [], "passive": entry.get("passive", False)},
            )
            if entry.get("points") is not None:
                slot["points"].append(entry["points"])
            slot["positions"].append(entry.get("world_position", [0.0, 0.0, 0.0]))
            if entry.get("geometry_center") is not None:
                slot["centers"].append(entry["geometry_center"])

    for slot in trend.values():
        series = slot.pop("points")
        positions = slot.pop("positions")
        centers = slot.pop("centers")
        if series:
            slot["points"] = {"start": series[0], "end": series[-1], "max": max(series)}
        first, last = positions[0], positions[-1]
        travel = [round(b - a, 6) for a, b in zip(first, last)]
        slot["travel"] = travel
        moved = any(abs(v) > 1e-6 for v in travel)
        if len(centers) > 1:
            shift = [round(b - a, 6) for a, b in zip(centers[0], centers[-1])]
            slot["geometry_shift"] = shift
            moved = moved or any(abs(v) > 1e-6 for v in shift)
        slot["moved"] = moved
    return trend


def _field_trend(frames: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """How each field's max value changed over the frames.

    A smoke/pyro container has a fixed voxel count, so `element_trend` cannot tell whether the source
    is feeding. Instead, look at whether density max rises from 0.
    For vector fields, the largest component value is used.
    """
    trend: dict[str, list[float]] = {}
    for record in frames:
        for entry in record["objects"]:
            for field, stats in entry.get("fields", {}).items():
                parts = stats.get("components", [stats])
                values = [p["max"] for p in parts if isinstance(p.get("max"), float)]
                if not values:
                    continue
                trend.setdefault(f"{entry['name']}.{field}", []).append(max(values))

    out: dict[str, dict[str, Any]] = {}
    for key, series in trend.items():
        # A field that is all 0 is not used yet and would only clutter the list.
        if not any(series):
            continue
        out[key] = {
            "start": series[0],
            "end": series[-1],
            "max": max(series),
            "series": [round(v, 6) for v in series],
        }
    return out
