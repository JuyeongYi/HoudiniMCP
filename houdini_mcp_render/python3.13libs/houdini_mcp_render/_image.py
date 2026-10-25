"""Helpers that actually read render result images with OpenImageIO. No tools.

This file is the reason this pack exists. If a render is launched and returned as "done",
nobody notices even if a pitch-black frame comes out. Here the pixels are read to produce per-channel statistics, and
if it is black or contains NaN, it says so.

OpenImageIO 2.5.18.0 (bundled with Houdini 22.0). Confirmed by measurement:

- `ImageBufAlgo.computePixelStats(buf)` returns `PixelStats`.
    The fields are min/max/avg/stddev/sum/sum2/nancount/infcount/finitecount and
    all are lists with one entry per channel.
- `isConstantColor` returns a color tuple if uniform, otherwise None.
- The AOVs of an EXR come split into subimages, so you must walk the subimages to see them all.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import OpenImageIO as oiio

MAX_CHANNELS = 32
"""Upper limit on the number of channels to compute statistics for. An EXR with many AOVs has dozens of channels."""

MAX_SUBIMAGES = 64

INTERESTING_METADATA = (
    "renderTime_s",
    "renderMemory_s",
    "husk:command",
    "husk:usd_file",
    "camera",
    "oiio:ColorSpace",
    "compression",
    "frame",
    "Software",
)
"""Pick out only the metadata used to judge a render result."""

BLACK_EPS = 1e-6
"""Anything below this is treated as 0. So that half-float noise is not misread as black."""

DARK_EPS = 1e-3


def open_buf(path: Path, subimage: int = 0) -> oiio.ImageBuf:
    """Open the image. If it cannot be opened, pass on the reason given by OIIO as is."""
    buf = oiio.ImageBuf(str(path), int(subimage), 0)
    if not buf.initialized:
        raise ValueError(
            f"Could not open image: {path} - {buf.geterror() or 'unknown cause'}. "
            f"The render may not have finished, or the format may be unsupported."
        )
    # ImageBuf reads lazily. To compute statistics the pixels must actually be there.
    if not buf.read():
        raise ValueError(
            f"Could not read image pixels: {path} - {buf.geterror() or 'unknown cause'}"
        )
    return buf


def subimages(path: Path) -> list[dict[str, Any]]:
    """List of subimages (usually AOVs) of an EXR. Lightly reads only names and channels."""
    inp = oiio.ImageInput.open(str(path))
    if inp is None:
        return []
    out: list[dict[str, Any]] = []
    try:
        index = 0
        while index < MAX_SUBIMAGES and inp.seek_subimage(index, 0):
            spec = inp.spec()
            out.append({
                "index": index,
                "name": spec.get_string_attribute("oiio:subimagename") or None,
                "channels": list(spec.channelnames)[:MAX_CHANNELS],
                "resolution": [spec.width, spec.height],
            })
            index += 1
    finally:
        inp.close()
    return out


def describe_spec(buf: oiio.ImageBuf) -> dict[str, Any]:
    """Resolution, channels, bit depth, and metadata worth judging by."""
    spec = buf.spec()
    metadata = {}
    for attrib in spec.extra_attribs:
        if attrib.name in INTERESTING_METADATA:
            metadata[attrib.name] = attrib.value
    return {
        "resolution": [spec.width, spec.height],
        "channels": list(spec.channelnames)[:MAX_CHANNELS],
        "channel_count": spec.nchannels,
        "format": str(spec.format),
        "alpha_channel": spec.alpha_channel if spec.alpha_channel >= 0 else None,
        "file_format": buf.file_format_name,
        "deep": bool(buf.deep),
        "subimage_count": buf.nsubimages,
        "mip_levels": buf.nmiplevels,
        "data_window": [spec.x, spec.y, spec.width, spec.height],
        "display_window": [
            spec.full_x, spec.full_y, spec.full_width, spec.full_height
        ],
        "metadata": metadata,
    }


def channel_stats(buf: oiio.ImageBuf) -> list[dict[str, Any]]:
    """min/max/avg/stddev and NaN/Inf counts per channel."""
    spec = buf.spec()
    stats = oiio.ImageBufAlgo.computePixelStats(buf)
    if stats is None:
        raise RuntimeError(
            f"Could not compute pixel statistics: {buf.geterror() or 'unknown cause'}"
        )
    names = list(spec.channelnames)
    out = []
    for index in range(min(spec.nchannels, MAX_CHANNELS)):
        out.append({
            "channel": names[index] if index < len(names) else f"ch{index}",
            "min": round(float(stats.min[index]), 6),
            "max": round(float(stats.max[index]), 6),
            "avg": round(float(stats.avg[index]), 6),
            "stddev": round(float(stats.stddev[index]), 6),
            "nan": int(stats.nancount[index]),
            "inf": int(stats.infcount[index]),
        })
    return out


def diagnose(buf: oiio.ImageBuf, stats: list[dict[str, Any]]) -> list[str]:
    """Put the statistics into human words. This is where "pitch black" gets said."""
    notes: list[str] = []
    spec = buf.spec()
    alpha_index = spec.alpha_channel
    color = [s for i, s in enumerate(stats) if i != alpha_index]

    if any(s["nan"] for s in stats):
        worst = max(stats, key=lambda s: s["nan"])
        notes.append(
            f"Contains NaN ({worst['nan']} in channel {worst['channel']}). "
            f"There may be a divide by zero in a shader or in the geometry."
        )
    if any(s["inf"] for s in stats):
        worst = max(stats, key=lambda s: s["inf"])
        notes.append(
            f"Contains infinite values ({worst['inf']} in channel {worst['channel']}). "
            f"Check whether light intensity or emission is excessive."
        )

    if color and all(abs(s["max"]) < BLACK_EPS for s in color):
        notes.append(
            "All colour channels are 0 - a completely black image. There may be no "
            "lights, the camera may not be looking at the geometry, or the render "
            "may have been cut off. Check with validate_render."
        )
    elif color and all(s["avg"] < DARK_EPS for s in color):
        notes.append(
            f"Nearly black (colour mean {max(s['avg'] for s in color):.6f}). "
            f"Try raising exposure or light intensity."
        )

    if alpha_index is not None and 0 <= alpha_index < len(stats):
        alpha = stats[alpha_index]
        if alpha["max"] < BLACK_EPS:
            notes.append(
                "Alpha is all 0 - the camera saw nothing. Check the camera "
                "position and the purpose of the geometry."
            )
        elif alpha["min"] > 1.0 - BLACK_EPS and alpha["avg"] > 1.0 - BLACK_EPS:
            notes.append("Alpha is all 1 - the whole frame is covered by something.")

    constant = oiio.ImageBufAlgo.isConstantColor(buf)
    if constant is not None:
        notes.append(
            f"The whole image is a single colour: "
            f"{[round(float(c), 6) for c in constant][:MAX_CHANNELS]}"
        )

    if color and max(s["max"] for s in color) > 1e4:
        notes.append(
            f"Very large values (max {max(s['max'] for s in color):.1f}). "
            f"Could be fireflies or excessive emission."
        )

    if not notes:
        notes.append("Nothing unusual - values are in the normal range.")
    return notes


def summarize(path: Path, subimage: int = 0, with_stats: bool = True) -> dict[str, Any]:
    """Describe one image in full. Spec + AOVs + statistics + diagnosis."""
    buf = open_buf(path, subimage)
    report: dict[str, Any] = {
        "file": path.as_posix(),
        "bytes": path.stat().st_size,
        "subimage": subimage,
    }
    report.update(describe_spec(buf))
    # The AOVs actually contained in the result file. Cross-checked with render_settings (what was meant to be written).
    report["aovs"] = subimages(path)
    if with_stats:
        stats = channel_stats(buf)
        report["stats"] = stats
        report["diagnosis"] = diagnose(buf, stats)
    return report


# ---- texture usage judgment (moved over from texture_info of houdini_mcp_mat) ------

USAGES = ("color", "scalar", "normal")

SRGB_HINTS = ("srgb", "sRGB", "Gamma", "gamma", "g22", "g18", "g24")

LOW_BITDEPTH = ("uint8", "int8", "uchar", "char")


def usage_warnings(report: dict[str, Any], usage: str) -> list[str]:
    """Check whether usage and file match. Catches problems that would only show up when the render runs.

    report is the result of summarize (it uses channel_count, format and metadata).
    """
    warnings: list[str] = []
    channels = int(report.get("channel_count") or 0)
    fmt = str(report.get("format", ""))
    declared = str(report.get("metadata", {}).get("oiio:ColorSpace", ""))
    srgb_like = any(hint in declared for hint in SRGB_HINTS)
    low_bits = fmt in LOW_BITDEPTH

    if usage == "normal":
        if channels < 3:
            warnings.append(
                f"Normal map has {channels} channel(s); it needs 3 to hold XYZ. "
                f"A single channel may be a bump map rather than a normal map."
            )
        if low_bits:
            warnings.append(
                f"Normal map is {fmt}. 8-bit normal maps show banding. "
                f"Use 16-bit or higher (exr, 16-bit png)."
            )
        if srgb_like:
            warnings.append(
                f"Normal map colour space is {declared!r}. Normals are not colour, "
                f"so read them as Raw or linear."
            )
    elif usage == "scalar":
        if srgb_like:
            warnings.append(
                f"Scalar map (roughness, metalness, etc.) colour space is {declared!r}. "
                f"Gamma would distort the values. Read it as Raw."
            )
        if channels > 1:
            warnings.append(
                f"Scalar input but the image has {channels} channels. Only the first "
                f"channel or an average is used. Check it is the channel you intend."
            )
    elif usage == "color":
        if channels < 3:
            warnings.append(f"Colour input but the image has {channels} channel(s).")
        if low_bits and declared and not srgb_like:
            warnings.append(
                f"8-bit colour texture colour space is {declared!r}. 8-bit colour is "
                f"usually sRGB-encoded."
            )
    return warnings


def quick_level(path: Path) -> dict[str, Any]:
    """Light summary used when walking a sequence. Only the average and whether there is NaN."""
    buf = open_buf(path, 0)
    spec = buf.spec()
    stats = oiio.ImageBufAlgo.computePixelStats(buf)
    alpha = spec.alpha_channel
    color_indices = [i for i in range(spec.nchannels) if i != alpha]
    avgs = [float(stats.avg[i]) for i in color_indices] or [0.0]
    return {
        "mean": round(sum(avgs) / len(avgs), 6),
        "max": round(max(float(stats.max[i]) for i in color_indices), 6)
        if color_indices
        else 0.0,
        "nan": int(sum(stats.nancount)),
        "inf": int(sum(stats.infcount)),
        "resolution": [spec.width, spec.height],
    }


def thumbnail_png(
    path: Path, width: int, subimage: int = 0, exposure: float = 0.0
) -> bytes:
    """Thumbnail PNG bytes. Linear images must be converted to sRGB for a person to see them."""
    buf = open_buf(path, subimage)
    spec = buf.spec()
    height = max(1, round(width * spec.height / max(1, spec.width)))
    roi = oiio.ROI(0, int(width), 0, int(height), 0, 1, 0, spec.nchannels)
    small = oiio.ImageBufAlgo.resize(buf, roi=roi)
    if small is None or not small.initialized:
        raise RuntimeError(f"Could not create the thumbnail: {buf.geterror() or path}")

    if exposure:
        scaled = oiio.ImageBufAlgo.mul(small, float(2.0**exposure))
        if scaled is not None and scaled.initialized:
            small = scaled

    # half/float is scene-linear. Writing it to 8 bits as is looks dark.
    if str(spec.format) in ("half", "float", "double"):
        converted = oiio.ImageBufAlgo.colorconvert(small, "linear", "sRGB")
        if converted is not None and converted.initialized:
            small = converted

    import tempfile

    with tempfile.TemporaryDirectory(prefix="hmcp_render_thumb_") as tmp:
        out = Path(tmp) / "preview.png"
        if not small.write(str(out), "uint8"):
            raise RuntimeError(
                f"Could not save the thumbnail: {small.geterror() or 'unknown cause'}"
            )
        return out.read_bytes()


def compare(a: Path, b: Path, fail_threshold: float, warn_threshold: float) -> dict[str, Any]:
    """Difference between two images. Used to confirm that a render really changed after a fix."""
    buf_a = open_buf(a, 0)
    buf_b = open_buf(b, 0)
    spec_a, spec_b = buf_a.spec(), buf_b.spec()
    if (spec_a.width, spec_a.height) != (spec_b.width, spec_b.height):
        raise ValueError(
            f"Resolutions differ: {spec_a.width}x{spec_a.height} vs "
            f"{spec_b.width}x{spec_b.height}. Re-render at the same resolution or "
            f"inspect each with image_info."
        )
    if spec_a.nchannels != spec_b.nchannels:
        raise ValueError(
            f"Channel counts differ: {spec_a.nchannels} ({list(spec_a.channelnames)}) vs "
            f"{spec_b.nchannels} ({list(spec_b.channelnames)})."
        )

    result = oiio.ImageBufAlgo.compare(
        buf_a, buf_b, float(fail_threshold), float(warn_threshold)
    )
    pixels = max(1, spec_a.width * spec_a.height)
    names = list(spec_a.channelnames)
    return {
        "a": str(a),
        "b": str(b),
        "resolution": [spec_a.width, spec_a.height],
        "mean_error": round(float(result.meanerror), 8),
        "rms_error": round(float(result.rms_error), 8),
        "max_error": round(float(result.maxerror), 8),
        "max_error_at": {
            "x": int(result.maxx),
            "y": int(result.maxy),
            "channel": names[result.maxc] if result.maxc < len(names) else result.maxc,
        },
        "psnr": None if result.PSNR == float("inf") else round(float(result.PSNR), 3),
        "failed_pixels": int(result.nfail),
        "warned_pixels": int(result.nwarn),
        "failed_fraction": round(result.nfail / pixels, 6),
        "identical": result.maxerror == 0.0,
    }
