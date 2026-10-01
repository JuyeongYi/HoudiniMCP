"""Read volume fields at chosen positions, and relate one field to another.

통계(`volume_info`, `field_stats`)는 "값이 어떤 범위인가" 까지만 알려 준다. "이 위치에서
값이 얼마인가", "온도가 높은 곳에 밀도가 얼마나 있나" 는 위치로 읽어야 답이 나온다.

볼륨은 컨텍스트를 가리지 않는다. SOP 의 Volume/VDB, DOP 에서 꺼낸 필드, 그리고
Copernicus 레이어(2D 볼륨)를 같은 툴로 읽는다. 그래서 base 에 둔다.

**읽는 방식이 여럿이고 값이 달라진다(실측).** 그래서 `sampling` 으로 받는다.

    index    그 위치가 속한 복셀의 값 그대로. 섞지 않는다        VEX volumeindex
    linear   둘레 복셀 8개를 삼선형 보간                        VEX volumesample
    smooth   삼중 2차(triquadratic) 보간 - 더 매끄럽다           VEX volumesmoothsample
    cubic    삼중 3차 보간 - 값이 원래 범위를 넘을 수 있다        VEX volumecubicsample

    같은 fog 볼륨, 같은 위치: index 0.5714 / linear 0.6327 / smooth 0.6174 / cubic 0.6439

계산은 VEX 가 한다. Attribute VOP 의 verb(`hou.SopVerb`)에 스니펫을 넣어 돌리므로 씬에
노드를 남기지 않고, 파이썬은 위치를 넣고 결과를 꺼내기만 한다. HOM 에는 `sample`(삼선형)과
`voxel`(인덱스)뿐이라 smooth·cubic 은 VEX 로만 된다.

Copernicus 레이어는 HOM 에 `bufferIndex`(픽셀 값 그대로)만 있다. OpenCL 의
`bufferSample`(쌍선형)에 해당하는 것은 둘레 네 픽셀로 여기서 계산한다. smooth·cubic 은
레이어에 없다. 좌표계는 OpenCL 바인딩과 같은 이름을 쓴다: world / image / texture / pixel /
index(버퍼 인덱스).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/Volume.html
VEX: https://www.sidefx.com/docs/houdini/vex/functions/volumesample.html
"""

from __future__ import annotations

import math
from typing import Any, Literal

import hou
import numpy

from houdini_mcp import tool

from ._common import require, resolve_geometry

MAX_POSITIONS = 500
"""sample_volume 이 한 번에 읽을 위치 수."""

MAX_VOXELS = 200000
"""compare_volumes 가 읽을 복셀 수. 넘으면 간격을 띄워 고르게 뽑는다."""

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
# 필드 찾기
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
    """필드 하나를 읽는 VEX 식. by_index 면 position 이 이미 복셀 인덱스다."""
    vector = _is_vector(prim)
    if sampling == "index":
        index = position if by_index else f"volumepostoindex(1, {number}, {position})"
        return f"{'volumeindexv' if vector else 'volumeindex'}(1, {number}, {index})"
    world = f"volumeindextopos(1, {number}, {position})" if by_index else position
    return f"{(_VECTOR_FN if vector else _SCALAR_FN)[sampling]}(1, {number}, {world})"


def _run_vex(points: hou.Geometry, volumes: hou.Geometry, snippet: str) -> hou.Geometry:
    """점마다 스니펫을 돌린다. 입력 1 이 볼륨이다. 노드를 만들지 않는다(verb)."""
    verb = hou.sopNodeTypeCategory().nodeVerbs()["attribvop"]
    verb.setParms({"vexsrc": 3, "bindclass": 2, "vexsnippet": snippet})
    out = hou.Geometry()
    try:
        verb.execute(out, [points, volumes])
    except hou.Error as exc:
        raise ValueError(f"Sampling the volume failed in VEX: {str(exc).strip()[:400]}") from exc
    return out


def _column(geo: hou.Geometry, name: str, size: int) -> numpy.ndarray:
    raw = geo.pointFloatAttribValuesAsString(name, hou.numericData.Float64)
    return numpy.frombuffer(raw, dtype=numpy.float64).reshape(-1, size)


# --------------------------------------------------------------------------
# Copernicus 레이어
# --------------------------------------------------------------------------


def _cop_layers(node: hou.Node, wanted: list[str] | None, frame: float | None) -> dict[str, Any]:
    """Copernicus 노드의 출력 레이어들. 이름은 출력 포트 이름이다."""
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
            continue  # 지오메트리·VDB 출력은 레이어가 아니다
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
    """레이어 한 점. (값, 버퍼 좌표). 버퍼 좌표의 정수가 픽셀 중심이다."""
    if space == "index":
        bx, by = float(position[0]), float(position[1])
    else:
        method, width = _COP_TO_BUFFER[space]
        vector = hou.Vector3(position) if width == 3 else hou.Vector2(position)
        bx, by = getattr(layer, method)(vector)
    if sampling == "index":
        value = _texel(layer, int(round(bx)), int(round(by)))
    else:
        # OpenCL 의 bufferSample 과 같은 쌍선형 보간. 테두리는 bufferIndex 가 처리한다.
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
# 툴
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
    """필드의 복셀 인덱스를 상한 안에서 고르게 뽑는다. ((N, 3) 인덱스, 간격)."""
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
        # 두 지오메트리를 한 입력으로 합친다. 뒤에 붙는 쪽은 프림 번호가 밀린다.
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
