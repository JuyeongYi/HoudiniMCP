r"""Helpers that locate and run the external ffmpeg. No tools - not in TOOL_MODULES.

Uses ffmpeg / ffprobe from the bin directory that the `FFMPEG_BIN_PATH` environment variable points to.
Without the variable, the video tools stop before doing anything.

It is not substituted with Houdini's `$HFS/bin/hffmpeg`. The SideFX build
(`sidefx_7.1.0-5` in 22.0.368) has neither the drawtext filter nor libx264 (measured),
so substituting it would make labels and quality differ from machine to machine.

Measured (gyan.dev full build, Windows):

- Using drawtext without a font file prints a warning that the fontconfig configuration was not found and draws
  with a default font. Latin text appears but Korean (Hangul) becomes boxes. So for non-ASCII labels,
  always pass a font file that has Korean glyphs.
- Labels are passed with `textfile=` instead of `text=`. Quotes and colons inside the label
  need not be escaped for the filter syntax. The `:` in a path is protected with `\:`
  (Windows drive letter). `expansion=none` turns off `%{...}` substitution.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

ENV_VAR = "FFMPEG_BIN_PATH"

DEFAULT_TIMEOUT = 900.0
"""Limit for one encode (seconds). It runs on a worker thread, so it is unrelated to the main thread limit."""

CONTAINERS: dict[str, tuple[str, ...]] = {
    ".mp4": ("libx264", "libopenh264"),
    ".mov": ("libx264", "libopenh264"),
    ".mkv": ("libx264", "libopenh264"),
    ".webm": ("libvpx-vp9",),
}
"""Encoders usable for each output extension. The earlier one comes first."""


@dataclass(frozen=True)
class FFmpeg:
    ffmpeg: Path
    ffprobe: Path

    def describe(self) -> dict[str, str]:
        return {"ffmpeg": self.ffmpeg.as_posix(), "ffprobe": self.ffprobe.as_posix()}


def require_ffmpeg() -> FFmpeg:
    """ffmpeg and ffprobe from `FFMPEG_BIN_PATH`. If absent, says how to set it."""
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        raise RuntimeError(
            f"The {ENV_VAR} environment variable is not set, so the video tools are unavailable. "
            f"Point it at the bin directory holding ffmpeg and ffprobe and restart Houdini. "
            f'Example in houdini.env: {ENV_VAR} = "C:/ffmpeg/bin" (Linux/macOS: e.g. "/usr/local/bin"). '
            f"A build with the drawtext filter and libx264 is recommended."
        )
    base = Path(raw)
    if base.is_file():
        base = base.parent
    if not base.is_dir():
        raise RuntimeError(
            f"The directory {ENV_VAR} points to does not exist: {base.as_posix()}. "
            f"Fix it to the bin directory containing ffmpeg and restart Houdini."
        )
    # shutil.which finds .exe by looking at PATHEXT on Windows.
    found = {name: shutil.which(name, path=str(base)) for name in ("ffmpeg", "ffprobe")}
    missing = [name for name, hit in found.items() if not hit]
    if missing:
        raise RuntimeError(
            f"{', '.join(missing)} not found in {base.as_posix()}. Set {ENV_VAR} to a "
            f"bin directory that contains both ffmpeg and ffprobe."
        )
    return FFmpeg(Path(str(found["ffmpeg"])), Path(str(found["ffprobe"])))


def _subprocess_flags() -> dict[str, Any]:
    # Launching a console program from a GUI Houdini on Windows makes a console window flash.
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def run(
    executable: Path, args: Sequence[str], timeout: float = DEFAULT_TIMEOUT
) -> subprocess.CompletedProcess[str]:
    """Run, and on failure raise an exception carrying the tail of stderr."""
    try:
        proc = subprocess.run(
            [str(executable), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **_subprocess_flags(),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"{executable.name} did not finish within {timeout:g} s. Reduce the frame count "
            f"or resolution."
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Could not run {executable.as_posix()}: {exc}") from exc
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.strip().splitlines()[-12:])
        raise RuntimeError(f"{executable.name} failed (exit {proc.returncode}):\n{tail}")
    return proc


_LISTINGS: dict[tuple[str, str], frozenset[str]] = {}


def _listing(ff: FFmpeg, flag: str) -> frozenset[str]:
    """Names in the `-encoders` / `-filters` list. Read only once per executable."""
    key = (ff.ffmpeg.as_posix(), flag)
    if key not in _LISTINGS:
        proc = run(ff.ffmpeg, ["-hide_banner", flag], timeout=30)
        names = set()
        for line in proc.stdout.splitlines():
            parts = line.split()
            # The legend line is "V..... = Video" and the separator line is "------".
            if len(parts) >= 2 and parts[1] != "=":
                names.add(parts[1])
        _LISTINGS[key] = frozenset(names)
    return _LISTINGS[key]


def encoders(ff: FFmpeg) -> frozenset[str]:
    return _listing(ff, "-encoders")


def filters(ff: FFmpeg) -> frozenset[str]:
    return _listing(ff, "-filters")


def require_filters(ff: FFmpeg, names: Sequence[str]) -> None:
    missing = [name for name in names if name not in filters(ff)]
    if missing:
        raise RuntimeError(
            f"This ffmpeg lacks the {', '.join(missing)} filter: {ff.ffmpeg.as_posix()}. "
            f"Point {ENV_VAR} at an ffmpeg built with libfreetype (e.g. the gyan.dev full build)."
        )


def encode_args(ff: FFmpeg, output: Path, crf: int) -> tuple[str, list[str]]:
    """Encoder and arguments matching the output extension. If absent, says what is needed.

    crf is on the x264 scale (lower is better; at 18 it is hard to tell apart by eye).
    """
    ext = output.suffix.lower()
    if ext not in CONTAINERS:
        raise ValueError(
            f"Cannot write {ext or 'a file without an extension'}. Use one of {', '.join(CONTAINERS)}."
        )
    have = encoders(ff)
    chosen = next((name for name in CONTAINERS[ext] if name in have), None)
    if chosen is None:
        raise RuntimeError(
            f"This ffmpeg has no encoder for {ext} ({', '.join(CONTAINERS[ext])}): "
            f"{ff.ffmpeg.as_posix()}"
        )
    args = ["-c:v", chosen, "-pix_fmt", "yuv420p"]
    if chosen == "libx264":
        args += ["-crf", str(crf), "-preset", "medium"]
    elif chosen == "libopenh264":
        # No crf. The default quality mode is blurry, so give a generous bitrate.
        args += ["-b:v", "8M"]
    elif chosen == "libvpx-vp9":
        # The VP9 crf range (0-63) differs from x264, so it is mapped roughly.
        args += ["-crf", str(min(63, crf + 13)), "-b:v", "0", "-row-mt", "1"]
    if ext in (".mp4", ".mov"):
        args += ["-movflags", "+faststart"]
    return chosen, args


def filter_path(path: Path) -> str:
    """A path to put inside a filter string. Wrapped in single quotes with `:` protected."""
    text = path.as_posix()
    if "'" in text:
        raise ValueError(
            f"A path containing a single quote cannot go into an ffmpeg filter: {text}. "
            f"Move it to a path without quotes."
        )
    return "'" + text.replace("\\", "\\\\").replace(":", "\\:") + "'"


def drawtext(text_file: Path, font_file: Path | None, font_size: int) -> str:
    """A label with a semi-transparent box at the upper left."""
    parts = [f"textfile={filter_path(text_file)}", "expansion=none"]
    if font_file is not None:
        parts.append(f"fontfile={filter_path(font_file)}")
    margin = max(4, font_size // 2)
    parts += [
        f"fontsize={font_size}",
        "fontcolor=white",
        "box=1",
        "boxcolor=black@0.6",
        f"boxborderw={max(4, font_size // 5)}",
        f"x={margin}",
        f"y={margin}",
    ]
    return "drawtext=" + ":".join(parts)


def find_font(text: str, font_file: str | None) -> Path | None:
    """Font file to draw the label. For an ASCII label, None (the ffmpeg default font) is also fine."""
    if font_file:
        path = Path(font_file)
        if not path.is_file():
            raise ValueError(f"Font file not found: {path.as_posix()}. Pass a .ttf/.ttc/.otf path.")
        return path
    if text.isascii():
        return None
    for candidate in _cjk_font_candidates():
        if candidate.is_file():
            return candidate
    raise ValueError(
        f"Label {text!r} has non-ASCII characters but no font containing them was found. "
        f"Pass a .ttf/.ttc/.otf path as font_file; without a font they render as boxes."
    )


def _cjk_font_candidates() -> list[Path]:
    # The location of a default font with Korean glyphs is fixed per OS, so it is split by platform.
    if sys.platform == "win32":
        windir = os.environ.get("WINDIR")
        if not windir:
            return []
        fonts = Path(windir) / "Fonts"
        return [fonts / "malgun.ttf", fonts / "gulim.ttc"]
    if sys.platform == "darwin":
        return [
            Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
            Path("/System/Library/Fonts/Supplemental/AppleGothic.ttf"),
        ]
    fc_match = shutil.which("fc-match")
    if fc_match is None:
        return []
    try:
        proc = subprocess.run(
            [fc_match, "-f", "%{file}", ":lang=ko"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    found = proc.stdout.strip()
    return [Path(found)] if found else []


def _number(value: Any, kind: type = float) -> Any:
    try:
        return kind(value)
    except (TypeError, ValueError):
        return None


def _rate(value: Any) -> float | None:
    if not isinstance(value, str) or "/" not in value:
        return _number(value)
    num, _, den = value.partition("/")
    numerator, denominator = _number(num), _number(den)
    if not numerator or not denominator:
        return None
    return round(numerator / denominator, 3)


def probe(ff: FFmpeg, path: Path, count_frames: bool = True) -> dict[str, Any]:
    """Read a video/image file with ffprobe.

    With count_frames, the frame count is obtained by actually decoding. Turned off when only
    looking at the resolution of a single image.
    """
    args = ["-v", "error", "-select_streams", "v:0"]
    if count_frames:
        args.append("-count_frames")
    args += [
        "-show_entries", "stream=codec_name,width,height,avg_frame_rate,nb_read_frames:format=duration,size",
        "-of", "json",
        str(path),
    ]
    proc = run(ff.ffprobe, args, timeout=300)
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"No video stream found in {path.as_posix()}.")
    stream = streams[0]
    fmt = data.get("format") or {}
    return {
        "codec": stream.get("codec_name"),
        "width": _number(stream.get("width"), int),
        "height": _number(stream.get("height"), int),
        "frames": _number(stream.get("nb_read_frames"), int),
        "fps": _rate(stream.get("avg_frame_rate")),
        "duration_seconds": _number(fmt.get("duration")),
        "bytes": _number(fmt.get("size"), int),
    }
