"""Read volume fields at chosen positions, and relate one field to another.

Stats (`volume_info`, `field_stats`) only tell you "what range the values are in". "What is the value
at this position" and "how much density is there where temperature is high" can be answered only by reading by position.

Volumes are context-independent. SOP Volume/VDB, fields pulled out of DOP, and
Copernicus layers (2D volumes) are all read with the same tools. That is why it lives in base.

**There are several ways to read, and the values differ (measured).** So it is taken as `sampling`.

    index    The value of the voxel the position falls in, as is. No blending      VEX volumeindex
    linear   Trilinear interpolation of the 8 surrounding voxels                    VEX volumesample
    smooth   Triquadratic interpolation - smoother                                  VEX volumesmoothsample
    cubic    Tricubic interpolation - values can exceed the original range          VEX volumecubicsample

    Same fog volume, same position: index 0.5714 / linear 0.6327 / smooth 0.6174 / cubic 0.6439

The computation is done by VEX. The snippet is run in the verb of an Attribute VOP (`hou.SopVerb`), so no
node is left in the scene, and Python only feeds in positions and takes out results. HOM has only
`sample` (trilinear) and `voxel` (index), so smooth and cubic are possible only with VEX.

For Copernicus layers HOM has only `bufferIndex` (pixel value as is). What corresponds to OpenCL
`bufferSample` (bilinear) is computed here from the four surrounding pixels. smooth and cubic do not
exist for layers. The coordinate systems use the same names as the OpenCL binding: world / image / texture / pixel /
index (buffer index).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/Volume.html
VEX: https://www.sidefx.com/docs/houdini/vex/functions/volumesample.html
"""

from __future__ import annotations

import math
from typing import Any, Literal

import hou
import numpy

from houdini_mcp import tool

from ._common import require, resolve_geometry
from ._vexrun import VexRunError, run_snippet

MAX_POSITIONS = 500
"""Number of positions sample_volume reads at once."""

MAX_VOXELS = 200000
"""Number of voxels compare_volumes reads. If exceeded, they are picked evenly with a stride."""

MAX_BANDS = 32

Sampling = Literal["index", "linear", "smooth", "cubic"]
Space = Literal["world", "index", "pixel", "image", "texture"]

_SCALAR_FN = {
    "linear": "volumesample",
    "smooth": "volumesmoothsample",
    "cubic": "volumecubicsample",
}
_VECTOR_FN = {
    "linear": "volumesamplev",
    "smooth": "volumesmoothsamplev",
    "cubic": "volumecubicsamplev",
}

_COP_TO_BUFFER = {
    "world": ("worldToBuffer", 3),
    "image": ("imageToBuffer", 2),
    "texture": ("textureToBuffer", 2),
    "pixel": ("pixelToBuffer", 2),
}


# --------------------------------------------------------------------------
# Finding fields
# --------------------------------------------------------------------------


def _field_name(prim: hou.Prim) -> str:
    try:
        name = prim.attribValue("name")
    except hou.OperationFailed:
        name = ""
    return name or f"prim{prim.number()}"


def _volume_prims(geo: hou.Geometry) -> dict[str, hou.Prim]:
    fields: dict[str, hou.Prim] = {}
    for prim in geo.prims():
        if isinstance(prim, (hou.Volume, hou.VDB)):
            fields.setdefault(_field_name(prim), prim)
    return fields


def _pick(fields: dict[str, Any], wanted: list[str] | None, where: str) -> dict[str, Any]:
    if not fields:
        raise ValueError(
            f"{where} has no volume or VDB primitives. Pass a node that outputs volumes "
            f"(a DOP field must be brought to SOPs with a DOP Import Field first)."
        )
    if not wanted:
        return fields
    missing = [name for name in wanted if name not in fields]
    if missing:
        raise ValueError(
            f"No field named {', '.join(missing)} on {where}. Fields here: {', '.join(fields)}."
        )
    return {name: fields[name] for name in wanted}


def _is_vector(prim: hou.Prim) -> bool:
    return isinstance(prim, hou.VDB) and prim.dataType() == hou.vdbData.Vector3


def _read_expr(prim: hou.Prim, number: int, sampling: str, position: str, by_index: bool) -> str:
    """VEX expression that reads one field. If by_index, position is already a voxel index."""
    vector = _is_vector(prim)
    if sampling == "index":
        index = position if by_index else f"volumepostoindex(1, {number}, {position})"
        return f"{'volumeindexv' if vector else 'volumeindex'}(1, {number}, {index})"
    world = f"volumeindextopos(1, {number}, {position})" if by_index else position
    return f"{(_VECTOR_FN if vector else _SCALAR_FN)[sampling]}(1, {number}, {world})"


def _run_vex(points: hou.Geometry, volumes: hou.Geometry, snippet: str) -> hou.Geometry:
    """Run a snippet per point. Input 1 is the volume. Creates no node (_vexrun)."""
    try:
        return run_snippet([points, volumes], snippet, "point")
    except VexRunError as exc:
        raise ValueError(f"Sampling the volume failed in VEX: {exc}") from exc


def _column(geo: hou.Geometry, name: str, size: int) -> numpy.ndarray:
    raw = geo.pointFloatAttribValuesAsString(name, hou.numericData.Float64)
    return numpy.frombuffer(raw, dtype=numpy.float64).reshape(-1, size)


# --------------------------------------------------------------------------
# Copernicus layers
# --------------------------------------------------------------------------


def _cop_layers(node: hou.Node, wanted: list[str] | None, frame: float | None) -> dict[str, Any]:
    """Output layers of a Copernicus node. The name is the output port name."""
    try:
        node.cook(frame_range=(frame, frame)) if frame is not None else node.cook()
    except hou.OperationFailed as exc:
        raise ValueError(f"{node.path()} failed to cook ({exc}). Check node_errors.") from exc
    names = list(node.outputNames())
    layers: dict[str, Any] = {}
    for index, name in enumerate(names):
        if wanted and name not in wanted:
            continue
        try:
            layer = node.layer(index)
        except (hou.OperationFailed, TypeError):
            continue  # geometry/VDB outputs are not layers
        if layer is not None:
            layers[name] = layer
    if wanted:
        missing = [name for name in wanted if name not in layers]
        if missing:
            raise ValueError(
                f"{node.path()} has no layer output named {', '.join(missing)}. "
                f"Outputs: {', '.join(names) or '(none)'}."
            )
    if not layers:
        raise ValueError(f"{node.path()} has no image layer output. Outputs: {', '.join(names) or '(none)'}.")
    return layers


def _texel(layer: Any, x: int, y: int) -> numpy.ndarray:
    value = layer.bufferIndex(x, y)
    return numpy.asarray(value if isinstance(value, tuple) else (value,), dtype=numpy.float64)


def _cop_read(layer: Any, position: list[float], space: str, sampling: str) -> tuple[Any, list[float]]:
    """One point of a layer. (value, buffer coordinates). Integers of the buffer coordinates are pixel centers."""
    if space == "index":
        bx, by = float(position[0]), float(position[1])
    else:
        method, width = _COP_TO_BUFFER[space]
        vector = hou.Vector3(position) if width == 3 else hou.Vector2(position)
        bx, by = getattr(layer, method)(vector)
    if sampling == "index":
        value = _texel(layer, int(round(bx)), int(round(by)))
    else:
        # Bilinear interpolation, same as OpenCL bufferSample. The border is handled by bufferIndex.
        x0, y0 = math.floor(bx), math.floor(by)
        fx, fy = bx - x0, by - y0
        value = (
            _texel(layer, x0, y0) * (1 - fx) * (1 - fy)
            + _texel(layer, x0 + 1, y0) * fx * (1 - fy)
            + _texel(layer, x0, y0 + 1) * (1 - fx) * fy
            + _texel(layer, x0 + 1, y0 + 1) * fx * fy
        )
    out = [float(v) for v in value]
    return (out[0] if len(out) == 1 else out), [float(bx), float(by)]


def _sample_cop(
    node: hou.Node, where: list[list[float]], fields: list[str] | None, space: str, sampling: str, frame: float | None
) -> dict[str, Any]:
    if sampling not in ("index", "linear"):
        raise ValueError(
            f"A COP layer can be read with sampling='index' (the pixel value as is) or 'linear' "
            f"(bilinear). {sampling!r} exists only for SOP volumes."
        )
    width = 2 if space == "index" else _COP_TO_BUFFER[space][1]
    for index, position in enumerate(where):
        if len(position) != width:
            raise ValueError(f"positions[{index}] must have {width} numbers for space={space!r}: {position}")
    layers = _cop_layers(node, fields, frame)
    rows = []
    for position in where:
        row: dict[str, Any] = {"position": [float(c) for c in position]}
        for name, layer in layers.items():
            row[name], row["buffer"] = _cop_read(layer, position, space, sampling)
        rows.append(row)
    return {
        "read_from": node.path(),
        "fields": {
            name: {"kind": "layer", "resolution": list(layer.bufferResolution()), "channels": layer.channelCount()}
            for name, layer in layers.items()
        },
        "samples": rows,
        "note": (
            "`buffer` is the position in buffer pixels (integers are pixel centres). "
            "Positions outside the image return the layer's border value."
        ),
    }


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


def _positions(positions: list[list[float]] | None, from_points: str | None, frame: float | None) -> list[list[float]]:
    if positions and from_points:
        raise ValueError("Pass either positions or from_points, not both.")
    if from_points:
        _, geo = resolve_geometry(from_points, 0, frame)
        raw = numpy.frombuffer(
            geo.pointFloatAttribValuesAsString("P", hou.numericData.Float64), dtype=numpy.float64
        ).reshape(-1, 3)
        if not len(raw):
            raise ValueError(f"{from_points} has no points to sample at.")
        positions = raw.tolist()
    if not positions:
        raise ValueError("Give positions ([[x, y, z], ...]) or from_points (a SOP whose points are the positions).")
    if len(positions) > MAX_POSITIONS:
        raise ValueError(
            f"{len(positions)} positions given. Max is {MAX_POSITIONS}; for a whole-field view use "
            f"volume_info (sop package) or compare_volumes."
        )
    return positions


@tool()
def sample_volume(
    path: str,
    positions: list[list[float]] | None = None,
    from_points: str | None = None,
    fields: list[str] | None = None,
    sampling: Sampling = "linear",
    space: Space = "world",
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """Read volume fields at given positions, with a chosen sampling method.

    Answers "what is the density right here", "is this point inside the SDF (negative)",
    "what velocity does the smoke have at the emitter". For whole-field ranges use
    volume_info (sop package) or field_stats (dop package); to relate two fields use
    compare_volumes.

    **The sampling method changes the number**, so choose it deliberately:

    - `index`: the value stored in the voxel that contains the position. Nothing is
      blended. Use it to inspect what is actually stored, for masks and integer-like data.
    - `linear` (default): trilinear blend of the 8 surrounding voxels. What most nodes do.
    - `smooth`: triquadratic blend; smoother, slightly blurs.
    - `cubic`: tricubic blend; sharpest, can overshoot the stored value range.

    Works on SOP volumes and VDBs (fields are picked by their `name` attribute; unnamed
    ones are `prim<number>`) and on Copernicus COP nodes, whose layers are 2D volumes
    (fields are the node's output names; one number per channel; `index` or `linear`
    only). A DOP field must first be brought to SOPs.

    Args:
        path: SOP node, OBJ node (its display SOP is read), or Copernicus COP node.
        positions: Where to read, in `space`. Max 500.
        from_points: Instead of positions, a SOP whose point positions are used (world).
        fields: Field names to read. Default: all. E.g. ["density", "temperature"].
        sampling: index / linear / smooth / cubic, as described above.
        space: What the positions mean. world [x, y, z] (default). index = voxel index
            [i, j, k] for a SOP volume, buffer pixel index [x, y] for a COP. COP only:
            pixel [x, y] from the bottom-left, image [x, y] (-1..1 across the width),
            texture [u, v] (0..1).
        output: Output port of a SOP to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    node = require(path)
    is_cop = isinstance(node, hou.CopNode)
    if not is_cop and space not in ("world", "index"):
        raise ValueError(f"space={space!r} only applies to a Copernicus COP node. Use world or index for SOP volumes.")
    if from_points and space != "world":
        raise ValueError('from_points gives world positions. Use space="world" with it.')
    where = _positions(positions, from_points, frame)

    if is_cop:
        body = _sample_cop(node, where, fields, space, sampling, frame)
    else:
        for index, position in enumerate(where):
            if len(position) != 3:
                raise ValueError(f"positions[{index}] must have 3 numbers for space={space!r}: {position}")
        source, geo = resolve_geometry(path, output, frame)
        prims = _pick(_volume_prims(geo), fields, source.path())
        by_index = space == "index"
        points = hou.Geometry()
        points.createPoints([hou.Vector3(position) for position in where])
        lines = []
        for slot, prim in enumerate(prims.values()):
            kind = "v" if _is_vector(prim) else "f"
            lines.append(f"{kind}@s{slot} = {_read_expr(prim, prim.number(), sampling, '@P', by_index)};")
            if not by_index:
                lines.append(f"v@i{slot} = volumepostoindex(1, {prim.number()}, @P);")
        result_geo = _run_vex(points, geo.freeze(), "\n".join(lines))
        columns = {}
        voxels = {}
        for slot, (name, prim) in enumerate(prims.items()):
            size = 3 if _is_vector(prim) else 1
            data = _column(result_geo, f"s{slot}", size)
            columns[name] = data.tolist() if size == 3 else data[:, 0].tolist()
            if not by_index:
                voxels[name] = numpy.rint(_column(result_geo, f"i{slot}", 3)).astype(int).tolist()
        rows = []
        for index, position in enumerate(where):
            row: dict[str, Any] = {"position": [float(c) for c in position]}
            for name in columns:
                row[name] = columns[name][index]
            if voxels:
                row["voxel"] = {name: voxels[name][index] for name in voxels}
            rows.append(row)
        body = {
            "read_from": source.path(),
            "fields": {
                name: {
                    "kind": "vdb" if isinstance(prim, hou.VDB) else "volume",
                    "resolution": list(prim.resolution()),
                    **({"sdf": True} if prim.isSDF() else {}),
                }
                for name, prim in prims.items()
            },
            "samples": rows,
            "note": (
                "`voxel` is the index of the voxel containing the position, per field. "
                "Positions outside a field return its background/border value, not an error."
            ),
        }

    result: dict[str, Any] = {"path": path, "sampling": sampling, "space": space, **body}
    if frame is not None:
        result["frame"] = frame
    return result


def _voxel_grid(prim: hou.Prim) -> tuple[numpy.ndarray, int]:
    """Pick the field's voxel indices evenly within the limit. ((N, 3) indices, stride)."""
    if isinstance(prim, hou.VDB):
        box = prim.activeVoxelBoundingBox()
        low = [int(v) for v in box.minvec()]
        high = [int(v) + 1 for v in box.maxvec()]
    else:
        low = [0, 0, 0]
        high = [int(v) for v in prim.resolution()]
    extent = [max(h - lo, 0) for lo, h in zip(low, high)]
    total = extent[0] * extent[1] * extent[2]
    if total == 0:
        return numpy.empty((0, 3)), 1
    stride = max(1, math.ceil((total / MAX_VOXELS) ** (1.0 / 3.0)))
    axes = [numpy.arange(lo, h, stride, dtype=numpy.float64) for lo, h in zip(low, high)]
    grid = numpy.stack(numpy.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    return grid, stride


@tool()
def compare_volumes(
    path: str,
    field: str,
    against: str,
    against_path: str | None = None,
    bands: int = 8,
    sampling: Sampling = "linear",
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """Show how one volume field is distributed over the value bands of another field.

    Answers "is the density where the temperature is high", "how much fuel sits inside the
    collider SDF (negative band)", "does velocity grow with density". `against` is split
    into equal value bands; for each band you get how many voxels fall in it and the
    share, mean and max of `field` there, plus the correlation of the two fields.

    The stored voxel values of `field` are visited (evenly thinned above 200000 voxels)
    and `against` is read at the centre of each of those voxels, so the two fields may
    have different resolutions. Vector fields are reduced to their length. SOP volumes
    and VDBs only; for a COP layer use cop_layer_info (cop package).

    Args:
        path: SOP node or OBJ node holding `field`.
        field: The field being measured, e.g. density.
        against: The field whose value bands are used, e.g. temperature.
        against_path: Node holding `against` if it is on another node. Default: same node.
        bands: Number of value bands. Max 32.
        sampling: How `against` is read at each voxel centre of `field`: index (its own
            voxel value, unblended), linear (default), smooth or cubic. Only matters when
            the two grids differ; see sample_volume.
        output: Output port to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    if not 1 <= bands <= MAX_BANDS:
        raise ValueError(f"bands must be between 1 and {MAX_BANDS}: {bands}")
    source, geo = resolve_geometry(path, output, frame)
    measured = _pick(_volume_prims(geo), [field], source.path())[field]
    volumes = hou.Geometry()
    volumes.merge(geo)
    measured_number = measured.number()
    if against_path:
        other_source, other_geo = resolve_geometry(against_path, 0, frame)
        reference = _pick(_volume_prims(other_geo), [against], other_source.path())[against]
        # Merge two geometries into one input. The one appended later has its prim numbers shifted.
        reference_number = len(geo.prims()) + reference.number()
        volumes.merge(other_geo)
    else:
        other_source = source
        reference = _pick(_volume_prims(geo), [against], source.path())[against]
        reference_number = reference.number()

    grid, stride = _voxel_grid(measured)
    if not len(grid):
        raise ValueError(f"Field {field!r} on {source.path()} has no voxels (empty VDB or zero resolution).")
    points = hou.Geometry()
    points.createPoints([hou.Vector3(row) for row in grid.tolist()])
    centre = f"volumeindextopos(1, {measured_number}, @P)"
    lines = [
        f"{'v' if _is_vector(measured) else 'f'}@a = {_read_expr(measured, measured_number, 'index', '@P', True)};",
        f"{'v' if _is_vector(reference) else 'f'}@b = {_read_expr(reference, reference_number, sampling, centre, False)};",
    ]
    out = _run_vex(points, volumes, "\n".join(lines))
    values = _column(out, "a", 3 if _is_vector(measured) else 1)
    refs = _column(out, "b", 3 if _is_vector(reference) else 1)
    values = numpy.linalg.norm(values, axis=1) if values.shape[1] > 1 else values[:, 0]
    refs = numpy.linalg.norm(refs, axis=1) if refs.shape[1] > 1 else refs[:, 0]

    finite = numpy.isfinite(values) & numpy.isfinite(refs)
    values, refs = values[finite], refs[finite]
    if not values.size:
        raise ValueError("Every sampled voxel is NaN or infinite. Check the fields with volume_info (sop package).")
    low, high = float(refs.min()), float(refs.max())
    edges = numpy.linspace(low, high, bands + 1) if high > low else numpy.array([low, high])
    slots = numpy.clip(numpy.digitize(refs, edges[1:-1]), 0, len(edges) - 2)
    total = float(numpy.abs(values).sum())
    rows = []
    for band in range(len(edges) - 1):
        inside = values[slots == band]
        row: dict[str, Any] = {
            "against_range": [float(edges[band]), float(edges[band + 1])],
            "voxels": int(inside.size),
        }
        if inside.size:
            row.update({
                "share": round(float(numpy.abs(inside).sum()) / total, 4) if total else 0.0,
                "mean": float(inside.mean()),
                "max": float(inside.max()),
            })
        rows.append(row)

    result: dict[str, Any] = {
        "field": {"name": field, "read_from": source.path(), "resolution": list(measured.resolution())},
        "against": {"name": against, "read_from": other_source.path(), "range": [low, high], "sampling": sampling},
        "voxels_sampled": int(values.size),
        "stride": stride,
        "bands": rows,
        "share_meaning": f"Fraction of the summed |{field}| that sits in each band of {against}.",
    }
    if high > low and values.std() > 0 and refs.std() > 0:
        result["correlation"] = round(float(numpy.corrcoef(values, refs)[0, 1]), 4)
    if stride > 1:
        result["note"] = f"Every {stride}th voxel per axis was read (the field has more than {MAX_VOXELS} voxels)."
    if frame is not None:
        result["frame"] = frame
    return result
