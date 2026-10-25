"""Read render result images: pixel stats, AOVs, previews, comparison and sequence checks.

Of the five existing Houdini MCP implementations, not one opens render results. If a render is
launched and `{"status": "done"}` is returned, the model assumes success even if a pitch-black frame
comes out. The tools here actually read the pixels.

`image_preview` returns the picture itself, and the rest return numbers. Numbers come first -
the fact that the average is 0 is more certain and cheaper than looking at a thumbnail.

The entry point for image/texture information is the single `image_info`. The AOV list of the result file (formerly
`list_aovs`) and the texture usage / UDIM judgment (formerly `texture_info` of houdini_mcp_mat) were absorbed
as arguments.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from houdini_mcp import image_result, tool

from . import _paths as paths
from ._image import USAGES, compare, quick_level, summarize, usage_warnings

MAX_PREVIEW_WIDTH = 2048
MAX_SEQUENCE_FRAMES = 240
"""Upper limit on frames to walk in a sequence check. A file is opened per frame to compute statistics."""

FLICKER_RATIO = 2.0
"""If the average brightness jumps by this multiple or more versus neighbor frames, it is seen as flicker."""


MAX_LISTED_TILES = 20


def _udim_target(path: str) -> tuple[Path, dict[str, Any]]:
    """For a UDIM path, count the actual tiles and return the first tile."""
    token = paths.UDIM_TOKENS.search(paths.to_parm(path))
    if token is None:
        raise ValueError(f"Path has no UDIM token: {path}")
    tiles, _ = paths.resolve_files(path)
    info: dict[str, Any] = {
        "udim": True,
        "udim_token": token.group(),
        "tile_count": len(tiles),
        "tiles": [tile.name for tile in tiles[:MAX_LISTED_TILES]],
    }
    if not tiles:
        raise ValueError(
            f"No UDIM tiles found: {paths.sequence_glob(path)}. Check the path and "
            f"the tile numbers (from 1001)."
        )
    info["inspected_tile"] = tiles[0].as_posix()
    return tiles[0], info


@tool()
def image_info(
    path: str,
    frame: float | None = None,
    subimage: int = 0,
    stats: bool = True,
    usage: Literal["color", "scalar", "normal"] | None = None,
) -> dict[str, Any]:
    """Open an image or texture and report resolution, channels, AOVs, bit depth and per-channel pixel statistics.

    Always call this after a render finishes. For each channel it reports
    min/max/mean/stddev and NaN/Inf counts, and puts diagnoses such as "all
    black", "alpha is empty" or "contains NaN" in `diagnosis`.

    `aovs` lists the AOVs (subimages) **actually present** in the file. If it
    differs from `render_settings` (what was meant to be written), a RenderVar
    did not reach the delegate. For the statistics of another AOV, call again
    with a different `subimage`. If you only need the list, use `stats=False`
    to keep it light.

    For a file used as a texture, pass `usage`: mismatches such as too few
    channels for a normal map, sRGB on a scalar map, or an 8-bit normal map are
    reported in `usage_warnings`. If the path has `<UDIM>`, the actual tiles are
    counted and the first tile is opened.

    Args:
        path: Image path. Houdini variables like $HIP/$F4 and the <UDIM> token are allowed.
        frame: Frame to substitute when the path contains $F.
        subimage: Subimage (AOV) number to inspect; see `aovs[].index`.
        stats: Whether to compute pixel statistics and diagnosis. If False, only the
            header and AOV list (faster on big files).
        usage: Texture purpose: color / scalar / normal. If given, checks that the
            file suits it.
    """
    if usage is not None and usage not in USAGES:
        raise ValueError(f"usage must be one of {', '.join(USAGES)}: {usage!r}")
    extra: dict[str, Any] = {}
    if paths.UDIM_TOKENS.search(paths.to_parm(path)):
        resolved, extra = _udim_target(path)
    else:
        resolved = paths.require_file(path, frame)
    report = summarize(resolved, subimage=int(subimage), with_stats=bool(stats))
    report.update(extra)
    if usage is not None:
        report["usage"] = usage
        report["usage_warnings"] = usage_warnings(report, usage)
    return report


@tool()
def image_preview(
    path: str,
    width: int = 512,
    frame: float | None = None,
    subimage: int = 0,
    exposure: float = 0.0,
) -> Any:
    """Return a rendered image shrunk to a thumbnail as a picture, for checking by eye.

    Scene-linear images such as EXR are converted to sRGB first; simply reducing
    to 8-bit would look much darker than the real image and mislead you.

    Look at the numbers first: if `image_info` says the mean is 0, there is no
    need to view a thumbnail. Use this tool to check composition or shapes.

    Args:
        path: Image path.
        width: Thumbnail width in pixels. Height follows the aspect ratio.
        frame: Frame to substitute when the path contains $F.
        subimage: Subimage (AOV) number to view.
        exposure: Exposure compensation in stops, e.g. +2 to view a dark render.
    """
    if width < 8 or width > MAX_PREVIEW_WIDTH:
        raise ValueError(
            f"width must be between 8 and {MAX_PREVIEW_WIDTH}: {width}"
        )
    resolved = paths.require_file(path, frame)
    from ._image import thumbnail_png

    return image_result(
        thumbnail_png(resolved, int(width), int(subimage), float(exposure)), "png"
    )


@tool()
def compare_images(
    a: str,
    b: str,
    frame: float | None = None,
    fail_threshold: float = 0.01,
    warn_threshold: float = 0.001,
) -> dict[str, Any]:
    """Compare two renders pixel by pixel, to check that a change really made a difference.

    If you changed a parameter and re-rendered and nothing changed, that
    parameter has no effect on this render. Conversely, this also catches things
    that should not have changed. Reports the coordinates and channel of the
    pixel that differs most.

    Args:
        a: Path of the first image.
        b: Path of the second image.
        frame: Frame to substitute when the paths contain $F.
        fail_threshold: Differences above this value count as "failed pixels".
        warn_threshold: Differences above this value count as "warned pixels".
    """
    left = paths.require_file(a, frame)
    right = paths.require_file(b, frame)
    result = compare(left, right, fail_threshold, warn_threshold)
    if result["identical"]:
        result["verdict"] = "The two images are identical. The change did not affect the render."
    elif result["failed_pixels"] == 0:
        result["verdict"] = (
            f"The difference is below the threshold ({fail_threshold}). "
            f"RMS {result['rms_error']} - effectively the same picture."
        )
    else:
        result["verdict"] = (
            f"{result['failed_pixels']} pixel(s) "
            f"({result['failed_fraction'] * 100:.2f}%) exceed the threshold. "
            f"The largest difference is {result['max_error']} at {result['max_error_at']}."
        )
    return result


@tool()
def image_sequence_report(
    path: str, start: float, end: float, inc: float = 1.0
) -> dict[str, Any]:
    """Scan a whole rendered sequence for missing frames, black frames and flicker.

    Use it once a sequence render finishes, instead of opening frames one by one.
    Checks whether each frame's file exists and, if so, computes the colour
    channel mean to catch three things:

    - frames with no file (the render died there)
    - completely black frames (lights or geometry dropped out on that frame only)
    - frames whose brightness jumps 2x or more against their neighbour (flicker)

    Args:
        path: Path containing a frame variable like $F4, e.g. $HIP/render/beauty.$F4.exr.
        start: Start frame.
        end: End frame.
        inc: Frame step.
    """
    if inc <= 0:
        raise ValueError(f"inc must be greater than 0: {inc}")
    frames: list[float] = []
    current = float(start)
    while current <= float(end) + 1e-6 and len(frames) < MAX_SEQUENCE_FRAMES:
        frames.append(round(current, 4))
        current += float(inc)
    if not frames:
        raise ValueError(f"Frame range is empty: {start}~{end} (inc={inc})")

    first = paths.to_path(path, frames[0])
    if str(first) == str(paths.to_path(path, frames[-1])) and len(frames) > 1:
        raise ValueError(
            f"Path has no frame variable: {path}. Add $F4 or $F, "
            f"e.g. {first.parent.as_posix()}/{first.stem}.$F4{first.suffix}"
        )

    entries: list[dict[str, Any]] = []
    missing: list[float] = []
    black: list[float] = []
    broken: list[float] = []
    for frame in frames:
        resolved = paths.to_path(path, frame)
        if not resolved.exists():
            missing.append(frame)
            entries.append({"frame": frame, "missing": True})
            continue
        try:
            level = quick_level(resolved)
        except Exception as exc:  # noqa: BLE001 - include broken files in the result too
            broken.append(frame)
            entries.append({"frame": frame, "error": str(exc)[:200]})
            continue
        entry = {"frame": frame, "file": resolved.as_posix(), **level}
        if level["max"] <= 0.0:
            black.append(frame)
        entries.append(entry)

    # Flicker - where the average brightness of two adjacent frames jumps a lot
    flicker: list[dict[str, Any]] = []
    levels = [(e["frame"], e["mean"]) for e in entries if "mean" in e]
    for (prev_frame, prev_mean), (frame, mean) in zip(levels, levels[1:]):
        low, high = sorted((prev_mean, mean))
        if low > 1e-6 and high / low >= FLICKER_RATIO:
            flicker.append({
                "from": prev_frame,
                "to": frame,
                "mean_from": prev_mean,
                "mean_to": mean,
            })

    resolutions = {tuple(e["resolution"]) for e in entries if "resolution" in e}
    summary: list[str] = []
    if missing:
        summary.append(f"{len(missing)} frame(s) with no file: {missing[:10]}")
    if black:
        summary.append(f"{len(black)} completely black frame(s): {black[:10]}")
    if broken:
        summary.append(f"{len(broken)} frame(s) that could not be opened: {broken[:10]}")
    if len(resolutions) > 1:
        summary.append(f"Mixed resolutions: {sorted(resolutions)}")
    if flicker:
        summary.append(f"{len(flicker)} brightness jump(s)")
    if not summary:
        summary.append(f"All {len(frames)} frames look fine.")

    return {
        "pattern": path,
        "frames_checked": len(frames),
        "truncated": len(frames) >= MAX_SEQUENCE_FRAMES,
        "missing_frames": missing,
        "black_frames": black,
        "unreadable_frames": broken,
        "flicker": flicker,
        "resolutions": [list(r) for r in sorted(resolutions)],
        "summary": summary,
        "frames": entries if len(entries) <= 60 else entries[:60],
    }
