"""Geometry analysis: attribute distribution stats, group members, prim intrinsics, change over time.

geometry 모듈이 "몇 개, 어디, 무엇이 있나" 를 본다면 여기는 "어떻게 퍼져 있나,
시간에 따라 어떻게 변하나" 를 본다. SOP 전용이 아니라 SOP 결과가 있는 모든 곳
(DOP Import, SOP 레벨 솔버, OBJ 의 표시 SOP)에서 쓴다.

`attrib_stats`·`group_members`·`prim_intrinsics` 는 houdini_mcp_sop 에서 옮겨 왔다
(툴 중복 불허 - 컨텍스트를 가리지 않으므로 base 가 맡는다). 코드는 복사다.

분포는 `*AsString` 벌크 읽기 + numpy 로 줄인다 - 점 10만 개를 파이썬 루프로
돌지 않는다. 값 자체를 보내지 않고 통계·분위수·히스토그램만 보낸다.
"""

from __future__ import annotations

import math
from typing import Any, Literal, Sequence

import hou
import numpy

from houdini_mcp import tool

from ._common import bbox_dict, jsonable, resolve_geometry

MAX_BINS = 64
"""히스토그램 구간 수 상한. 더 잘게 나눠 봐야 모델이 읽지 못한다."""

MAX_RANGES = 100
MAX_INTRINSICS = 60
MAX_FRAMES = 48
"""geometry_over_time 이 한 번에 볼 프레임 수. 프레임마다 쿡하므로 상한을 둔다."""

Owner = Literal["point", "prim", "vertex", "detail"]
GroupType = Literal["point", "prim", "edge", "vertex"]

_BULK = {
    "point": ("pointCount", "pointFloatAttribValuesAsString", "pointIntAttribValuesAsString", "findPointAttrib"),
    "prim": ("primCount", "primFloatAttribValuesAsString", "primIntAttribValuesAsString", "findPrimAttrib"),
    "vertex": ("vertexCount", "vertexFloatAttribValuesAsString", "vertexIntAttribValuesAsString", "findVertexAttrib"),
}

_GROUP_TYPES = {
    "point": ("pointGroups", "findPointGroup"),
    "prim": ("primGroups", "findPrimGroup"),
    "edge": ("edgeGroups", "findEdgeGroup"),
    "vertex": ("vertexGroups", "findVertexGroup"),
}


# --------------------------------------------------------------------------
# 벌크 읽기와 통계
# --------------------------------------------------------------------------


def _find_attrib(geo: hou.Geometry, owner: str, name: str) -> hou.Attrib:
    if owner == "detail":
        attrib = geo.findGlobalAttrib(name)
        existing = [a.name() for a in geo.globalAttribs()]
    else:
        attrib = getattr(geo, _BULK[owner][3])(name)
        existing = [a.name() for a in getattr(geo, f"{owner}Attribs")()]
    if attrib is None:
        raise ValueError(
            f"No {owner} attribute {name!r}. {owner} attributes on this geometry: "
            f"{', '.join(existing) or '(none)'}. Use list_attributes to see all of them."
        )
    return attrib


def _array(geo: hou.Geometry, owner: str, attrib: hou.Attrib) -> numpy.ndarray:
    """수치 어트리뷰트를 (요소 수, 성분 수) 배열로. 바이트를 통째로 받아 꽂는다."""
    data_type = attrib.dataType()
    name = attrib.name()
    if attrib.isArrayType():
        raise ValueError(f"{name!r} is an array attribute, so no distribution can be computed. Use attribute_values.")
    if data_type == hou.attribData.Float:
        raw = getattr(geo, _BULK[owner][1])(name, hou.numericData.Float32)
        array = numpy.frombuffer(raw, dtype=numpy.float32)
    elif data_type == hou.attribData.Int:
        raw = getattr(geo, _BULK[owner][2])(name, hou.numericData.Int32)
        array = numpy.frombuffer(raw, dtype=numpy.int32)
    else:
        raise ValueError(
            f"{name!r} is a {str(data_type).rsplit('.', 1)[-1]} attribute, so no statistics can be "
            f"computed. Pass a numeric (Float/Int) attribute. Read string values with attribute_values."
        )
    size = attrib.size()
    return array.reshape(-1, max(size, 1))


DEFAULT_PERCENTILES = (5.0, 25.0, 50.0, 75.0, 95.0)


def _percentile_key(percent: float) -> str:
    """5 -> p05, 99.9 -> p99.9"""
    return f"p{int(percent):02d}" if float(percent).is_integer() else f"p{percent:g}"


def _component_stats(
    values: numpy.ndarray, index: int | None, percentiles: Sequence[float] = DEFAULT_PERCENTILES
) -> dict[str, Any]:
    finite = values[numpy.isfinite(values)]
    stats: dict[str, Any] = {"nan": int(numpy.isnan(values).sum()), "inf": int(numpy.isinf(values).sum())}
    if finite.size:
        quantiles = numpy.quantile(finite, [p / 100.0 for p in percentiles])
        stats.update({
            "min": float(finite.min()),
            "max": float(finite.max()),
            "mean": float(finite.mean()),
            "std": float(finite.std()),
            "quantiles": {_percentile_key(p): float(q) for p, q in zip(percentiles, quantiles)},
        })
    if index is not None:
        stats["index"] = index
    return stats


def _histogram(values: numpy.ndarray, bins: int) -> dict[str, Any] | None:
    finite = values[numpy.isfinite(values)]
    if not finite.size:
        return None
    low, high = float(finite.min()), float(finite.max())
    if low == high:
        return {"edges": [low, high], "counts": [int(finite.size)], "constant": True}
    counts, edges = numpy.histogram(finite, bins=bins, range=(low, high))
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts], "constant": False}


def _summarize(
    array: numpy.ndarray, bins: int, percentiles: Sequence[float] = DEFAULT_PERCENTILES
) -> dict[str, Any]:
    """성분별 통계와 히스토그램. 성분이 여럿이면 크기(L2 노름)에도 통계를 낸다."""
    count, size = array.shape
    if count == 0:
        return {"count": 0, "size": size, "components": [], "histogram": None}
    data = array.astype(numpy.float64, copy=False)
    result: dict[str, Any] = {
        "count": int(count),
        "size": int(size),
        "components": [_component_stats(data[:, i], i, percentiles) for i in range(size)],
    }
    source = numpy.linalg.norm(data, axis=1) if size > 1 else data[:, 0]
    if size > 1:
        result["magnitude"] = _component_stats(source, None, percentiles)
    result["histogram"] = _histogram(source, bins)
    return result


# --------------------------------------------------------------------------
# 툴
# --------------------------------------------------------------------------


@tool()
def attrib_stats(
    path: str,
    name: str,
    owner: Owner = "point",
    bins: int = 16,
    output: int = 0,
    frame: float | None = None,
    percentiles: list[float] | None = None,
    paths: list[str] | None = None,
    frames: list[float] | None = None,
) -> dict[str, Any]:
    """Distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count.

    Multi-component attributes (P, N, Cd, v) also get statistics of their magnitude (L2 norm).
    To look at a few raw values use attribute_values.

    To compare the same attribute across several nodes and/or frames in one call, pass
    `paths` and/or `frames`: the result is then a compact table (`rows`, one per node and
    frame: min/max/mean/std and quantiles of the value, or of the magnitude for vectors)
    without histograms. A node or frame where the attribute is missing gets an `error`
    row instead of failing the call.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        name: Attribute name. E.g. P, N, Cd, pscale, v
        owner: point / prim / vertex / detail.
        bins: Number of histogram bins. Max 64.
        output: Output port to read. Default 0. Use 1 for data on the second output, e.g. an RBD solver's constraints.
        frame: Cook and read this frame. Default: current frame.
        percentiles: Percentiles to report, 0-100. Default [5, 25, 50, 75, 95].
            E.g. [1, 50, 99, 99.9] to see outliers. Max 12.
        paths: More nodes to measure with the same settings (in addition to path). Max 16.
        frames: Frames to measure instead of `frame`. Max 48. Rows = nodes x frames, max 96.
    """
    if not 1 <= bins <= MAX_BINS:
        raise ValueError(f"bins must be between 1 and {MAX_BINS}: {bins}")
    wanted = _check_percentiles(percentiles)
    if paths or frames:
        if frame is not None and frames:
            raise ValueError("Pass either frame or frames, not both.")
        return _stats_table(path, name, owner, output, wanted, paths or [], frames or [frame])
    node, geo = resolve_geometry(path, output, frame)
    attrib = _find_attrib(geo, owner, name)
    base = {
        "path": path,
        "read_from": node.path(),
        "name": name,
        "owner": owner,
        "type": str(attrib.dataType()).rsplit(".", 1)[-1],
        "size": attrib.size(),
    }
    if frame is not None:
        base["frame"] = frame
    if owner == "detail":
        return {**base, "value": jsonable(geo.attribValue(name))}
    stats = _summarize(_array(geo, owner, attrib), bins, wanted)
    return {
        **base,
        "qualifier": attrib.qualifier() or None,
        "elements": int(getattr(geo, _BULK[owner][0])()),
        **stats,
    }


MAX_PERCENTILES = 12
MAX_PATHS = 16
MAX_ROWS = 96


def _check_percentiles(percentiles: list[float] | None) -> tuple[float, ...]:
    if not percentiles:
        return DEFAULT_PERCENTILES
    if len(percentiles) > MAX_PERCENTILES:
        raise ValueError(f"{len(percentiles)} percentiles given. Max is {MAX_PERCENTILES}.")
    bad = [p for p in percentiles if not 0 <= p <= 100]
    if bad:
        raise ValueError(f"percentiles must be between 0 and 100: {bad}. E.g. [1, 50, 99].")
    return tuple(sorted(float(p) for p in percentiles))


def _stats_table(
    path: str,
    name: str,
    owner: str,
    output: int,
    percentiles: Sequence[float],
    more_paths: list[str],
    frames: Sequence[float | None],
) -> dict[str, Any]:
    """노드 x 프레임 표. 히스토그램 없이 한 줄씩 - 여러 개를 나란히 견주기 위한 모양이다."""
    if owner == "detail":
        raise ValueError(
            "paths/frames tables need a point, prim or vertex attribute. Read detail values one node at a time."
        )
    targets = list(dict.fromkeys([path, *more_paths]))
    if len(targets) > MAX_PATHS:
        raise ValueError(f"{len(targets)} nodes given. Max is {MAX_PATHS}.")
    if len(frames) > MAX_FRAMES:
        raise ValueError(f"{len(frames)} frames given. Max is {MAX_FRAMES}; pick frames at a wider interval.")
    if len(targets) * len(frames) > MAX_ROWS:
        raise ValueError(
            f"{len(targets)} nodes x {len(frames)} frames = {len(targets) * len(frames)} rows. "
            f"Max is {MAX_ROWS}; pass fewer nodes or frames."
        )
    rows: list[dict[str, Any]] = []
    for target in targets:
        for at in frames:
            row: dict[str, Any] = {"path": target}
            if at is not None:
                row["frame"] = float(at)
            try:
                _, geo = resolve_geometry(target, output, at)
                attrib = _find_attrib(geo, owner, name)
                data = _array(geo, owner, attrib).astype(numpy.float64, copy=False)
            except ValueError as exc:
                row["error"] = str(exc)[:300]
                rows.append(row)
                continue
            row["elements"] = int(data.shape[0])
            if data.shape[0]:
                source = numpy.linalg.norm(data, axis=1) if data.shape[1] > 1 else data[:, 0]
                stats = _component_stats(source, None, percentiles)
                row.update(stats.pop("quantiles", {}))
                row.update(stats)
            rows.append(row)
    return {
        "name": name,
        "owner": owner,
        "measured": "magnitude (L2 norm) for multi-component attributes, the value otherwise",
        "rows": rows,
    }


def _fold(numbers: Sequence[int], limit: int) -> tuple[list[str], int]:
    """연속된 번호를 "a-b" 로 접는다. (접은 것, 전체 범위 수)."""
    spans: list[str] = []
    total = 0
    start = previous = None
    for number in list(numbers) + [None]:
        if start is None:
            start = previous = number
            continue
        if number is not None and number == previous + 1:
            previous = number
            continue
        total += 1
        if len(spans) < limit:
            spans.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = number
    return spans, total


@tool()
def group_members(
    path: str,
    group_name: str,
    group_type: GroupType = "point",
    max_ranges: int = 50,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """List a group's members. Consecutive indices are folded into ranges like "12-340".

    To see only group names and member counts, list_groups is lighter.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        group_name: Group name.
        group_type: point / prim / edge / vertex.
        max_ranges: Max number of ranges returned. Max 100.
        output: Output port to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    if group_type not in _GROUP_TYPES:
        raise ValueError(f"group_type must be one of {', '.join(_GROUP_TYPES)}: {group_type!r}")
    if not 1 <= max_ranges <= MAX_RANGES:
        raise ValueError(f"max_ranges must be between 1 and {MAX_RANGES}: {max_ranges}")

    _node, geo = resolve_geometry(path, output, frame)
    list_attr, find_attr = _GROUP_TYPES[group_type]
    group = getattr(geo, find_attr)(group_name)
    if group is None:
        available = [g.name() for g in getattr(geo, list_attr)()]
        others = [
            kind for kind, (_l, finder) in _GROUP_TYPES.items()
            if kind != group_type and getattr(geo, finder)(group_name) is not None
        ]
        hint = f" It exists as a {', '.join(others)} group - change group_type." if others else ""
        raise ValueError(
            f"{path} has no {group_type} group {group_name!r}.{hint} "
            f"Available {group_type} groups: {', '.join(available) or '(none)'}"
        )

    if group_type == "edge":
        edges = group.edges()
        sample = [f"p{e.points()[0].number()}-{e.points()[1].number()}" for e in edges[:max_ranges]]
        return {
            "path": path,
            "group": group_name,
            "type": group_type,
            "count": group.edgeCount(),
            "edges": sample,
            "truncated": len(edges) > len(sample),
        }

    if group_type == "point":
        numbers = [p.number() for p in group.points()]
    elif group_type == "prim":
        numbers = [p.number() for p in group.prims()]
    else:
        # 버텍스는 프림 안의 선형 번호가 아니라 (프림, 몇 번째) 로 읽힌다. 선형 번호로 센다.
        numbers = sorted(v.linearNumber() for v in group.vertices())
    spans, total = _fold(sorted(numbers), max_ranges)
    return {
        "path": path,
        "group": group_name,
        "type": group_type,
        "count": len(numbers),
        "ranges": spans,
        "truncated": total > len(spans),
    }


@tool()
def prim_intrinsics(
    path: str,
    prim_number: int = 0,
    names: list[str] | None = None,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """Read a primitive's intrinsics: area, volume, packed-geometry transform and the like.

    Intrinsics are values the primitive itself holds, not attributes (measuredarea,
    measuredvolume, packedfulltransform, typename ...), so list_attributes does not show them.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        prim_number: Index of the primitive to inspect.
        names: Intrinsic names to read. Default: all (up to 60).
        output: Output port to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    _node, geo = resolve_geometry(path, output, frame)
    count = geo.primCount()
    if not 0 <= prim_number < count:
        raise ValueError(
            f"prim_number {prim_number} is out of range. {path} has {count} primitives"
            + (f" (valid 0 to {count - 1})." if count else ".")
        )
    prim = geo.prim(prim_number)
    available = list(prim.intrinsicNames())
    wanted = list(names) if names else available[:MAX_INTRINSICS]

    values: dict[str, Any] = {}
    unknown: list[str] = []
    for key in wanted:
        if key not in available:
            unknown.append(key)
            continue
        try:
            values[key] = jsonable(prim.intrinsicValue(key))
        except hou.Error as exc:
            values[key] = f"<unreadable: {exc}>"

    result: dict[str, Any] = {
        "path": path,
        "prim": prim_number,
        "type": prim.type().name(),
        "intrinsics": values,
        "available": available,
    }
    if unknown:
        result["unknown"] = unknown
    return result


def _frame_row(geo: hou.Geometry, attribs: Sequence[str]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "bbox": bbox_dict(geo.boundingBox()),
    }
    for name in attribs:
        attrib = geo.findPointAttrib(name) or geo.findPrimAttrib(name)
        if attrib is None:
            row[name] = None
            continue
        owner = "point" if geo.findPointAttrib(name) is not None else "prim"
        try:
            array = _array(geo, owner, attrib).astype(numpy.float64)
        except ValueError as exc:
            row[name] = {"unreadable": str(exc)[:200]}
            continue
        if not array.size:
            row[name] = {"count": 0}
            continue
        magnitude = numpy.linalg.norm(array, axis=1) if array.shape[1] > 1 else array[:, 0]
        finite = magnitude[numpy.isfinite(magnitude)]
        row[name] = {
            "owner": owner,
            "min": float(finite.min()) if finite.size else None,
            "max": float(finite.max()) if finite.size else None,
            "mean": float(finite.mean()) if finite.size else None,
            "nan": int(numpy.isnan(array).sum()),
        }
    volume_count = geo.countPrimType(hou.primType.Volume) + geo.countPrimType(hou.primType.VDB)
    if volume_count:
        has_name = geo.findPrimAttrib("name") is not None
        row["volumes"] = []
        for prim in geo.iterPrims():
            if prim.type() not in (hou.primType.Volume, hou.primType.VDB):
                continue
            entry: dict[str, Any] = {"name": prim.attribValue("name") if has_name else None}
            for key, method in (("min", "volumeMin"), ("max", "volumeMax"), ("mean", "volumeAverage")):
                getter = getattr(prim, method, None)
                if getter is not None:
                    try:
                        entry[key] = float(getter())
                    except hou.Error:
                        pass
            row["volumes"].append(entry)
            if len(row["volumes"]) >= 4:
                break
    return row


@tool()
def geometry_over_time(
    path: str,
    frames: list[float],
    attribs: list[str] | None = None,
    output: int = 0,
) -> dict[str, Any]:
    """Track element counts, bounding box, attribute ranges and NaNs across several frames at once.

    Use it to check numerically that an animation or SOP-level simulation behaves over time:
    it flags frames where the point count jumps, the bounding box explodes, or velocity (v)
    gets NaNs. The user's current frame is not changed. Simulations cook from the earlier
    frames, so the first call can be slow. To look at it visually use viewport_sequence.

    Attributes are looked up on points first, then on primitives. Vectors are reduced to
    their magnitude (L2). If volume primitives exist, the value ranges of the first 4 are included.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        frames: Frames to inspect. Max 48. E.g. [1, 12, 24, 48]
        attribs: Attributes whose ranges to report. Default ["v"] (if present). E.g. ["v", "pscale", "density"]
        output: Output port to read. Default 0.
    """
    if not frames:
        raise ValueError("frames is empty. E.g. [1, 12, 24]")
    if len(frames) > MAX_FRAMES:
        raise ValueError(f"{len(frames)} frames given. Max is {MAX_FRAMES}; pick frames at a wider interval.")
    wanted = list(attribs) if attribs is not None else ["v"]
    rows = []
    for frame in frames:
        node, geo = resolve_geometry(path, output, float(frame))
        rows.append({"frame": float(frame), **_frame_row(geo, wanted)})

    flags: list[str] = []
    for previous, current in zip(rows, rows[1:]):
        if previous["points"] and current["points"] > previous["points"] * 4:
            flags.append(f"Frame {current['frame']:g}: point count jumped {previous['points']} -> {current['points']}")
        size_prev = previous["bbox"]["size"]
        size_now = current["bbox"]["size"]
        if size_prev and size_now and max(size_prev) > 0 and max(size_now) > max(size_prev) * 10:
            flags.append(f"Frame {current['frame']:g}: bounding box grew more than 10x (possible explosion)")
    for row in rows:
        for name in wanted:
            value = row.get(name)
            if isinstance(value, dict) and value.get("nan"):
                flags.append(f"Frame {row['frame']:g}: {name} has {value['nan']} NaN values")
            if isinstance(value, dict) and value.get("max") is not None and not math.isfinite(value["max"]):
                flags.append(f"Frame {row['frame']:g}: {name} has infinite values")
    return {
        "path": path,
        "read_from": node.path(),
        "attribs": wanted,
        "frames": rows,
        "flags": flags,
    }
