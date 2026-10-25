"""Shared helpers for the CHOP pack (node/track resolution, bulk sample reads, build, analysis). No tools here.

Four groups of helpers are collected here.

1. **Node, track and parameter resolution** - take a path and fetch the CHOP and its
   tracks. Forces a cook and, on failure, passes the node error through as is.
2. **Bulk sample reading** - one `hou.Track.allSamples()` call returns a tuple that is
   loaded into numpy. Measured: 1/360 of a Python loop on 240 samples. Unlike geometry,
   CHOPs have no byte-buffer path (`*AsString` family), so `numpy.asarray` is the only
   bulk path.
3. **Assembly and reporting** - create and wire CHOPs, cook them and return a channel
   summary.
4. **Analysis** - the reason this pack exists. Instead of sample lists it produces
   statistics, spikes, flat ranges, loop verdicts and sparklines. All of it is a line or
   two of numpy.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from typing import Any, Sequence

import hou

from houdini_mcp import codeguard
import numpy

SPARKLINE_POINTS = 48
"""Default number of sparkline points. Small enough for a model to read, large enough to keep the shape."""

SPIKE_THRESHOLD = 6.0
"""Default spike threshold. How many multiples of the MAD of adjacent-sample differences still count as normal."""

LOOP_TOLERANCE = 0.01
"""Default loop tolerance, as a ratio of the value range."""

INTERPOLATIONS = ("constant", "linear", "cubic", "bezier", "ease")
"""Interpolations to put on keys. Houdini expresses interpolation as a channel expression such as `linear()`.

Shared by transfer and bake. Putting it in one and importing it would break module isolation -
that would defeat the reason register_pack loads modules separately.
"""


# --------------------------------------------------------------------------
# Node, track and parameter resolution
# --------------------------------------------------------------------------


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network first with list_children."
        )
    return node


def require_chop(path: str) -> hou.ChopNode:
    """Get a CHOP node. Otherwise fail and say what to pass instead."""
    node = require_node(path)
    if not isinstance(node, hou.ChopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a CHOP. "
            f"Pass a CHOP path, e.g. /obj/motion/noise_shake. "
            f'If no CHOP network exists yet, create one first with create_node(node_type="chopnet").'
        )
    return node


def require_chop_parent(path: str) -> hou.Node:
    """Check that the node is a network that can hold CHOPs."""
    node = require_node(path)
    if node.childTypeCategory() != hou.chopNodeTypeCategory():
        raise ValueError(
            f"Cannot create CHOPs inside {path} "
            f"(it is a {node.childTypeCategory().name()} network). "
            f'Create a CHOP network with create_node(node_type="chopnet") and pass its path.'
        )
    return node


def resolve_parm(ref: str) -> hou.Parm:
    """Resolve a reference of the form `/obj/box/tx` or `/obj/box:tx` to a parameter.

    CHOP channel names use the `node:parm` form, so both are accepted.
    """
    if not ref.startswith("/"):
        raise ValueError(
            f"A parameter reference must be an absolute path: {ref!r}. "
            f"Append the parameter name to the node path, e.g. /obj/box/tx."
        )
    candidate = ref.rsplit(":", 1)
    path = "/".join(candidate) if len(candidate) == 2 else ref

    parm = hou.parm(path)
    if parm is not None:
        return parm

    tuple_parm = hou.parmTuple(path)
    if tuple_parm is not None:
        components = ", ".join(p.path() for p in tuple_parm)
        raise ValueError(
            f"{ref!r} is a vector parameter. Pass a component path instead: {components}"
        )

    node_path, _, parm_name = path.rpartition("/")
    node = hou.node(node_path)
    if node is None:
        raise ValueError(
            f"Node {node_path!r} from {ref!r} was not found. "
            f"Check the node path first with find_nodes."
        )
    names = sorted(p.name() for p in node.parms())
    raise ValueError(
        f"{node_path} has no parameter {parm_name!r}. "
        f"Check with list_parms. Some existing ones: {', '.join(names[:12])}"
    )


def cooked_tracks(node: hou.ChopNode, output_index: int = 0) -> tuple[hou.Track, ...]:
    """Cook a CHOP and fetch its tracks.

    `tracks()` cooks by default and raises if the cook fails. Here that is re-raised together
    with the node error so the model knows what to fix.
    """
    try:
        return tuple(node.tracks(output_index))
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
            f"Fix the parameters and input connections, then call again."
        ) from exc


def pick_tracks(
    node: hou.ChopNode, channels: Sequence[str] | None, output_index: int = 0
) -> list[hou.Track]:
    """Pick tracks by name; all of them if omitted. For an unknown name, list the available ones."""
    tracks = cooked_tracks(node, output_index)
    if not tracks:
        raise ValueError(
            f"{node.path()} has no channels. Check that its input is connected "
            f"and that the scope parameter does not filter out every channel."
        )
    if channels is None:
        return list(tracks)

    by_name = {track.name(): track for track in tracks}
    picked = []
    for name in channels:
        track = by_name.get(name)
        if track is None:
            raise ValueError(
                f"{node.path()} has no channel {name!r}. "
                f"Available channels: {', '.join(by_name) or '(none)'}"
            )
        picked.append(track)
    return picked


def track_values(track: hou.Track) -> numpy.ndarray:
    """All samples of a track as a numpy array.

    `allSamples()` gives a tuple of Python floats - CHOPs have no byte-buffer path like
    the geometry `*AsString` family. Still, it is one C++ call, which is measured 360x faster
    than calling `evalAtSample` per sample.
    """
    return numpy.asarray(track.allSamples(), dtype=numpy.float64)


def frame_axis(node: hou.ChopNode, count: int) -> tuple[float, float]:
    """(start frame, step) that maps a sample index to a frame.

    `samplesToFrame` is linear, so call it twice to get the slope. Calling it per
    sample would itself be a Python loop.
    """
    start = float(node.samplesToFrame(0))
    if count < 2:
        return start, 1.0
    return start, float(node.samplesToFrame(1)) - start


def frame_of(index: float, start: float, step: float) -> float:
    """One sample index to a frame."""
    return round(float(start + index * step), 6)


def frames_of(indices: numpy.ndarray, start: float, step: float) -> list[float]:
    """A sample index array to a list of frames."""
    return [frame_of(index, start, step) for index in indices]


# --------------------------------------------------------------------------
# Assembly and reporting
# --------------------------------------------------------------------------


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say in English what this node is for, "
            "concretely, e.g. 'Lag camera shake, 0.2s attack'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """Set the comment and make it visible in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """Skip values that are None. Vectors are set through the parmTuple."""
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            codeguard.check_parm_value(parm, value)
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            names = sorted(p.name() for p in node.parms())
            close = difflib.get_close_matches(name, names, n=5)
            hint = f" Similar names: {', '.join(close)}." if close else ""
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}.{hint} "
                f"See the full list with list_parms."
            )
        for component, item in zip(tuple_parm, value):
            codeguard.check_parm_value(component, item)
        tuple_parm.set(tuple(value))


def build(
    parent: hou.Node,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    inputs: Sequence[hou.ChopNode] = (),
) -> hou.ChopNode:
    """Create a node in a CHOP network and wire it.

    Sets the comment and makes it visible in the network view, and moves the display flag to
    the new node, because the new node becomes the end of the chain. CHOPs have no render flag.
    """
    require_comment(comment)
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} CHOP in {parent.path()}. "
            f"Check with list_node_types that it is a type in the CHOP category. ({exc})"
        ) from exc

    for index, upstream in enumerate(inputs):
        node.setInput(index, upstream)

    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # Layout has no effect on the result. Do not fail the tool if it fails.
        pass
    node.setDisplayFlag(True)
    return node


def channel_brief(node: hou.ChopNode, track: hou.Track) -> dict[str, Any]:
    """One-line channel summary. Only enough for a list - the full analysis is channel_stats."""
    values = track_values(track)
    brief: dict[str, Any] = {"name": track.name(), "samples": int(values.size)}
    if values.size:
        finite = values[numpy.isfinite(values)]
        brief.update(
            {
                "first": float(values[0]),
                "last": float(values[-1]),
                "min": float(finite.min()) if finite.size else None,
                "max": float(finite.max()) if finite.size else None,
                "std": float(finite.std()) if finite.size else None,
            }
        )
        if finite.size != values.size:
            brief["non_finite"] = int(values.size - finite.size)
    return brief


def node_report(
    node: hou.ChopNode, extra: dict[str, Any] | None = None, output_index: int = 0
) -> dict[str, Any]:
    """Cook the created node and return it with a channel summary.

    This is what manipulation tools return instead of `{"ok": true}`. The model must be able
    to tell from the std whether the filter actually took effect.
    """
    tracks = cooked_tracks(node, output_index)
    count = tracks[0].numSamples() if tracks else 0
    start, step = frame_axis(node, count)
    return {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "sample_rate": float(node.sampleRate()),
        "samples": int(count),
        "frame_range": [start, round(start + max(count - 1, 0) * step, 6)],
        "channel_count": len(tracks),
        "channels": [channel_brief(node, track) for track in tracks],
        "warnings": list(node.warnings()),
        **(extra or {}),
    }


# --------------------------------------------------------------------------
# Analysis - the reason this pack exists
# --------------------------------------------------------------------------


def sparkline(values: numpy.ndarray, points: int = SPARKLINE_POINTS) -> list[float]:
    """An evenly spaced reduction of the array. Keeps the shape and shrinks the size."""
    if values.size <= points:
        return [round(float(v), 6) for v in values]
    index = numpy.linspace(0, values.size - 1, points).round().astype(numpy.int64)
    return [round(float(v), 6) for v in values[index]]


def spike_indices(
    values: numpy.ndarray, threshold: float = SPIKE_THRESHOLD
) -> tuple[numpy.ndarray, numpy.ndarray]:
    """Indices of spiking samples and their scores.

    Judged against the median absolute deviation (MAD) of adjacent-sample differences. With
    the mean and standard deviation, the spike itself would raise the reference and hide itself.
    For channels close to constant the MAD becomes 0, so it falls back to the mean deviation.

    The reference **needs a floor.** For channels close to linear the MAD drops to the
    floating-point error level (1e-17), and then meaningless last-digit errors are all caught
    as spikes - a false detection confirmed by measurement. Changes smaller than 1e-9 of the
    signal magnitude are numerically meaningless, so cut off there.

    If difference j is large, the value jumped at sample j+1. So the index is shifted by one.
    """
    if values.size < 3:
        return numpy.empty(0, dtype=numpy.int64), numpy.empty(0)

    diff = numpy.diff(values)
    deviation = numpy.abs(diff - numpy.median(diff))
    mad = 1.4826 * float(numpy.median(deviation))
    # If the MAD is exactly 0 (at least half of the steps are equal), fall back to the mean deviation. The mean
    # is pulled up by the spikes themselves, so use it only as a last resort.
    floor = 1e-9 * max(float(numpy.abs(values).max()), 1.0)
    scale = max(mad if mad > 0.0 else float(deviation.mean()), floor)

    score = deviation / scale
    hits = numpy.flatnonzero(score > threshold)
    return hits + 1, score[hits]


def still_runs(
    values: numpy.ndarray, tolerance: float, min_length: int = 3
) -> list[tuple[int, int]]:
    """(begin, end) sample indices of consecutive ranges where the change is within tolerance.

    Only finds the boundaries of the boolean array produced by `numpy.diff`. Does not walk
    the samples in Python.
    """
    if values.size < 2:
        return []
    flat = numpy.abs(numpy.diff(values)) <= tolerance
    if not flat.any():
        return []

    # Padding the boundaries with False makes the rising/falling edges the start and end of a range.
    padded = numpy.concatenate(([False], flat, [False]))
    edges = numpy.flatnonzero(padded[1:] != padded[:-1])
    runs = []
    for begin, end in zip(edges[0::2], edges[1::2]):
        # diff indices begin..end-1 are flat = samples begin..end have the same value.
        if end - begin + 1 >= min_length:
            runs.append((int(begin), int(end)))
    return runs


def loop_verdict(
    values: numpy.ndarray, tolerance: float = LOOP_TOLERANCE
) -> dict[str, Any]:
    """Judge from the actual values whether it loops.

    Two things are checked: whether the value returns to its place (position continuity), and
    whether the incoming slope equals the outgoing slope (velocity continuity). If only the
    value matches and the slopes differ, it looks kinked at the join.

    The tolerance is a ratio of the value range. Applying the same absolute value to a channel
    with amplitude 100 and one with 0.01 makes one always pass and the other always fail.
    """
    if values.size < 3:
        return {
            "loops": False,
            "reason": "Fewer than 3 samples; cannot judge.",
        }

    finite = values[numpy.isfinite(values)]
    if finite.size != values.size:
        return {
            "loops": False,
            "reason": f"{values.size - finite.size} NaN/inf samples found. "
            f'Locate them with channel_stats(sections=["spikes"]).',
        }

    span = float(values.max() - values.min())
    scale = span if span > 0.0 else max(abs(float(values[0])), 1.0)

    value_gap = float(abs(values[-1] - values[0]))
    slope_in = float(values[1] - values[0])
    slope_out = float(values[-1] - values[-2])
    slope_gap = abs(slope_out - slope_in)

    value_ratio = value_gap / scale
    slope_ratio = slope_gap / scale
    value_ok = value_ratio <= tolerance
    slope_ok = slope_ratio <= tolerance

    reasons = []
    if not value_ok:
        reasons.append(
            f"Last value differs from the first by {value_gap:.6g} "
            f"({value_ratio * 100:.2f}% of the value range)"
        )
    if not slope_ok:
        reasons.append(
            f"Incoming slope {slope_in:.6g} and outgoing slope {slope_out:.6g} "
            f"differ ({slope_ratio * 100:.2f}% of the value range)"
        )

    return {
        "loops": value_ok and slope_ok,
        "value_continuous": value_ok,
        "slope_continuous": slope_ok,
        "first": float(values[0]),
        "last": float(values[-1]),
        "value_gap": value_gap,
        "value_gap_ratio": value_ratio,
        "slope_in": slope_in,
        "slope_out": slope_out,
        "slope_gap": slope_gap,
        "slope_gap_ratio": slope_ratio,
        "tolerance": tolerance,
        "reason": "; ".join(reasons)
        or "First and last samples are continuous in both value and slope.",
    }


def analyze(
    values: numpy.ndarray,
    start_frame: float,
    frame_step: float,
    *,
    spike_threshold: float = SPIKE_THRESHOLD,
    still_tolerance: float | None = None,
    still_min_frames: int = 3,
    loop_tolerance: float = LOOP_TOLERANCE,
    sparkline_points: int = SPARKLINE_POINTS,
) -> dict[str, Any]:
    """Full analysis of one channel. Does not return the sample list."""
    count = int(values.size)
    result: dict[str, Any] = {"samples": count}
    if count == 0:
        result["reason"] = "No samples. Check the input and the frame range."
        return result

    finite_mask = numpy.isfinite(values)
    non_finite = int(count - int(finite_mask.sum()))
    result["non_finite"] = {
        "count": non_finite,
        "nan": int(numpy.isnan(values).sum()),
        "inf": int(numpy.isinf(values).sum()),
        "frames": frames_of(
            numpy.flatnonzero(~finite_mask)[:20], start_frame, frame_step
        ),
    }

    finite = values[finite_mask]
    if finite.size == 0:
        result["reason"] = "All samples are NaN/inf. Check the upstream nodes."
        return result

    # Inserting NaN and finding with nanargmin gives a position that skips the non-finite samples.
    safe = numpy.where(finite_mask, values, numpy.nan)
    quantiles = numpy.quantile(finite, [0.05, 0.5, 0.95])
    result["stats"] = {
        "min": float(finite.min()),
        "max": float(finite.max()),
        "mean": float(finite.mean()),
        "std": float(finite.std()),
        "range": float(finite.max() - finite.min()),
        "p05": float(quantiles[0]),
        "median": float(quantiles[1]),
        "p95": float(quantiles[2]),
        "min_frame": frame_of(int(numpy.nanargmin(safe)), start_frame, frame_step),
        "max_frame": frame_of(int(numpy.nanargmax(safe)), start_frame, frame_step),
    }
    result["first"] = float(values[0])
    result["last"] = float(values[-1])
    result["total_change"] = float(values[-1] - values[0])
    result["path_length"] = float(numpy.abs(numpy.diff(finite)).sum())

    hits, scores = spike_indices(values, spike_threshold)
    result["spikes"] = {
        "count": int(hits.size),
        "threshold": spike_threshold,
        "frames": frames_of(hits[:20], start_frame, frame_step),
        "values": [round(float(values[i]), 6) for i in hits[:20]],
        "jumps": [round(float(values[i] - values[i - 1]), 6) for i in hits[:20]],
        "scores": [round(float(s), 3) for s in scores[:20]],
    }

    span = float(finite.max() - finite.min())
    tolerance = (
        still_tolerance
        if still_tolerance is not None
        else max(span * 1e-4, 1e-12)
    )
    runs = still_runs(values, tolerance, max(int(still_min_frames), 2))
    still_samples = sum(end - begin + 1 for begin, end in runs)
    result["still"] = {
        "tolerance": tolerance,
        "range_count": len(runs),
        "sample_fraction": round(still_samples / count, 6),
        "ranges": [
            [
                frame_of(begin, start_frame, frame_step),
                frame_of(end, start_frame, frame_step),
            ]
            for begin, end in runs[:20]
        ],
    }

    result["loop"] = loop_verdict(values, loop_tolerance)
    result["sparkline"] = sparkline(values, sparkline_points)
    return result


# --------------------------------------------------------------------------
# ROP output - used by export_channels
# --------------------------------------------------------------------------
#
# A partial copy of `houdini_mcp_base.rop` (decision 1 - packs do not import base). This pack
# only needs to press a single Channel ROP (chopoutput parameter) in the foreground, so
# background hython execution (`launch`) was not carried over.

FRAME_PARMS = ("f1", "f2", "f3")
"""Frame-range parameters of a ROP. Their default is a $FSTART/$FEND expression, so it must be cleared before writing."""


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """Reuse a ROP with the same name if it exists, otherwise create one.

    Keeps nodes from piling up each time the same job is baked again. The remaining ROP is also
    a record that lets a person re-run the same job with the button.
    """
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No such network: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not {node_type}, "
                f"so it cannot be reused. Pass a different name."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    try:
        rop.moveToGoodPosition()
    except hou.Error:
        pass
    return rop


def set_range(
    rop: hou.RopNode, start: float | None, end: float | None, step: float = 1.0
) -> dict[str, Any]:
    """Set the frame range. If start is absent, only the current frame (trange off).

    First clear the default expression ($FSTART/$FEND) of `f1`/`f2`/`f3`. If not cleared,
    the expression wins even when a value is set.
    """
    trange = rop.parm("trange")
    if start is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    if end is None:
        end = start
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # Clear the default expression ($FSTART etc.). If not cleared, the value is ignored.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}
