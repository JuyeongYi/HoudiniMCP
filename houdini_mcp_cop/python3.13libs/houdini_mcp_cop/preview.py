"""View COP node results as images (cop_preview) and read layer statistics (cop_layer_info).

    cop_preview     노드 출력 여러 개를 한 장의 그림으로 (composite view 대신)
    cop_layer_info  출력마다 해상도, 채널, 저장형, 데이터 성격, 채널별 값 범위

파일로 내보내지 않고 쿡된 레이어를 메모리에서 읽는다. 내보내기 설정(색 변환,
해상도 덮어쓰기)에 영향받지 않고 노드가 실제로 낸 값을 본다.

실측 메모 (Houdini 22.0.368)
- CopNode.layer(출력) 이 hou.ImageLayer 를 준다. allBufferElements() 는 bytes 이고
  1024² Float32 한 장을 읽는 데 0.01초 안팎이다.
- 출력마다 채널 수와 데이터 성격이 다르다. worleynoise 하나가 Mono(dist1),
  UV 2채널(center, typeInfo Position, 값 -1..1), ID(Int32, 해시 값)를 함께 낸다.
  그대로 0..1 로 자르면 UV 는 반이 검고 ID 는 전부 흰색이라 성격별로 표시한다.
- heighttonormal 의 offset 노멀은 typeInfo OffsetNormal, 값 0..1 이다.
- 버퍼는 (y, x) 순서로 쌓이고(bufferIndex(x, y) 와 일치), 버퍼 y=0 이 이미지
  아래쪽이다(bufferToImage(0,0) 의 y 가 -1). 그림으로 만들 때 행을 뒤집는다.
- file COP 은 filename 을 걸고 쿡해도 outputLabels() 가 비어 있다. 출력은 `aovs`
  멀티파라미터(aov#/type#/...)로 정해지고, `addaovs` 버튼을 누르면 파일의 레이어
  (PNG 면 C, RGB)로 채워진다. 출력이 없으면 이 절차를 알린다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/ImageLayer.html
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Literal

import hou
import numpy

from houdini_mcp import image_result, tool

MAX_TILES = 16
MAX_SIDE = 4096

_DTYPES = {
    "Float32": numpy.float32,
    "Float16": numpy.float16,
    "Int32": numpy.int32,
    "Int16": numpy.int16,
    "Int8": numpy.int8,
    "Fixed16": numpy.uint16,
    "Fixed8": numpy.uint8,
}
_FIXED_SCALE = {"Fixed16": 65535.0, "Fixed8": 255.0}

_DATA_KINDS = {"Position", "Vector", "Normal", "TextureCoord", "SDF"}
"""값이 0..1 밖에 흩어지는 데이터. 그림으로 볼 때 채널별 범위로 늘린다."""


# --------------------------------------------------------------------------
# 읽기
# --------------------------------------------------------------------------


def _resolve(spec: str) -> tuple[hou.CopNode, int]:
    """"/img/net/node" 또는 "/img/net/node:출력이름|번호" 를 노드와 출력 번호로."""
    path, _, output = spec.partition(":")
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    if not isinstance(node, hou.CopNode):
        category = node.type().category().name()
        hint = ""
        if category == "CopNet" or node.type().name() == "copnet":
            hint = " Pass a node inside the copnet, not the copnet itself."
        elif category == "Cop2":
            hint = " Legacy COP2 (cop2net) is not supported. Pass a Copernicus (copnet) node."
        raise ValueError(f"{path} is not a Copernicus COP node ({category}).{hint}")
    # file COP 처럼 읽은 파일의 레이어로 출력이 정해지는 노드는 쿡 전에는 출력이
    # 비어 있다(실측). 출력 목록을 보기 전에 쿡한다.
    try:
        node.cook()
    except hou.OperationFailed:
        pass
    labels = list(node.outputLabels())
    if not labels:
        hint = (
            " A file COP needs filename set and the `addaovs` button pressed before the file's layers become outputs."
            if node.type().name() == "file"
            else " Pass a node that produces an image (e.g. the node before it), not an end node such as Cop/output."
        )
        raise ValueError(f"{path} has no outputs.{hint}")
    if not output:
        index = 0
    elif output.isdigit():
        index = int(output)
    elif output in labels:
        index = labels.index(output)
    else:
        index = -1
    if not 0 <= index < len(labels):
        listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
        raise ValueError(f"{path} has no output '{output}'. Outputs: {listed}")
    return node, index


def _layer(node: hou.CopNode, index: int, frame: float | None) -> hou.ImageLayer:
    data_type = list(node.outputDataTypes())[index]
    try:
        layer = node.layer(index) if frame is None else node.layerAtFrame(float(frame), index)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not read output {index} ({data_type}) of {node.path()} as an image layer: {exc}. "
            f"Geometry and VDB outputs are not images."
        ) from exc
    if layer is None:
        errors = "; ".join(node.errors()) or "no cook errors"
        raise ValueError(f"Output {index} of {node.path()} is empty ({errors}).")
    return layer


def _enum_name(value: Any) -> str:
    return str(value).rsplit(".", 1)[-1]


def _rect(rect: hou.BoundingRect) -> list[float]:
    """[xmin, ymin, xmax, ymax]. dataWindow 은 리스트가 아니라 BoundingRect 다(실측)."""
    low, high = rect.min(), rect.max()
    return [low[0], low[1], high[0], high[1]]


def _pixels(layer: hou.ImageLayer) -> numpy.ndarray:
    """(높이, 너비, 채널) 배열. 첫 행이 이미지 위쪽이 되게 뒤집는다."""
    width, height = layer.bufferResolution()
    channels = layer.channelCount()
    storage = _enum_name(layer.storageType())
    dtype = _DTYPES.get(storage)
    if dtype is None:
        raise ValueError(f"Unsupported storage type: {storage}")
    data = numpy.frombuffer(layer.allBufferElements(), dtype=dtype)
    pixels = data.reshape(height, width, channels).astype(numpy.float64)
    if storage in _FIXED_SCALE:
        pixels /= _FIXED_SCALE[storage]
    return pixels[::-1]


def _channel_stats(pixels: numpy.ndarray) -> list[dict[str, float]]:
    return [
        {
            "min": round(float(pixels[..., c].min()), 4),
            "max": round(float(pixels[..., c].max()), 4),
            "mean": round(float(pixels[..., c].mean()), 4),
        }
        for c in range(pixels.shape[2])
    ]


# --------------------------------------------------------------------------
# 표시
# --------------------------------------------------------------------------


def _display(pixels: numpy.ndarray, kind: str, normalize: str) -> tuple[numpy.ndarray, str]:
    """그림으로 볼 0..1 RGB 와, 어떻게 바꿨는지 한 줄 설명."""
    channels = pixels.shape[2]
    if kind == "ID":
        ids = pixels[..., 0].astype(numpy.int64) & 0xFFFFFFFF
        hashed = (ids * 2654435761) & 0xFFFFFFFF
        rgb = numpy.stack([(hashed >> s) & 255 for s in (0, 8, 16)], axis=-1) / 255.0
        return rgb, "id hash colors"

    data = pixels[..., : min(channels, 3)]
    low, high = data.min(), data.max()
    stretch = normalize == "on" or (
        normalize == "auto" and (kind in _DATA_KINDS or low < -1e-3 or high > 1.0 + 1e-3)
    )
    if stretch:
        mins = data.reshape(-1, data.shape[2]).min(axis=0)
        spans = numpy.maximum(data.reshape(-1, data.shape[2]).max(axis=0) - mins, 1e-9)
        data = (data - mins) / spans
        # 그림 안에 적는 글이라 ASCII 로 쓴다. OIIO 기본 글꼴에 한글이 없어 네모로 깨졌다.
        note = "stretched per channel"
    else:
        data = numpy.clip(data, 0.0, 1.0)
        note = "clamped 0..1"
    if channels >= 3 and kind in ("Color", "Raw") and not stretch:
        data = numpy.where(data <= 0.0031308, data * 12.92, 1.055 * numpy.power(data, 1 / 2.4) - 0.055)
        note += ", sRGB"
    if data.shape[2] == 1:
        data = numpy.repeat(data, 3, axis=2)
    elif data.shape[2] == 2:
        data = numpy.concatenate([data, numpy.zeros(data.shape[:2] + (1,))], axis=2)
    return data, note


@tool()
def cop_preview(
    nodes: list[str],
    frame: float | None = None,
    tile_size: int = 384,
    columns: int = 4,
    normalize: Literal["auto", "on", "off"] = "auto",
) -> Any:
    """View the images COP nodes produce, as one contact sheet (a replacement for the composite view).

    Always look at textures and masks with this tool before assigning them to a
    material; size, contrast, tiling and normal direction cannot be judged from
    numbers alone. Several nodes are placed side by side so you can compare
    stages. Each tile is captioned with name, resolution, channels, value range
    and display mode.

    Display (normalize="auto"):
    - Mono/RGB color data is clamped to 0..1 and RGB is shown as sRGB.
    - Values that spread outside 0..1 (position, UV, vectors) are stretched per channel.
    - ID is painted with a different color per value.
    - 2-channel data is shown as R, G; 4-channel data drops alpha.

    Args:
        nodes: COP node paths. Append ":" plus an output name or number to pick an
            output. Max 16, e.g. ["/img/tex/noise1", "/img/tex/worley1:dist2"].
        frame: Frame to view. Defaults to the current frame.
        tile_size: Side length of one tile in pixels; image aspect is kept.
        columns: Tiles per row.
        normalize: "auto", "on" (always stretch to range) or "off" (always clamp to 0..1).
    """
    if not nodes:
        raise ValueError('nodes is empty. Example: ["/img/tex/noise1"]')
    if len(nodes) > MAX_TILES:
        raise ValueError(f"{len(nodes)} nodes given. One sheet shows at most {MAX_TILES}; split the list.")
    columns = max(1, min(int(columns), len(nodes)))
    rows = -(-len(nodes) // columns)
    if tile_size < 64 or max(tile_size * columns, tile_size * rows) > MAX_SIDE:
        raise ValueError(f"tile_size {tile_size} must be at least 64 and the whole sheet at most {MAX_SIDE} px per side; lower tile_size or columns.")

    import OpenImageIO as oiio

    label_height = 62
    cell_h = tile_size + label_height
    sheet = oiio.ImageBuf(oiio.ImageSpec(tile_size * columns, cell_h * rows, 3, "float"))
    oiio.ImageBufAlgo.fill(sheet, (0.12, 0.12, 0.12))
    for position, spec in enumerate(nodes):
        node, index = _resolve(spec)
        layer = _layer(node, index, frame)
        kind = _enum_name(layer.typeInfo())
        pixels = _pixels(layer)
        rgb, note = _display(pixels, kind, normalize)
        source = oiio.ImageBuf(numpy.ascontiguousarray(rgb, dtype=numpy.float32))
        height, width = rgb.shape[:2]
        scale = tile_size / max(width, height)
        fit_w, fit_h = max(1, round(width * scale)), max(1, round(height * scale))
        tile = oiio.ImageBufAlgo.resize(source, roi=oiio.ROI(0, fit_w, 0, fit_h, 0, 1, 0, 3))
        col, row = position % columns, position // columns
        x0 = col * tile_size + (tile_size - fit_w) // 2
        y0 = row * cell_h + (tile_size - fit_h) // 2
        oiio.ImageBufAlgo.paste(sheet, x0, y0, 0, 0, tile)

        stats = _channel_stats(pixels)
        low = min(s["min"] for s in stats)
        high = max(s["max"] for s in stats)
        label_output = list(node.outputLabels())[index]
        lines = (
            (f"{node.name()}:{label_output}", 15, (1.0, 1.0, 1.0)),
            (f"{width}x{height} {pixels.shape[2]}ch {kind}", 13, (0.8, 0.8, 0.8)),
            (f"[{low:.4g} .. {high:.4g}] {note}", 13, (0.8, 0.8, 0.8)),
        )
        base_y = row * cell_h + tile_size
        for number, (text, size, color) in enumerate(lines):
            limit = max(8, int(tile_size / (size * 0.62)))
            if len(text) > limit:
                text = text[: limit - 2] + ".."
            oiio.ImageBufAlgo.render_text(sheet, col * tile_size + 6, base_y + 17 + number * 18, text, size, "", color)

    with tempfile.TemporaryDirectory(prefix="hmcp_cop_") as tmp:
        output = Path(tmp) / "cop_preview.png"
        if not sheet.write(str(output), "uint8"):
            raise RuntimeError(f"Could not write the preview image: {sheet.geterror()}")
        return image_result(output.read_bytes(), "png")


@tool()
def cop_layer_info(path: str, frame: float | None = None) -> dict[str, Any]:
    """Return numeric layer info for every output of a COP node.

    Gives resolution, channel count, storage type (Float32 etc.), data kind
    (typeInfo: Raw, Color, OffsetNormal, Position, ID ...), data/display windows
    and per-channel min/max/mean. Use it to check that texture values fall in the
    intended range (e.g. albedo 0..1, roughness 0.3..0.9) or to find which
    outputs are images. For pictures use cop_preview.

    Args:
        path: COP node path, e.g. "/img/tex/worley1".
        frame: Frame to read. Defaults to the current frame.
    """
    node, _ = _resolve(path)
    outputs = []
    for index, (label, data_type) in enumerate(zip(node.outputLabels(), node.outputDataTypes())):
        entry: dict[str, Any] = {"index": index, "name": label, "data_type": data_type}
        try:
            layer = _layer(node, index, frame)
        except ValueError as exc:
            entry["image"] = False
            entry["note"] = str(exc)
            outputs.append(entry)
            continue
        pixels = _pixels(layer)
        entry.update({
            "image": True,
            "resolution": list(layer.bufferResolution()),
            "channels": layer.channelCount(),
            "storage": _enum_name(layer.storageType()),
            "type_info": _enum_name(layer.typeInfo()),
            "data_window": _rect(layer.dataWindow()),
            "display_window": _rect(layer.displayWindow()),
            "border": _enum_name(layer.border()),
            "constant": layer.isConstant(),
            "channel_stats": _channel_stats(pixels),
        })
        outputs.append(entry)
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "errors": list(node.errors()),
        "warnings": list(node.warnings()),
        "outputs": outputs,
    }
