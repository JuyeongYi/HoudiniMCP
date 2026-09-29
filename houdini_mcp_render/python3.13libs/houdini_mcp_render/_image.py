"""Helpers that actually read render result images with OpenImageIO. No tools.

이 팩의 존재 이유가 이 파일이다. 렌더를 걸고 "끝났습니다" 로 돌려주면
새까만 프레임이 나와도 아무도 모른다. 여기서 픽셀을 읽어 채널별 통계를 내고,
검거나 NaN 이 섞였으면 그렇다고 말한다.

OpenImageIO 2.5.18.0 (Houdini 22.0 번들). 실측으로 확인한 것들:

- `ImageBufAlgo.computePixelStats(buf)` 는 `PixelStats` 를 돌려준다.
  필드는 min/max/avg/stddev/sum/sum2/nancount/infcount/finitecount 이고
  전부 채널 수만큼의 리스트다.
- `isConstantColor` 는 균일하면 색 튜플을, 아니면 None 을 돌려준다.
- EXR 의 AOV 는 서브이미지로 나뉘어 들어가므로 서브이미지를 훑어야 전부 보인다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import OpenImageIO as oiio

MAX_CHANNELS = 32
"""통계를 낼 채널 수 상한. AOV 가 많은 EXR 은 채널이 수십 개다."""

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
"""렌더 결과를 판단하는 데 쓰이는 메타데이터만 골라 낸다."""

BLACK_EPS = 1e-6
"""이보다 작으면 0 으로 본다. half float 의 잡음을 검은색으로 잘못 읽지 않도록."""

DARK_EPS = 1e-3


def open_buf(path: Path, subimage: int = 0) -> oiio.ImageBuf:
    """이미지를 연다. 못 열면 OIIO 가 준 이유를 그대로 전한다."""
    buf = oiio.ImageBuf(str(path), int(subimage), 0)
    if not buf.initialized:
        raise ValueError(
            f"Could not open image: {path} - {buf.geterror() or 'unknown cause'}. "
            f"The render may not have finished, or the format may be unsupported."
        )
    # ImageBuf 는 게으르게 읽는다. 통계를 내려면 픽셀이 실제로 있어야 한다.
    if not buf.read():
        raise ValueError(
            f"Could not read image pixels: {path} - {buf.geterror() or 'unknown cause'}"
        )
    return buf


def subimages(path: Path) -> list[dict[str, Any]]:
    """EXR 의 서브이미지(대개 AOV) 목록. 이름과 채널만 가볍게 읽는다."""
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
    """해상도·채널·비트뎁스와, 판단에 쓸 만한 메타데이터."""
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
    """채널마다 min/max/avg/stddev 와 NaN·Inf 개수."""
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
    """통계를 사람 말로 옮긴다. 여기가 "새까맣다"를 말하는 자리다."""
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
    """이미지 하나를 통째로 설명한다. 스펙 + AOV + 통계 + 진단."""
    buf = open_buf(path, subimage)
    report: dict[str, Any] = {
        "file": path.as_posix(),
        "bytes": path.stat().st_size,
        "subimage": subimage,
    }
    report.update(describe_spec(buf))
    # 결과 파일에 실제로 들어간 AOV. render_settings(쓰기로 한 것)와 대조한다.
    report["aovs"] = subimages(path)
    if with_stats:
        stats = channel_stats(buf)
        report["stats"] = stats
        report["diagnosis"] = diagnose(buf, stats)
    return report


# ---- 텍스처 용도 판정 (houdini_mcp_mat 의 texture_info 에서 옮겨 왔다) ------

USAGES = ("color", "scalar", "normal")

SRGB_HINTS = ("srgb", "sRGB", "Gamma", "gamma", "g22", "g18", "g24")

LOW_BITDEPTH = ("uint8", "int8", "uchar", "char")


def usage_warnings(report: dict[str, Any], usage: str) -> list[str]:
    """용도와 파일이 맞는지 본다. 렌더를 돌려야 드러나는 문제를 미리 잡는다.

    report 는 summarize 의 결과다(channel_count, format, metadata 를 쓴다).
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
    """시퀀스를 훑을 때 쓰는 가벼운 요약. 평균과 NaN 여부만."""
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
    """썸네일 PNG 바이트. 선형 이미지는 sRGB 로 옮겨야 사람이 볼 수 있다."""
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

    # half/float 은 씬 리니어다. 그대로 8비트로 쓰면 어둡게 보인다.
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
    """두 이미지의 차이. 렌더를 고친 뒤 정말 달라졌는지 확인할 때 쓴다."""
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
