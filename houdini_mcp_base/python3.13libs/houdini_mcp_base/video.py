"""Video tools: encode frames into a video and compare two sources side by side.

    make_video      Combine a camera OpenGL render, an image sequence or a video file into one video
    compare_videos  An A/B comparison video with two sources side by side (or stacked)

All video processing is done by the external ffmpeg at `FFMPEG_BIN_PATH` (see ffmpeg.py). Without the variable,
both tools stop before doing anything.

**The output video is made through a ROP.** If source is omitted, an OpenGL ROP is made or rewritten in `/out`
(camera, resolution, `$HIP/flip/<name>.$F4.jpg`) to bake the frames, and that
sequence is encoded. The ROP stays in the scene, so a person can pull the same frames again.
The viewport flipbook is used only for confirmation captures the model looks at (viewport_snapshot,
viewport_sequence).

Threads: the tools run on a worker thread (affinity any). Encoding takes tens of seconds,
and a ROP render grows with the frame count, easily exceeding the main thread limit (120 s). So
only the work that touches `hou` (path expansion, ROP preparation, range render) is cut into pieces and
handed to run_in_main_thread. The Houdini UI does not freeze between the pieces either.

Image sequences are passed as a concat list (ffconcat). Passing a file name pattern (image2)
would end reading at a missing frame. A missing frame writes the previous file once more
so the timing does not slip, and is noted in the response.

Linear images (EXR, HDR) are moved to sRGB display brightness with `exposure` and `zscale`.
zscale finds a conversion path only if the transfer, primaries and matrix of both input and output are all given
(measured - if any is missing: "no path between colorspaces"). ffmpeg 7 has no `-apply_trc` option
on the EXR decoder.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Literal

import hou

from houdini_mcp import AFFINITY_ANY, run_in_main_thread, tool, undoable

from . import ffmpeg, paths, rop, viewport

MAX_FRAMES = 2000
"""Upper limit on frames taken from one source."""

MAX_FOREGROUND_FRAMES = 200
"""Upper limit on frames to bake in the foreground with an OpenGL ROP when source is omitted."""

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".gif"})
"""Source extensions treated as video files. The rest are treated as image sequences."""

LINEAR_EXTENSIONS = frozenset({".exr", ".hdr"})
"""Images stored as linear values. They must be moved to display brightness."""

LINEAR_TO_SRGB = "zscale=tin=linear:t=iec61966-2-1:pin=709:p=709:min=709:m=709"

LAYOUTS = ("horizontal", "vertical")


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------


def _check_encode_options(fps: float, crf: int) -> None:
    if not 1 <= fps <= 240:
        raise ValueError(f"fps must be between 1 and 240: {fps}")
    if not 0 <= crf <= 51:
        raise ValueError(f"crf must be between 0 and 51 (lower is higher quality, usually 18-23): {crf}")


def _frame_list(start: float, end: float) -> list[float]:
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    count = int(round(end - start)) + 1
    if count > MAX_FRAMES:
        raise ValueError(
            f"{count} frames requested; at most {MAX_FRAMES} per call. Split the range."
        )
    return [start + index for index in range(count)]


def _ranges(frames: list[float]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    if not frames:
        return ""
    groups: list[list[float]] = [[frames[0], frames[0]]]
    for frame in frames[1:]:
        if frame - groups[-1][1] == 1:
            groups[-1][1] = frame
        else:
            groups.append([frame, frame])
    return ", ".join(f"{a:g}" if a == b else f"{a:g}-{b:g}" for a, b in groups)


def _natural_key(path: Path) -> list[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def _is_video_file(source: str) -> bool:
    return Path(source).suffix.lower() in VIDEO_EXTENSIONS and not paths.has_sequence_token(source)


# --------------------------------------------------------------------------
# Source - pieces that run on the main thread
# --------------------------------------------------------------------------


def _frame_path(source: str, frame: float) -> Path:
    """File of one frame. `$F4` is expanded by Houdini and `%04d` here."""
    text = paths.PRINTF_TOKENS.sub(lambda match: match.group() % int(round(frame)), source)
    return paths.to_path(text, frame)


def _sequence_files(
    source: str, start: float | None, end: float | None
) -> tuple[list[Path], dict[str, Any]]:
    if not paths.has_sequence_token(source):
        raise ValueError(
            f"{source!r} is neither a video file nor a frame sequence. Pass a video as "
            f"a {', '.join(sorted(VIDEO_EXTENSIONS))} file, or a sequence as a path with a "
            f"frame token such as $F4 or %04d."
        )
    info: dict[str, Any] = {"source": paths.to_parm(source)}
    if start is None and end is None:
        files, _ = paths.resolve_files(source, limit=MAX_FRAMES + 1)
        if not files:
            raise ValueError(
                f"No files match the sequence: {Path(paths.sequence_glob(source)).as_posix()}"
            )
        if len(files) > MAX_FRAMES:
            raise ValueError(f"More than {MAX_FRAMES} files. Narrow the range with start and end.")
        files.sort(key=_natural_key)
        info.update({"files": len(files), "first": files[0].name, "last": files[-1].name})
        return files, info
    if start is None or end is None:
        raise ValueError("Pass start and end together. Omit both to use every existing file.")

    frames = _frame_list(start, end)
    found = [_frame_path(source, frame) for frame in frames]
    exists = [path.is_file() for path in found]
    if not any(exists):
        raise ValueError(
            f"No files exist for frames {start:g}-{end:g}. First frame path: {found[0].as_posix()}"
        )
    missing = [frame for frame, ok in zip(frames, exists) if not ok]
    # A missing frame is filled with the file just before it (or the first existing one if the very first is missing).
    filled: list[Path] = []
    previous = found[exists.index(True)]
    for path, ok in zip(found, exists):
        if ok:
            previous = path
        filled.append(previous)
    info.update({"start": start, "end": end, "files": len(frames) - len(missing)})
    if missing:
        info["missing_frames"] = _ranges(missing)
    return filled, info


def _viewport_camera() -> str | None:
    """The path of the camera if the GUI viewport is looking through one."""
    if not hou.isUIAvailable():
        return None
    try:
        camera = viewport._scene_viewer().curViewport().camera()
    except (RuntimeError, hou.Error):
        return None
    return camera.path() if camera is not None else None


def _viewport_usd_camera() -> str | None:
    """The prim path if the GUI viewport is looking through a USD camera prim (None for an OBJ camera node)."""
    if not hou.isUIAvailable():
        return None
    try:
        port = viewport._scene_viewer().curViewport()
        if port.camera() is not None:
            return None
        return port.cameraPath() or None
    except (RuntimeError, AttributeError, hou.Error):
        return None


def _prepare_opengl_rop(
    name: str, camera: str | None, width: int, height: int, start: float | None, end: float | None
) -> dict[str, Any]:
    """Make or rewrite an OpenGL ROP and set camera, resolution, output and range."""
    usd_view = None if camera else _viewport_usd_camera()
    camera = camera or _viewport_camera()
    cam = hou.node(camera) if camera else None
    # Same decision as set_viewport_camera: the type name must start with cam to be a camera.
    if cam is None or not cam.type().name().startswith("cam"):
        cams = ", ".join(viewport._scene_cameras()) or "(none - create a cam with create_node)"
        usd_hint = (
            "make_video's OpenGL render accepts only OBJ camera nodes (USD camera prims are not supported). "
            "Create a cam under /obj and pass it as camera, or set loppath and cameraprim on an opengl ROP "
            "in /out, bake it with run_rop, and pass the resulting sequence as source."
        )
        if usd_view:
            what = f"The viewport is looking through USD camera prim {usd_view}. {usd_hint}"
        elif not camera:
            what = "The output video is rendered through a camera. Pass a camera path as camera, or point the viewport at a camera with set_viewport_camera and call again."
        elif cam is None:
            what = f"{camera}: no such node. If that was a USD camera prim path: {usd_hint}"
        else:
            what = f"{camera}: not a camera ({cam.type().name()}). Pass a camera node path as camera."
        raise ValueError(f"{what} Scene cameras: {cams}")
    first, last = hou.playbar.frameRange()
    first = float(first) if start is None else float(start)
    last = float(last) if end is None else float(end)
    frames = _frame_list(first, last)
    if len(frames) > MAX_FOREGROUND_FRAMES:
        raise ValueError(
            f"{len(frames)} frames requested; a foreground render allows at most {MAX_FOREGROUND_FRAMES} "
            f"(main-thread time limit, 120 s by default). For a long range, bake the OpenGL ROP with run_rop(background=True), "
            f"then encode with make_video(source='$HIP/flip/<name>.$F4.jpg')."
        )
    node = rop.ensure_rop("/out", "opengl", f"{name}_flipbook", f"OpenGL frames for video {name}")
    node.parm("camera").set(cam.path())
    node.parm("tres").set(1)
    node.parm("res1").set(int(width))
    node.parm("res2").set(int(height))
    rop.set_output(node, "picture", f"$HIP/flip/{name}.$F4.jpg")
    rop.set_range(node, first, last, 1.0)
    return {"rop": node.path(), "camera": cam.path(), "frames": frames}


def _render_opengl_range(rop_path: str, frames: list[float]) -> list[Path]:
    """Bake the whole range with the OpenGL ROP **in a single render() call**.

    Calling render() separately per frame makes the second call die inside the Vulkan renderer in hython
    (measured on 22.0.368: GR_FillAttributesVK::createNormalAttribute segfault).
    Giving the range at once is fine. So it bakes at once, and long ranges are refused up front.
    """
    node = hou.node(rop_path)
    try:
        node.render(frame_range=(frames[0], frames[-1], 1.0), verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(f"Render of {rop_path} failed: {exc}") from exc
    written = [Path(node.parm("picture").evalAsStringAtFrame(frame)) for frame in frames]
    missing = [p.as_posix() for p in written if not p.is_file()]
    if len(missing) == len(written):
        raise ValueError(f"{rop_path} wrote no files. First expected path: {missing[0]}")
    return written


# --------------------------------------------------------------------------
# Source preparation - worker thread
# --------------------------------------------------------------------------


class Source:
    """One ffmpeg input. Read with input_args, with pre_filter applied first."""

    def __init__(self, input_args: list[str], pre_filter: str, info: dict[str, Any], fps: float):
        self.input_args = input_args
        self.pre_filter = pre_filter
        self.info = info
        self.duration = float(info.get("duration_seconds") or 0.0) or info["frames"] / fps

    @property
    def width(self) -> int:
        return int(self.info["width"])

    @property
    def height(self) -> int:
        return int(self.info["height"])


def _concat_quote(path: Path) -> str:
    return "'" + path.as_posix().replace("'", "'\\''") + "'"


def _concat_input(files: list[Path], fps: float, list_file: Path) -> list[str]:
    duration = f"{1.0 / fps:.6f}"
    lines = ["ffconcat version 1.0"]
    for file in files:
        lines += [f"file {_concat_quote(file)}", f"duration {duration}"]
    # The duration of the last item applies only if a next item exists (concat demuxer convention).
    # The one extra frame that overflows is cut by -frames:v on the output.
    lines.append(f"file {_concat_quote(files[-1])}")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ["-f", "concat", "-safe", "0", "-i", str(list_file)]


def _image_source(
    ff: ffmpeg.FFmpeg, files: list[Path], info: dict[str, Any], fps: float, exposure: float, directory: Path
) -> Source:
    first = ffmpeg.probe(ff, files[0], count_frames=False)
    info.update({"frames": len(files), "width": first["width"], "height": first["height"]})
    pre = ""
    if files[0].suffix.lower() in LINEAR_EXTENSIONS:
        ffmpeg.require_filters(ff, ["zscale"] + (["exposure"] if exposure else []))
        pre = (f"exposure=exposure={exposure:g}," if exposure else "") + LINEAR_TO_SRGB + ","
        info["tone"] = f"linear -> sRGB, exposure {exposure:+g}"
    return Source(_concat_input(files, fps, directory / "frames.ffconcat"), pre, info, fps)


def _prepare_source(
    ff: ffmpeg.FFmpeg,
    source: str | None,
    start: float | None,
    end: float | None,
    fps: float,
    exposure: float,
    directory: Path,
    render: dict[str, Any] | None = None,
) -> Source:
    directory.mkdir()
    if source is None:
        if render is None:
            raise ValueError("source is empty. Pass a video file or a frame sequence path.")
        files, info = _render_frames(render)
        return _image_source(ff, files, info, fps, exposure, directory)

    if _is_video_file(source):
        if start is not None or end is not None:
            raise ValueError(
                "start/end do not apply to a video file source; the whole video is used. To trim, "
                "pass the original frame sequence as the source."
            )
        file = run_in_main_thread(paths.require_file, source)
        meta = ffmpeg.probe(ff, file)
        return Source(["-i", str(file)], "", {"kind": "video", "source": file.as_posix(), **meta}, fps)

    files, info = run_in_main_thread(_sequence_files, source, start, end)
    return _image_source(ff, files, {"kind": "images", **info}, fps, exposure, directory)


def _render_frames(render: dict[str, Any]) -> tuple[list[Path], dict[str, Any]]:
    """Bake the range with the OpenGL ROP. The render is done at once on the main thread."""
    files = run_in_main_thread(_render_opengl_range, render["rop"], render["frames"])
    return files, {
        "kind": "opengl_rop",
        "rop": render["rop"],
        "camera": render["camera"],
        "start": render["frames"][0],
        "end": render["frames"][-1],
        "sequence": files[0].parent.as_posix() if files else None,
    }


# --------------------------------------------------------------------------
# Encoding
# --------------------------------------------------------------------------


def _label_filter(text: str | None, font: Path | None, height: int, directory: Path, name: str) -> str:
    if not text:
        return ""
    text_file = directory / f"{name}.txt"
    text_file.write_text(text, encoding="utf-8")
    return "," + ffmpeg.drawtext(text_file, font, max(16, height // 18))


def _encode(
    ff: ffmpeg.FFmpeg,
    sources: list[Source],
    graph: str,
    target: Path,
    fps: float,
    frames: int,
    codec_args: list[str],
) -> dict[str, Any]:
    args = ["-y", "-hide_banner", "-loglevel", "error"]
    for source in sources:
        args += source.input_args
    args += [
        "-filter_complex", graph,
        "-map", "[out]",
        "-frames:v", str(frames),
        "-r", f"{fps:g}",
        *codec_args,
        str(target),
    ]
    ffmpeg.run(ff.ffmpeg, args)
    if not target.is_file():
        raise RuntimeError(f"ffmpeg finished but the file does not exist: {target.as_posix()}")
    return ffmpeg.probe(ff, target)


def _fonts_for(labels: list[str | None], font_file: str | None) -> Path | None:
    text = "".join(label for label in labels if label)
    return ffmpeg.find_font(text, font_file) if text else None


def _output_entry(output: str) -> dict[str, Any]:
    entry = paths.describe(output)
    entry.pop("exists", None)
    return entry


def _even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


@tool(writes=True, affinity=AFFINITY_ANY)
def make_video(
    output: str,
    source: str | None = None,
    start: float | None = None,
    end: float | None = None,
    fps: float = 24.0,
    width: int = 1280,
    height: int = 720,
    camera: str | None = None,
    label: str | None = None,
    font_file: str | None = None,
    exposure: float = 0.0,
    crf: int = 18,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Encode a camera OpenGL render or an image sequence into one video, then re-read it to verify.

    With source omitted, it creates or reuses the OpenGL ROP `/out/<output name>_flipbook`,
    bakes start-end through camera into `$HIP/flip/<name>.$F4.jpg`, and encodes that. The ROP
    stays in the scene so a person can re-render the same frames. Simulations cook from the
    earliest frame, so the first run is slow. For a quick check by the model, viewport_sequence
    is better.

    Fails without doing anything if the `FFMPEG_BIN_PATH` environment variable (the bin
    directory holding ffmpeg and ffprobe) is not set.

    Args:
        output: Video path to write: .mp4 / .mov / .mkv / .webm. Variables such as $HIP are allowed.
        source: Omit to bake an OpenGL ROP (`/out/<name>_flipbook`) render through camera. For an image sequence, a path with a frame token such as `$HIP/render/beauty.$F4.exr` or `.../frame.%04d.png`. A video file (.mp4 etc.) is re-encoded with the label added.
        start: First frame. For the OpenGL render, defaults to the playbar start. For a sequence, omitting both start and end uses every existing file.
        end: Last frame (inclusive).
        fps: Frames per second.
        width: Width in pixels of the OpenGL render. Sequences keep their original size.
        height: Height in pixels of the OpenGL render.
        camera: Camera for the OpenGL render. Example: /obj/shot_cam. Omit to use the camera the
            viewport is looking through (GUI). If there is no camera, it stops and lists the scene's cameras.
        label: Text placed in the top left. Example: "flag loop - after relax"
        font_file: Label font (.ttf/.ttc/.otf). Omit to use ffmpeg's default font for Latin text, or an OS font for Korean text.
        exposure: Exposure (stops) added to linear images such as EXR/HDR. Ignored for other images.
        crf: Quality. Lower is better and larger; 18 is visually near-lossless.
        overwrite: True to overwrite an existing file.
    """
    ff = ffmpeg.require_ffmpeg()
    _check_encode_options(fps, crf)
    encoder, codec_args = ffmpeg.encode_args(ff, Path(output), crf)
    ffmpeg.require_filters(ff, ["fps", "scale", "setsar"] + (["drawtext"] if label else []))
    font = _fonts_for([label], font_file)
    target = run_in_main_thread(paths.prepare_output, output, overwrite)
    render = None
    if source is None:
        if not (16 <= width <= viewport.MAX_SIDE and 16 <= height <= viewport.MAX_SIDE):
            raise ValueError(f"Keep each resolution side between 16 and {viewport.MAX_SIDE}: {width}x{height}")
        name = re.sub(r"[^A-Za-z0-9_]", "_", target.name.split(".")[0]) or "video"
        # Creating and setting up the ROP changes the scene, so it is bundled into one Undo (the render is
        # not subject to Undo).
        prepare = undoable("Prepare video ROP")(_prepare_opengl_rop)
        render = run_in_main_thread(prepare, name, camera, width, height, start, end)

    with tempfile.TemporaryDirectory(prefix="hmcp_video_") as tmp:
        work = Path(tmp)
        src = _prepare_source(ff, source, start, end, fps, exposure, work / "source", render=render)
        text = _label_filter(label, font, src.height, work, "label")
        graph = (
            f"[0:v]{src.pre_filter}fps={fps:g},setsar=1{text},"
            f"scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[out]"
        )
        expected = max(1, round(src.duration * fps))
        result = _encode(ff, [src], graph, target, fps, expected, codec_args)

    response: dict[str, Any] = {
        "output": {**run_in_main_thread(_output_entry, output), **paths.file_stat(target)},
        "encoder": encoder,
        "video": result,
        "source": src.info,
        "ffmpeg": ff.describe(),
    }
    if font is not None:
        response["font"] = font.as_posix()
    warnings = []
    if src.info.get("missing_frames"):
        warnings.append(f"Missing frames {src.info['missing_frames']} were filled with the previous frame.")
    if result.get("frames") and result["frames"] != expected:
        warnings.append(f"Expected {expected} frames but the video has {result['frames']}.")
    if warnings:
        response["warnings"] = warnings
    return response


@tool(writes=True, affinity=AFFINITY_ANY)
def compare_videos(
    a: str,
    b: str,
    output: str,
    label_a: str | None = "A",
    label_b: str | None = "B",
    layout: Literal["horizontal", "vertical"] = "horizontal",
    start: float | None = None,
    end: float | None = None,
    fps: float = 24.0,
    size: int | None = None,
    font_file: str | None = None,
    exposure: float = 0.0,
    crf: int = 18,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Encode an A/B comparison video with two sources side by side (or stacked), then re-read it to verify.

    Shows before and after on the same timeline. Each source may be a video file or an
    image sequence, and the two may be mixed. If lengths differ, the shorter one holds
    its last frame until the longer one ends.

    If a video already has a label baked in by make_video, pass None as its label here;
    otherwise the labels overlap in the same spot and become unreadable.

    Fails without doing anything if the `FFMPEG_BIN_PATH` environment variable (the bin
    directory holding ffmpeg and ffprobe) is not set.

    Args:
        a: Left (top) source. A video file, or an image sequence path with a `$F4` or `%04d` frame token.
        b: Right (bottom) source. Same formats as a.
        output: Video path to write: .mp4 / .mov / .mkv / .webm.
        label_a: Text for a. Empty string or None adds none. Example: "before"
        label_b: Text for b. Example: "after relax x80"
        layout: "horizontal" (side by side) or "vertical" (stacked).
        start: First frame of image-sequence sources; ignored for video file sources. Omit to use every existing file.
        end: Last frame (inclusive) of image-sequence sources.
        fps: Frames per second. Image sequences are read at this rate and the result is written at it.
        size: Common height for horizontal, common width for vertical (pixels). Defaults to the smaller of the two sources.
        font_file: Label font (.ttf/.ttc/.otf). Omit to use ffmpeg's default font for Latin text, or an OS font for Korean text.
        exposure: Exposure (stops) added to linear image sources such as EXR/HDR.
        crf: Quality. Lower is better and larger.
        overwrite: True to overwrite an existing file.
    """
    ff = ffmpeg.require_ffmpeg()
    _check_encode_options(fps, crf)
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {', '.join(LAYOUTS)}: {layout!r}")
    encoder, codec_args = ffmpeg.encode_args(ff, Path(output), crf)
    required = ["fps", "scale", "setsar", "tpad", "hstack" if layout == "horizontal" else "vstack"]
    if label_a or label_b:
        required.append("drawtext")
    ffmpeg.require_filters(ff, required)
    font = _fonts_for([label_a, label_b], font_file)
    target = run_in_main_thread(paths.prepare_output, output, overwrite)

    def bounds(source: str) -> tuple[float | None, float | None]:
        # start/end are passed only to image sequence sources. A video file source uses the whole.
        return (None, None) if _is_video_file(source) else (start, end)

    with tempfile.TemporaryDirectory(prefix="hmcp_compare_") as tmp:
        work = Path(tmp)
        src_a = _prepare_source(ff, a, *bounds(a), fps, exposure, work / "a")
        src_b = _prepare_source(ff, b, *bounds(b), fps, exposure, work / "b")

        if layout == "horizontal":
            common = _even(size or min(src_a.height, src_b.height))
            scale, stack, label_height = f"scale=-2:{common}", "hstack", common
        else:
            common = _even(size or min(src_a.width, src_b.width))
            scale, stack = f"scale={common}:-2", "vstack"
            label_height = int(min(s.height * common / max(1, s.width) for s in (src_a, src_b)))

        longest = max(src_a.duration, src_b.duration)
        expected = max(1, round(longest * fps))
        branches = []
        for index, (src, label, name) in enumerate(((src_a, label_a, "a"), (src_b, label_b, "b"))):
            # Extending by seconds (stop_duration) comes up one frame short because of rounding (measured).
            # Give it by frame count.
            pad = expected - round(src.duration * fps)
            hold = f",tpad=stop_mode=clone:stop={pad}" if pad > 0 else ""
            text = _label_filter(label, font, label_height, work, f"label_{name}")
            branches.append(f"[{index}:v]{src.pre_filter}fps={fps:g}{hold},{scale},setsar=1{text}[{name}]")
        graph = ";".join(branches) + (
            f";[a][b]{stack}=inputs=2,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[out]"
        )
        result = _encode(ff, [src_a, src_b], graph, target, fps, expected, codec_args)

    response: dict[str, Any] = {
        "output": {**run_in_main_thread(_output_entry, output), **paths.file_stat(target)},
        "encoder": encoder,
        "layout": layout,
        "video": result,
        "a": src_a.info,
        "b": src_b.info,
        "ffmpeg": ff.describe(),
    }
    if font is not None:
        response["font"] = font.as_posix()
    warnings = []
    for key, src in (("a", src_a), ("b", src_b)):
        if src.info.get("missing_frames"):
            warnings.append(f"Missing frames {src.info['missing_frames']} in {key} were filled with the previous frame.")
    if abs(src_a.duration - src_b.duration) > 0.5 / fps:
        warnings.append(
            f"Lengths differ (a {src_a.duration:.2f} s, b {src_b.duration:.2f} s). The shorter one "
            f"holds its last frame until the longer one ends."
        )
    if result.get("frames") and result["frames"] != expected:
        warnings.append(f"Expected {expected} frames but the video has {result['frames']}.")
    if warnings:
        response["warnings"] = warnings
    return response
