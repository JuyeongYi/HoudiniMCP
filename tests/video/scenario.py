"""houdini_mcp_base.video scenario. Runs inside hython.

The test launches this file as a hython subprocess and reads the single JSON line printed at the end
to check it (same way as tests/paths). Viewport capture needs a GUI and is not covered here.

An external ffmpeg is required. If FFMPEG_BIN_PATH is missing, the test side skips.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

MARKER = "VIDEOTEST_JSON:"
"""Only the single line with this prefix is read by the test, because it mixes with Houdini's own output."""


def _write_sequence(directory: Path, name: str, frames: range, size: tuple[int, int], fmt: str, skip: set[int]) -> None:
    import OpenImageIO as oiio

    directory.mkdir(parents=True)
    width, height = size
    for frame in frames:
        if frame in skip:
            continue
        spec = oiio.ImageSpec(width, height, 3, "half" if fmt == "exr" else "uint8")
        buf = oiio.ImageBuf(spec)
        level = frame / (frames.stop + 1)
        oiio.ImageBufAlgo.fill(buf, (level, 0.2, 1.0 - level))
        buf.write(str(directory / name.format(frame=frame)))


def main() -> int:
    from houdini_mcp_base import video

    out: dict[str, object] = {}
    errors: dict[str, str] = {}

    def check(name: str, fn) -> None:
        try:
            out[name] = fn()
        except Exception as exc:  # the test needs to know which check broke and why.
            errors[name] = f"{type(exc).__name__}: {exc}"

    root = Path(tempfile.mkdtemp(prefix="hmcp_video_"))
    exr_dir = root / "exr"
    png_dir = root / "png"
    _write_sequence(exr_dir, "beauty.{frame:04d}.exr", range(1, 13), (320, 180), "exr", skip={5})
    _write_sequence(png_dir, "frame.{frame:04d}.png", range(1, 9), (640, 360), "png", skip=set())

    exr_pattern = (exr_dir / "beauty.$F4.exr").as_posix()
    png_pattern = (png_dir / "frame.%04d.png").as_posix()

    check("sequence_video", lambda: video.make_video(
        output=(root / "a.mp4").as_posix(), source=exr_pattern, start=1, end=12,
        label="보정 전 before",
    ))
    check("video_source", lambda: video.make_video(
        output=(root / "a_relabel.webm").as_posix(), source=(root / "a.mp4").as_posix(),
        label="100% it's: done",
    ))
    check("compare_horizontal", lambda: video.compare_videos(
        a=exr_pattern, b=png_pattern, output=(root / "cmp_h.mp4").as_posix(),
        label_a="before", label_b="after",
    ))
    check("compare_vertical", lambda: video.compare_videos(
        a=(root / "a.mp4").as_posix(), b=png_pattern, output=(root / "cmp_v.mp4").as_posix(),
        layout="vertical", size=300, label_b=None,
    ))

    def refuses_overwrite():
        video.make_video(output=(root / "a.mp4").as_posix(), source=exr_pattern)
        return "no error"

    def expect_error(fn):
        try:
            fn()
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return "no error"

    out["overwrite_error"] = expect_error(refuses_overwrite)
    out["extension_error"] = expect_error(lambda: video.make_video(
        output=(root / "a.avi").as_posix(), source=exr_pattern))
    out["not_sequence_error"] = expect_error(lambda: video.make_video(
        output=(root / "x.mp4").as_posix(), source=(exr_dir / "beauty.0001.exr").as_posix()))

    saved = os.environ.pop("FFMPEG_BIN_PATH", None)
    try:
        out["missing_env_error"] = expect_error(lambda: video.make_video(
            output=(root / "env.mp4").as_posix(), source=exr_pattern))
        out["missing_env_wrote"] = (root / "env.mp4").exists()
    finally:
        if saved is not None:
            os.environ["FFMPEG_BIN_PATH"] = saved

    print(MARKER + json.dumps({"results": out, "errors": errors}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
