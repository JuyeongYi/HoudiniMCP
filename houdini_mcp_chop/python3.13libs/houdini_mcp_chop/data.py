"""Read channels as analysis results (list, stats, samples), not raw value lists.

Existing implementations dug into samples one by one with `for i in range(n):
track.evalAtSampleIndex(i)` and put that list straight into JSON. Sending 5,000 samples to
the model just burns context. Here `allSamples()` is called once and numpy compresses it.

If the raw samples are really needed, narrow a window with `channel_samples` or write to a
file with `export_channels`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal, Sequence

import numpy

from houdini_mcp import tool

from . import _common as c

MAX_SAMPLE_POINTS = 200
"""Upper limit on the values channel_samples returns at once. If exceeded, they are thinned out."""

ChannelSection = Literal["stats", "spikes", "still", "loop", "sparkline"]

CHANNEL_SECTIONS: tuple[ChannelSection, ...] = ("stats", "spikes", "still", "loop", "sparkline")
"""Values accepted by the sections argument of channel_stats. The former check_loop equals ["loop"] and
find_spikes equals ["spikes"] (CHOP-11 - they use the same _common.analyze, so the two tools
are not kept separately)."""


@tool()
def list_channels(path: str, output_index: int = 0) -> dict[str, Any]:
    """List a CHOP's channels: name, sample count and value range, one line each.

    Use it first to see which channels exist and roughly what values they hold.
    For detailed analysis use channel_stats.

    Args:
        path: CHOP path.
        output_index: Output number for CHOPs with several outputs.
    """
    node = c.require_chop(path)
    tracks = c.cooked_tracks(node, output_index)
    count = tracks[0].numSamples() if tracks else 0
    start, step = c.frame_axis(node, count)
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "sample_rate": float(node.sampleRate()),
        "samples": int(count),
        "frame_range": [start, c.frame_of(max(count - 1, 0), start, step)],
        "frame_step": step,
        "count": len(tracks),
        "channels": [c.channel_brief(node, track) for track in tracks],
        "warnings": list(node.warnings()),
    }


@tool()
def channel_stats(
    path: str,
    channels: Sequence[str] | None = None,
    output_index: int = 0,
    sections: Sequence[ChannelSection] | None = None,
    spike_threshold: float = c.SPIKE_THRESHOLD,
    still_tolerance: float | None = None,
    loop_tolerance: float = c.LOOP_TOLERANCE,
    sparkline_points: int = c.SPARKLINE_POINTS,
) -> dict[str, Any]:
    """Full analysis of channels; the core tool of this pack.

    Per channel it reports (everything unless `sections` narrows it):

      stats        min/max/mean/std/range/quantiles and the frames of the extremes
      first/last   first and last values, total change, path_length (always included)
      non_finite   NaN/inf count and their frames (always included)
      spikes       frames, values, jump size and score of outliers in adjacent-sample differences
      still        frame ranges with no change and their fraction
      loop         whether the channel loops, judged from first/last values and slopes
      sparkline    downsampled array that keeps only the shape

    `sections=["loop"]` is a loop check (adds `loops` / `failing_channels`
    to the response); `sections=["spikes"]` is a spike finder (adds `total_spikes`).

    No sample list is returned. For raw values use channel_samples or
    export_channels.

    Args:
        path: CHOP path.
        channels: Channel names to inspect. Defaults to all.
        output_index: Output number for CHOPs with several outputs.
        sections: Analysis items to return, any of stats/spikes/still/loop/sparkline.
            Defaults to all.
        spike_threshold: Spike detection threshold; lower is more sensitive. Default 6.0.
        still_tolerance: Change treated as still. Defaults to 0.01% of the value range.
        loop_tolerance: Loop tolerance as a ratio of the value range. Default 0.01.
        sparkline_points: Number of sparkline points. Default 48.
    """
    if sections is not None:
        unknown = sorted(set(sections) - set(CHANNEL_SECTIONS))
        if unknown:
            raise ValueError(
                f"Unknown sections: {', '.join(unknown)}. "
                f"Allowed: {', '.join(CHANNEL_SECTIONS)}"
            )

    node = c.require_chop(path)
    tracks = c.pick_tracks(node, channels, output_index)
    count = tracks[0].numSamples()
    start, step = c.frame_axis(node, count)

    analyzed = []
    for track in tracks:
        entry = c.analyze(
            c.track_values(track),
            start,
            step,
            spike_threshold=spike_threshold,
            still_tolerance=still_tolerance,
            loop_tolerance=loop_tolerance,
            sparkline_points=sparkline_points,
        )
        entry["name"] = track.name()
        analyzed.append(entry)

    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "sample_rate": float(node.sampleRate()),
        "frame_range": [start, c.frame_of(max(count - 1, 0), start, step)],
        "count": len(analyzed),
    }

    if sections is None:
        result["channels"] = analyzed
        return result

    wanted = set(sections)
    kept_keys = {"name", "samples", "non_finite"} | wanted
    result["sections"] = list(sections)
    result["channels"] = [
        {key: value for key, value in entry.items() if key in kept_keys}
        for entry in analyzed
    ]

    if "loop" in wanted:
        failing = [entry["name"] for entry in analyzed if not entry["loop"]["loops"]]
        result["loops"] = not failing
        result["failing_channels"] = failing
        if failing:
            result["hint"] = (
                "To make it loop, join the end to the first value with the blend of a cycle CHOP or with shift."
            )
    if "spikes" in wanted:
        total = sum(entry["spikes"]["count"] for entry in analyzed)
        result["total_spikes"] = total
        if total:
            result["hint"] = result.get("hint") or (
                "To smooth the spikes, apply smooth or lag with apply_chop_filter."
            )
    return result


@tool()
def channel_samples(
    path: str,
    channel: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
    max_points: int = MAX_SAMPLE_POINTS,
    output_index: int = 0,
) -> dict[str, Any]:
    """Read the actual values of one channel, over a narrowed or thinned range.

    Use when analysis is not enough and you need the numbers. A full-range
    request is thinned to max_points and flagged `downsampled: true`. For the
    complete raw data write it to a file with export_channels.

    Args:
        path: CHOP path.
        channel: Channel name; list_channels shows them.
        start_frame: First frame of the range. Defaults to the channel start.
        end_frame: Last frame (inclusive). Defaults to the channel end.
        max_points: Maximum number of values returned; more are thinned evenly.
        output_index: Output number for CHOPs with several outputs.
    """
    if max_points < 2:
        raise ValueError(f"max_points must be at least 2: {max_points}")

    node = c.require_chop(path)
    track = c.pick_tracks(node, [channel], output_index)[0]
    total = track.numSamples()
    axis_start, step = c.frame_axis(node, total)
    if step == 0.0:
        raise ValueError(
            f"{path} has a sample spacing of 0. Fix the rate with a resample filter."
        )

    first = 0 if start_frame is None else int(round((start_frame - axis_start) / step))
    last = (
        total - 1 if end_frame is None else int(round((end_frame - axis_start) / step))
    )
    first, last = max(first, 0), min(last, total - 1)
    if first > last:
        raise ValueError(
            f"The requested range is outside the channel. This channel spans frames "
            f"{axis_start} to {c.frame_of(total - 1, axis_start, step)}."
        )

    # evalAtSampleRange returns both ends inclusive (measured).
    window = numpy.asarray(
        track.evalAtSampleRange(first, last), dtype=numpy.float64
    )
    downsampled = window.size > max_points
    if downsampled:
        index = numpy.linspace(0, window.size - 1, max_points).round().astype(numpy.int64)
        values = window[index]
        frames = c.frames_of(index + first, axis_start, step)
    else:
        values = window
        frames = c.frames_of(numpy.arange(window.size) + first, axis_start, step)

    return {
        "path": node.path(),
        "comment": node.comment(),
        "channel": track.name(),
        "total_samples": int(total),
        "window_samples": int(window.size),
        "returned": int(values.size),
        "downsampled": downsampled,
        "frame_range": [frames[0], frames[-1]] if frames else [],
        "frames": frames,
        "values": [round(float(v), 6) for v in values],
        "hint": (
            "For the complete raw data, write it to .bclip with export_channels."
            if downsampled
            else None
        ),
    }
