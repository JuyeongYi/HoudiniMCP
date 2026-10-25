"""Export Copernicus layers to disk through image ROPs and verify the written files.

    export_cop_layers  Write one or more outputs of a COP node to files with an `image` ROP, then read them back to verify

Follows the repository rule ("outputs that go to disk are made with a ROP") - layer buffers
are not written to files directly. Writing directly with `hou.ImageLayer.setAllBufferElements` /
`hou.saveImageDataToFile` could avoid the watermark of Apprentice/Education licenses, but that
would circumvent the license restriction, so it is not done (see cop.md). The `preview` module
reads layer buffers only for previews and numeric checks (tool responses) and never exports them to files.

Measured (Houdini 22.0.368): the node type name of the driver ROP that bakes COP to files in
/out is **`image`** (Driver category). `rop_image` is a different node from it, a ROP COP
placed **inside** a copnet (Cop category, hou.RopNode). This tool uses `image` in /out. There is a
multi-AOV multiparm (`outputaovs`/`aov{N}`/`port{N}`/`raw{N}`/`useport{N}`) but filename tokens
such as `$AOV` are not supported - hooking several AOVs on one ROP gives a single file with
several channels (measured). So this tool places a separate `image` ROP for each output so
that each output gets its own file.

Color conversion (color="auto"): it cannot be decided from typeInfo alone - measured: even
procedurally made color layers such as constant (RGB) and ramp have typeInfo `Raw`, not `Color`.
So the following rules are used.
- typeInfo `Color` -> convert (OCIO)
- Data type RGB/RGBA with typeInfo `Raw`, and the file is a display 8-bit format
  (png/jpg/jpeg/tga/bmp) -> treat as color and convert. Otherwise a linear 0.5 goes into the
  PNG as 0.5 and looks dark to a reader that reads it as sRGB (measured: raw mean 0.503, converted 0.737).
- Anything else (Mono/UV/ID, typeInfo Normal/OffsetNormal/Position/SDF/Height etc., or a
  linear format such as EXR) -> raw. When RGB/RGBA+Raw was chosen as raw, `color_warning`
  is attached to tell it to use color="converted" if it is a color map.
The normal of heighttonormal has data type RGB but typeInfo OffsetNormal, so it is raw.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import ensure_rop, frame_list, has_frame_token, sanitize_name, set_range

MAX_VERIFY_FRAMES = 20
"""Upper limit on the number of frames read back to verify. For a longer sequence only this many from the start are looked at."""

_COLOR_ENUM = "Color"
_RAW_ENUM = "Raw"
_COLOR_DATA_TYPES = ("RGB", "RGBA")
_DISPLAY_EXTS = (".png", ".jpg", ".jpeg", ".tga", ".bmp")
"""Display-referred 8-bit formats. Writing a color map here as raw makes it look dark."""

MAX_RESOLUTION = 16384


def _to_parm(text: str) -> str:
    """The original to put into node parameters. Variables kept, separators normalized to slashes.

    Putting a path containing backslashes into a ROP parameter makes the write fail (same as measured in base/paths.py).
    """
    normalized = str(text).strip()
    if os.sep != "/":
        normalized = normalized.replace(os.sep, "/")
    return normalized


def _enum_name(value: Any) -> str:
    return str(value).rsplit(".", 1)[-1]


def _cop_node(path: str) -> hou.CopNode:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    if not isinstance(node, hou.CopNode):
        raise ValueError(
            f"{path} is not a Copernicus COP node ({node.type().category().name()}). "
            f"Pass the path of a node inside a copnet."
        )
    try:
        node.cook()
    except hou.OperationFailed:
        pass
    return node


def _resolve_outputs(node: hou.CopNode, outputs: list[str]) -> list[tuple[int, str]]:
    labels = list(node.outputLabels())
    if not labels:
        raise ValueError(
            f"{node.path()} has no outputs. A file COP gets outputs from its `aovs` "
            "multiparm, not from the path alone: set filename, then press the `addaovs` "
            "button so the file's layers (e.g. C) become outputs."
        )
    resolved: list[tuple[int, str]] = []
    for spec in outputs:
        if spec.isdigit():
            index = int(spec)
        elif spec in labels:
            index = labels.index(spec)
        else:
            index = -1
        if not 0 <= index < len(labels):
            listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
            raise ValueError(f"{node.path()} has no output '{spec}'. Outputs: {listed}")
        resolved.append((index, labels[index]))
    return resolved


def _type_info(node: hou.CopNode, index: int) -> str | None:
    try:
        layer = node.layer(index)
    except hou.OperationFailed:
        return None
    if layer is None:
        return None
    return _enum_name(layer.typeInfo())


def _raw_flag(
    color: str, type_info: str | None, data_type: str, extension: str
) -> tuple[bool, str, str | None]:
    """(whether raw, reason, warning). The rules are in the module docstring section "Color conversion". The reason and warning strings go to the model."""
    if color == "raw":
        return True, 'override: color="raw"', None
    if color == "converted":
        return False, 'override: color="converted"', None
    if type_info == _COLOR_ENUM:
        return False, f"auto: typeInfo={type_info} -> treated as color data, converted", None
    rgb_raw = data_type in _COLOR_DATA_TYPES and type_info == _RAW_ENUM
    if rgb_raw and extension in _DISPLAY_EXTS:
        return False, (
            f"auto: {data_type}/typeInfo=Raw written to a display format ({extension}) -> treated as color, converted"
        ), None
    warning = None
    if rgb_raw:
        warning = (
            f"{data_type} output (typeInfo=Raw) was written raw (linear) to {extension or '(no extension)'}. "
            'If it is a color map such as albedo, export again with color="converted"; if it is data such as a normal or mask, leave it.'
        )
    return True, f"auto: {data_type}/typeInfo={type_info or 'unreadable'} -> written raw", warning


def _check_resolution(resolution: list[int] | None) -> None:
    if resolution is None:
        return
    valid = (
        len(resolution) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in resolution)
        and all(0 < v <= MAX_RESOLUTION for v in resolution)
    )
    if not valid:
        raise ValueError(
            f"resolution must be two integers [width, height] in 1..{MAX_RESOLUTION}: {resolution}. "
            "Example: [2048, 2048]. Omit it to use the network's default resolution."
        )


def _verify_file(rop: hou.RopNode, frame: float) -> dict[str, Any]:
    parm = rop.parm("copoutput")
    try:
        resolved = parm.evalAtFrame(frame)
    except hou.OperationFailed as exc:
        return {"frame": frame, "exists": False, "error": str(exc)}
    path = Path(resolved)
    entry: dict[str, Any] = {"frame": frame, "path": path.as_posix(), "exists": path.is_file()}
    if not entry["exists"]:
        return entry
    try:
        import OpenImageIO as oiio

        buf = oiio.ImageBuf(str(path))
        spec = buf.spec()
        if spec.width <= 0 or spec.height <= 0:
            entry["read_error"] = buf.geterror() or "could not read the file"
            return entry
        stats = oiio.ImageBufAlgo.computePixelStats(buf)
        entry.update({
            "resolution": [spec.width, spec.height],
            "channels": spec.nchannels,
            "channel_names": list(spec.channelnames),
            "format": str(spec.format),
            "stats": {"min": list(stats.min), "max": list(stats.max), "avg": list(stats.avg)},
        })
    except Exception as exc:  # noqa: BLE001 - the file exists, so report its existence and put in only the read error
        entry["read_error"] = f"{type(exc).__name__}: {exc}"
    return entry


@tool()
@undoable("Export COP layers")
def export_cop_layers(
    cop_path: str,
    outputs: list[str],
    file_pattern: str,
    comment: str,
    frame_range: list[float] | None = None,
    color: Literal["auto", "raw", "converted"] = "auto",
    resolution: list[int] | None = None,
) -> dict[str, Any]:
    """Export COP node outputs to files through `image` ROPs, then read them back to verify.

    Creates (or reuses) one `image` ROP per output and writes one file each;
    putting several AOVs on one ROP would merge channels into a single file
    because there is no filename token for them. The ROP is pressed rather than
    writing layer buffers directly, and the written files are re-read with
    OpenImageIO to check resolution, channels and statistics.

    Args:
        cop_path: COP node to export, e.g. "/img/tex/worley1".
        outputs: Outputs to export, by name (see cop_layer_info or the `ports` of
            node_type_info(category="Cop", type_name=...)) or as numeric index
            strings, e.g. ["dist1", "2"].
        file_pattern: Output file path as written (variables like $HIP allowed).
            With two or more outputs it must contain the "{output}" placeholder
            (filled with the output name). When exporting several frames it must
            also contain a frame token such as "$F4".
            Example: "$HIP/tex/{output}.$F4.exr".
        comment: Comment for each ROP created or reused; say why this export
            exists. Write it in English.
        frame_range: [start], [start, end] or [start, end, step]. Omit to export
            only the current frame.
        color: "auto" (default), "raw" (no color conversion at all) or "converted"
            (always the ROP's OCIO conversion). auto rules: typeInfo Color is
            converted. RGB/RGBA with typeInfo Raw (procedural colors such as
            constant/ramp are usually Raw) is converted only when writing
            png/jpg/tga/bmp, and written raw to EXR etc. with a `color_warning`.
            Mono/UV/ID and data such as normals, positions and SDF are raw. When
            writing an RGB data map to PNG, pass color="raw" explicitly.
        resolution: [width, height] positive integers (max 16384). If given, the
            export uses this size instead of the network default.
    """
    node = _cop_node(cop_path)
    if not outputs:
        raise ValueError(
            'outputs is empty. Check output names first with node_type_info(category="Cop", type_name=...) '
            "or cop_layer_info(path)."
        )
    resolved = _resolve_outputs(node, outputs)

    _check_resolution(resolution)

    start: float | None
    end: float | None
    if frame_range:
        start = float(frame_range[0])
        end = float(frame_range[1]) if len(frame_range) > 1 else start
        step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
    else:
        start = end = None
        step = 1.0

    multi_frame = start is not None and end is not None and end > start
    per_output = "{output}" in file_pattern
    if not per_output and len(resolved) > 1:
        raise ValueError(
            f'There are {len(resolved)} outputs but file_pattern has no "{{output}}" placeholder. '
            f'Use one so each output gets its own file, e.g. "$HIP/tex/{{output}}.$F4.exr"'
        )
    if multi_frame and not has_frame_token(file_pattern):
        raise ValueError(
            f"frame_range covers several frames ({start:g}-{end:g}) but file_pattern has no frame token. "
            f'Add one such as "$F4"; otherwise the last frame overwrites the earlier ones.'
        )

    node_name = sanitize_name(node.name())
    data_types = list(node.outputDataTypes())
    results: list[dict[str, Any]] = []
    for index, label in resolved:
        out_name = sanitize_name(label)
        rop = ensure_rop("/out", "image", f"export_{node_name}_{out_name}", comment)
        rop.parm("coppath").set(node.path())
        rop.parm("outputaovs").set(1)
        rop.parm("useport1").set(1)
        rop.parm("port1").set(index)
        rop.parm("aov1").set(out_name)

        # Aim at only "{output}" for replacement - str.format also reacts to other braces
        # inside file_pattern (e.g. "${F4}") and raises an obscure KeyError.
        target = file_pattern.replace("{output}", out_name) if per_output else file_pattern
        type_info = _type_info(node, index)
        data_type = data_types[index] if index < len(data_types) else "?"
        raw, reason, color_warning = _raw_flag(
            color, type_info, data_type, Path(target).suffix.lower()
        )
        rop.parm("raw1").set(1 if raw else 0)
        # Set explicitly every time the ROP is reused - a value turned on in a previous call
        # must not remain in this call (e.g. with resolution omitted) (audit finding).
        rop.parm("colorconversion").set("raw" if raw else "ocio")
        rop.parm("setres").set(1 if resolution else 0)
        if resolution:
            rop.parm("res1").set(int(resolution[0]))
            rop.parm("res2").set(int(resolution[1]))

        rop.parm("copoutput").set(_to_parm(target))
        rop.parm("mkpath").set(1)

        window = set_range(rop, start, end, step)

        try:
            rop.render(verbose=False)
        except hou.OperationFailed as exc:
            raise ValueError(f"{rop.path()} export failed: {exc}") from exc

        w_start = window.get("start", window.get("frame"))
        w_end = window.get("end", window.get("frame"))
        w_step = window.get("step", 1.0)
        frame_count = int((w_end - w_start) / w_step + 1e-6) + 1 if w_end > w_start else 1
        frames = frame_list(w_start, w_end, w_step, MAX_VERIFY_FRAMES)
        files = [_verify_file(rop, frame) for frame in frames]

        results.append({
            "output": label,
            "index": index,
            "rop": rop.path(),
            "type_info": type_info,
            "raw": raw,
            "data_type": data_type,
            "color_reason": reason,
            "color_warning": color_warning,
            "file_pattern": rop.parm("copoutput").unexpandedString(),
            "frame_count": frame_count,
            "files_verified": len(files),
            "files_truncated": frame_count > len(files),
            "files": files,
        })

    return {
        "cop": node.path(),
        "comment": comment,
        "frames": (
            {"mode": "current_frame", "frame": hou.frame()}
            if start is None
            else {"mode": "range", "start": start, "end": end, "step": step}
        ),
        "outputs": results,
    }
