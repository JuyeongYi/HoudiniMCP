"""Read and write channels as Houdini-format files (.clip/.bclip, .chan/.bchan) and analyze audio files (.wav/.aif/.aiff).

**The two formats are different paths.** Confirmed by measurement; they do not cross over.

    .clip .bclip .bclip.sc   CHOP clip.  hou.ChopNode.saveClip / hou.Clip
    .chan .bchan             Parameter channel. hscript chwrite / chread
    .wav .aif .aiff          Audio. The File CHOP reads them as they are.

`chopnode.saveClip("x.chan")` fails, and `chwrite ... x.clip` gives
"Unrecognized channel extension". The File CHOP reads all four (plus audio) -
but `.chan`/`.bchan` carry no channel names, so they come in as `chan0`, `chan1`...

`.chan` is column text, so Maya or Nuke can read it. Use it when exchanging with other DCCs.

When `import_channels` reads audio (.wav/.aif/.aiff), it does not stop at creating a File CHOP
but also analyzes the waveform (length, sample rate, per-channel peak, RMS, clipping,
envelope). This is because right after reading, the model needs to know immediately whether
there is actually sound in it and whether the scene FPS and the sample rate match. The analysis
uses the tracks the File CHOP cooked, so it is not tied to a format. In Houdini 22.0.368 it was
measured that the File CHOP reads .wav and hand-written 16bit PCM .aif/.aiff (Python 3.13 has
no `aifc`, so struct was used). Other formats were not checked and are treated as channel
files (no analysis).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _common as c
from . import _paths as paths

CLIP_SUFFIXES = (".clip", ".bclip", ".bclip.sc")
"""CHOP clip formats. saveClip decides the format from the extension."""

CHAN_SUFFIXES = (".chan", ".bchan")
"""Parameter channel formats. Only hscript chwrite/chread handles them."""

AUDIO_SUFFIXES = (".wav", ".aif", ".aiff")
"""Extensions treated as audio and analyzed as waveforms. Only those measured to be read by the File CHOP are included."""

ENVELOPE_POINTS = 64
"""Number of audio envelope points. One maximum amplitude per segment."""


def _envelope(values: numpy.ndarray, points: int) -> list[float]:
    """Maximum absolute value per segment. For audio, even-interval picking does not keep the shape.

    Picking 64 out of 44,100 samples gives noise, not a waveform. Taking the maximum
    amplitude per segment is what shows where the sound is loud.
    """
    if values.size == 0:
        return []
    points = max(min(points, values.size), 1)
    usable = values.size - (values.size % points)
    blocks = numpy.abs(values[:usable]).reshape(points, -1)
    return [round(float(v), 6) for v in blocks.max(axis=1)]


def _suffix_of(path: Path) -> str:
    """Also recognizes double extensions such as `.bclip.sc`."""
    name = path.name.lower()
    for suffix in CLIP_SUFFIXES + CHAN_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return path.suffix.lower()


def _hscript_path(path: Path) -> str:
    """The path to pass as an hscript argument. Wrapping in double quotes lets paths with spaces work (measured).

    Houdini accepts slash paths on any platform. hscript reads backslashes as escapes, so
    they are converted only here.
    """
    text = path.as_posix()
    # Even inside double quotes hscript evaluates expressions in backticks - it reaches the shell through system() (measured).
    # Block it regardless of policy. A file path never needs a backtick.
    for char, label in (('"', "a double quote"), ("`", "a backtick")):
        if char in text:
            raise ValueError(f"The path contains {label} and cannot be passed to hscript: {text}")
    return f'"{text}"'


def _run_hscript(command: str, what: str) -> str:
    out, err = hou.hscript(command)
    if err.strip():
        raise ValueError(f"{what} failed: {err.strip()}")
    return out.strip()


@tool()
@undoable("Export channels to file")
def export_channels(
    path: str,
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
    step: float = 1.0,
) -> dict[str, Any]:
    """Write a CHOP's output channels to a clip file (not parameter keyframes); channel names are kept.

    Creates or reuses a channel ROP in `/out` (`rop_channel_<node name>`) and
    cooks it; exporting the same source again reuses the same ROP. Use it to send
    the data to disk and get only a path instead of streaming all samples to the model.

    The extension picks the format: `.clip` text, `.bclip` binary, `.bclip.sc`
    Blosc-compressed. `.chan` cannot be written here; it is a parameter channel
    format, use export_parm_channels.

    start_frame/end_frame/step are stored in the ROP's f1/f2/f3 so the scene
    records the intended range (the same ROP button can rerun it later).
    Note: like `saveClip`, the channel ROP does NOT trim the content to this
    range; it writes the full evaluated track (measured in Houdini 22.0.368).
    To export a sub-range, narrow the source first (shift or a trim CHOP via
    apply_chop_filter) and pass that node.

    Args:
        path: CHOP path.
        file_path: Output file path (.clip / .bclip / .bclip.sc). Variables such as $HIP are kept as written.
        start_frame: First frame recorded on the ROP. If omitted, only the current frame is cooked.
        end_frame: Last frame (inclusive). Defaults to start_frame.
        step: Frame step for the range. Default 1.
    """
    node = c.require_chop(path)
    paths.require_resolved(file_path)
    target = paths.to_path(file_path)
    suffix = _suffix_of(target)
    if suffix not in CLIP_SUFFIXES:
        extra = (
            " .chan/.bchan is a parameter channel format; use export_parm_channels."
            if suffix in CHAN_SUFFIXES
            else ""
        )
        raise ValueError(
            f"A clip extension must be one of {', '.join(CLIP_SUFFIXES)}: "
            f"{target.name}.{extra}"
        )

    rop_name = f"rop_channel_{node.name()}"
    rop = c.ensure_rop(
        "/out", "channel", rop_name, f"Exports {node.path()} to a CHOP clip file."
    )
    rop.parm("choppath").set(node.path())
    paths.ensure_parent(target)
    rop.parm("chopoutput").set(paths.to_parm(file_path))
    mkpath = rop.parm("mkpath")
    if mkpath is not None:
        mkpath.set(1)
    window = c.set_range(rop, start_frame, end_frame, step)

    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{rop.path()} failed to run: {exc} "
            f"Check directory permissions and that the CHOP actually produces channels."
        ) from exc

    tracks = c.cooked_tracks(node)
    return {
        "path": node.path(),
        "rop": rop.path(),
        "frames": window,
        "file": paths.describe(file_path),
        "format": suffix,
        "bytes": target.stat().st_size if target.exists() else 0,
        "channels": [track.name() for track in tracks],
        "samples": tracks[0].numSamples() if tracks else 0,
        "sample_rate": float(node.sampleRate()),
    }


@tool()
@undoable("Import channel file")
def import_channels(
    parent: str,
    file_path: str,
    comment: str,
    name: str | None = None,
    envelope_points: int = ENVELOPE_POINTS,
    set_audio_flag: bool = False,
) -> dict[str, Any]:
    """Read a channel file into a File CHOP and report what actually came in.

    Reads `.clip` / `.bclip` / `.chan` / `.bchan` and audio (`.wav` / `.aif` / `.aiff`).
    `.chan`/`.bchan` carry no channel names, so channels are named `chan0`,
    `chan1`...; add a rename CHOP afterwards if names matter. For audio it also
    analyzes the waveform: duration (s), sample rate, channel count and, per
    channel, peak, RMS, clipped-sample count and a per-block max-amplitude
    envelope. Envelope peaks are the loud spots; pick those frames to drive animation.

    Audio sample rate differs from scene FPS. To use it per frame, match it to
    the scene FPS with the `resample` filter of apply_chop_filter; compare the
    returned `scene_fps` and `sample_rate` to see whether that is needed.

    Args:
        parent: CHOP network path.
        file_path: File to read. Variables such as $HIP are kept as written on the File CHOP.
        comment: What this channel data is. Write it in English.
        name: Node name. Houdini picks one if omitted.
        envelope_points: Number of audio envelope points (ignored for non-audio). Default 64.
        set_audio_flag: If True, mark this CHOP as the scene's audio source.
            Raises an error unless the file is audio (.wav/.aif/.aiff).
    """
    try:
        source = paths.require_file(file_path)
    except ValueError as exc:
        raise ValueError(
            f"{exc} Write the file first with export_channels or export_parm_channels, or check the path."
        ) from exc

    suffix = _suffix_of(source)
    is_audio = suffix in AUDIO_SUFFIXES
    if set_audio_flag and not is_audio:
        raise ValueError(
            f"set_audio_flag only applies to audio files: {source.name} "
            f"(only {', '.join(AUDIO_SUFFIXES)} count as audio)."
        )
    if envelope_points < 1:
        raise ValueError(f"envelope_points must be at least 1: {envelope_points}")

    net = c.require_chop_parent(parent)
    # Set the original on the parameter. `$HIP` resolves even after the scene is moved.
    node = c.build(net, "file", comment, name, {"file": paths.to_parm(file_path)})

    if is_audio:
        tracks = c.cooked_tracks(node)
        if not tracks:
            raise ValueError(
                f"No channels could be read from {source}. Check that the format is "
                f"one the Houdini 22 File CHOP can read (.wav/.aif/.aiff are verified)."
            )

        rate = float(node.sampleRate())
        count = tracks[0].numSamples()
        channels = []
        for track in tracks:
            values = c.track_values(track)
            magnitude = numpy.abs(values)
            peak = float(magnitude.max()) if magnitude.size else 0.0
            channels.append(
                {
                    "name": track.name(),
                    "samples": int(values.size),
                    "peak": peak,
                    "rms": float(numpy.sqrt(numpy.mean(values**2))) if values.size else 0.0,
                    "clipped_samples": int((magnitude > 1.0).sum()),
                    "silent": peak < 1e-6,
                    "envelope": _envelope(values, envelope_points),
                }
            )

        if set_audio_flag:
            node.setAudioFlag(True)

        scene_fps = float(hou.fps())
        return {
            "path": node.path(),
            "name": node.name(),
            "type": node.type().name(),
            "comment": node.comment(),
            "file": paths.describe(file_path),
            "format": suffix,
            "sample_rate": rate,
            "samples": int(count),
            "duration_seconds": round(count / rate, 6) if rate else None,
            "channel_count": len(channels),
            "channels": channels,
            "scene_fps": scene_fps,
            "audio_flag": node.isAudioFlagSet(),
            "warnings": list(node.warnings()),
            "hint": (
                f"Sample rate {rate:g} differs from scene FPS {scene_fps:g}. "
                f"To use it per frame, pass strength={scene_fps:g} to the "
                f"resample filter of apply_chop_filter."
                if rate and abs(rate - scene_fps) > 1e-6
                else None
            ),
        }

    report = c.node_report(node)
    report["file"] = paths.describe(file_path)
    report["format"] = suffix
    if report["format"] in CHAN_SUFFIXES:
        report["hint"] = (
            ".chan/.bchan files have no channel names, so channels are named chan0, chan1... "
            "Add a rename CHOP afterwards if you need names."
        )
    return report


@tool(writes=True)
def export_parm_channels(
    parms: Sequence[str],
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
) -> dict[str, Any]:
    """Write parameter keyframes (animation) to `.chan` / `.bchan` (not a CHOP node's output) for other DCCs.

    `.chan` is raw text with one line per frame and one column per channel.
    Maya and Nuke read it, so use it to hand animation to other tools. CHOP
    clips (`.clip`) only work between Houdini sessions.

    Column order is the order of `parms`; pass the same order when reading back.

    This bypasses the ROP rule: the channel ROP used by export_channels
    (`chopoutput`) cannot write .chan/.bchan (measured), so it writes directly
    with hscript `chwrite`.

    Args:
        parms: Parameter paths to export, e.g. ["/obj/cam/tx", "/obj/cam/ty"].
        file_path: Output file (.chan or .bchan). Variables such as $HIP are kept as written.
        start_frame: First frame. Defaults to the scene's global start.
        end_frame: Last frame (inclusive). Defaults to the scene's global end.
    """
    if not parms:
        raise ValueError(
            "parms is empty. Pass the parameter paths to export. "
            "list_animated_parms shows which parameters are animated."
        )

    paths.require_resolved(file_path)
    target = paths.to_path(file_path)
    if _suffix_of(target) not in CHAN_SUFFIXES:
        raise ValueError(
            f"A parameter channel extension must be one of {', '.join(CHAN_SUFFIXES)}: "
            f"{target.name}. To write CHOP output, use export_channels."
        )

    resolved = [c.resolve_parm(ref) for ref in parms]
    paths.ensure_parent(target)

    playback = hou.playbar.frameRange()
    first = float(playback[0]) if start_frame is None else float(start_frame)
    last = float(playback[1]) if end_frame is None else float(end_frame)
    columns = " ".join(parm.path() for parm in resolved)
    message = _run_hscript(
        f"chwrite -f {first} {last} {columns} {_hscript_path(target)}",
        f"Writing channels to {target}",
    )

    return {
        "file": paths.describe(file_path),
        "format": _suffix_of(target),
        "bytes": target.stat().st_size if target.exists() else 0,
        "columns": [parm.path() for parm in resolved],
        "frame_range": [first, last],
        "message": message,
        "hint": "When reading back, pass the parameters to import_parm_channels in the same order.",
    }


@tool()
@undoable("Import parameter channels")
def import_parm_channels(
    parms: Sequence[str],
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
) -> dict[str, Any]:
    """Read a `.chan` / `.bchan` file into parameter keyframes (no CHOP node is created).

    The inverse of export_parm_channels. Columns map to parameters in order, so
    pass the same order as when writing.

    The result lists each parameter's key count and values so you can confirm
    the data arrived.

    Args:
        parms: Parameter paths to receive the data, in column order.
        file_path: File to read (.chan or .bchan). Variables such as $HIP are kept as written.
        start_frame: First frame to load. Defaults to the scene's global start.
        end_frame: Last frame (inclusive). Defaults to the scene's global end.
    """
    source = paths.require_file(file_path)
    if _suffix_of(source) not in CHAN_SUFFIXES:
        raise ValueError(
            f"This tool only reads {', '.join(CHAN_SUFFIXES)}: {source.name}. "
            f"Read clip files into a File CHOP with import_channels."
        )
    if not parms:
        raise ValueError("parms is empty. Pass the parameter paths to receive the data.")

    resolved = [c.resolve_parm(ref) for ref in parms]
    playback = hou.playbar.frameRange()
    first = float(playback[0]) if start_frame is None else float(start_frame)
    last = float(playback[1]) if end_frame is None else float(end_frame)
    columns = " ".join(parm.path() for parm in resolved)
    message = _run_hscript(
        f"chread -f {first} {last} {columns} {_hscript_path(source)}",
        f"Reading channels from {source}",
    )

    loaded = [
        {
            "parm": parm.path(),
            "keyframes": len(parm.keyframes()),
            "value_at_start": parm.evalAtFrame(first),
            "value_at_end": parm.evalAtFrame(last),
        }
        for parm in resolved
    ]
    empty = [entry["parm"] for entry in loaded if entry["keyframes"] == 0]
    return {
        "file": paths.describe(file_path),
        "format": _suffix_of(source),
        "frame_range": [first, last],
        "count": len(loaded),
        "loaded": loaded,
        "message": message,
        "empty_parms": empty,
        "hint": (
            "Some parameters received no keys. Check that the file's column count "
            "matches the number of parameters given."
            if empty
            else None
        ),
    }
