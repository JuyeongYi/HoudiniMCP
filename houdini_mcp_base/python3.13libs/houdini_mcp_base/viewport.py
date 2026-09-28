"""뷰포트를 보고 다루는 툴들.

`viewport_snapshot` 이 핵심이다. 씬을 만든 뒤 결과를 눈으로 확인할 수
있어야 고칠 근거가 생긴다.

캡처는 Houdini 의 flipbook 을 단일 프레임으로 돌려서 한다. Houdini 자신이
`husd/assetutils.py: saveThumbnailFromViewer()` 에서 쓰는 방식과 같다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import math
import tempfile
from pathlib import Path
from typing import Any, Literal

import hou
import toolutils

from houdini_mcp import image_result, tool

DEFAULT_WIDTH = 960
DEFAULT_HEIGHT = 540

MAX_SIDE = 4096
"""한 변의 최대 픽셀. 너무 큰 이미지는 모델이 받기도 전에 응답을 무겁게 만든다."""


def _scene_viewer() -> hou.SceneViewer:
    """현재 씬 뷰어를 얻는다.

    must_be_current=False 로 둔다. 사용자가 다른 탭을 보고 있어도 캡처할 수
    있어야 하기 때문이다.
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "UI 가 없는 세션이라 뷰포트를 다룰 수 없습니다. "
            "Houdini 를 GUI 로 실행하세요."
        )
    viewer = toolutils.sceneViewer(must_be_current=False)
    if viewer is None:
        raise RuntimeError("씬 뷰어를 찾지 못했습니다. 씬 뷰 패널을 하나 열어 주세요.")
    return viewer


@tool()
def viewport_snapshot(
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    frame: float | None = None,
    crop_to_camera: bool = False,
) -> Any:
    """현재 뷰포트를 캡처해서 그림으로 돌려준다.

    만든 결과가 실제로 어떻게 생겼는지 확인할 때 쓴다. 노드를 만들거나 고친 뒤
    이 툴로 보고, 이상하면 다시 고치면 된다.

    Args:
        width: 가로 픽셀.
        height: 세로 픽셀.
        frame: 캡처할 프레임. 생략하면 현재 프레임.
        crop_to_camera: 카메라 마스크 바깥을 잘라낸다. 카메라를 보고 있을 때만
            의미가 있다.
    """
    if width < 1 or height < 1:
        raise ValueError(f"해상도가 잘못됐습니다: {width}x{height}")
    if width > MAX_SIDE or height > MAX_SIDE:
        raise ValueError(
            f"해상도가 너무 큽니다: {width}x{height}. 한 변을 {MAX_SIDE} 이하로 주세요."
        )

    viewer = _scene_viewer()
    at_frame = hou.frame() if frame is None else float(frame)
    with tempfile.TemporaryDirectory(prefix="hmcp_snap_") as tmp:
        written = _flipbook_frame(viewer, at_frame, width, height, Path(tmp), crop_to_camera)
        return image_result(written.read_bytes(), "png")


MAX_SEQUENCE_FRAMES = 16
"""한 장에 모을 수 있는 프레임 수. 칸이 작아지면 읽을 수 없다."""


@tool()
def viewport_sequence(
    frames: list[float],
    columns: int = 4,
    tile_width: int = 480,
    tile_height: int = 270,
) -> Any:
    """여러 프레임을 한 장에 모아 캡처한다. 시간에 따라 무엇이 일어나는지 볼 때.

    시뮬레이션처럼 프레임마다 달라지는 결과는 한 프레임으로 판단할 수 없다 -
    부딪히기 전부터 무너지고 있는지 같은 것은 여러 프레임을 나란히 봐야 보인다.
    칸마다 왼쪽 위에 프레임 번호를 적는다. 끝나면 사용자의 현재 프레임으로
    되돌린다.

    시뮬레이션은 앞 프레임부터 차례로 계산되므로, 뒤 프레임을 처음 캡처할 때는
    그만큼 오래 걸린다.

    Args:
        frames: 캡처할 프레임들. 최대 16개. 예: [1, 12, 20, 24, 36, 48]
        columns: 한 줄에 놓을 칸 수.
        tile_width: 칸 하나의 가로 픽셀.
        tile_height: 칸 하나의 세로 픽셀.
    """
    if not frames:
        raise ValueError("frames 가 비어 있습니다. 예: [1, 12, 24, 48]")
    if len(frames) > MAX_SEQUENCE_FRAMES:
        raise ValueError(
            f"프레임이 {len(frames)}개입니다. 최대 {MAX_SEQUENCE_FRAMES}개까지 한 장에 "
            f"모읍니다. 간격을 넓혀 고르세요."
        )
    if columns < 1:
        raise ValueError(f"columns 는 1 이상이어야 합니다: {columns}")
    rows = -(-len(frames) // columns)
    sheet_w, sheet_h = tile_width * min(columns, len(frames)), tile_height * rows
    if min(tile_width, tile_height) < 16 or max(sheet_w, sheet_h) > MAX_SIDE:
        raise ValueError(
            f"칸 {tile_width}x{tile_height} 로는 전체가 {sheet_w}x{sheet_h} 입니다. "
            f"칸은 16 이상, 전체 한 변은 {MAX_SIDE} 이하가 되게 주세요."
        )

    import OpenImageIO as oiio

    viewer = _scene_viewer()
    original = hou.frame()
    sheet = oiio.ImageBuf(oiio.ImageSpec(sheet_w, sheet_h, 3, "uint8"))
    try:
        with tempfile.TemporaryDirectory(prefix="hmcp_seq_") as tmp:
            for index, frame in enumerate(frames):
                tile_dir = Path(tmp) / f"tile{index}"
                tile_dir.mkdir()
                written = _flipbook_frame(
                    viewer, float(frame), tile_width, tile_height, tile_dir
                )
                tile = oiio.ImageBuf(str(written))
                if tile.spec().nchannels > 3:
                    tile = oiio.ImageBufAlgo.channels(tile, (0, 1, 2))
                # 흰 바탕에서도 읽히게 검은 글자에 흰 그림자를 깐다.
                label = f"F {frame:g}"
                oiio.ImageBufAlgo.render_text(tile, 9, 29, label, 22, "", (1.0, 1.0, 1.0))
                oiio.ImageBufAlgo.render_text(tile, 8, 28, label, 22, "", (0.0, 0.0, 0.0))
                col, row = index % columns, index // columns
                oiio.ImageBufAlgo.paste(sheet, col * tile_width, row * tile_height, 0, 0, tile)
            output = Path(tmp) / "sequence.png"
            if not sheet.write(str(output)):
                raise RuntimeError(f"모은 이미지를 쓰지 못했습니다: {sheet.geterror()}")
            data = output.read_bytes()
    finally:
        hou.setFrame(original)
    return image_result(data, "png")


def _flipbook_frame(
    viewer: hou.SceneViewer,
    frame: float,
    width: int,
    height: int,
    directory: Path,
    crop_to_camera: bool = False,
    image_format: str = "png",
) -> Path:
    """한 프레임을 flipbook 으로 이미지에 쓰고, 실제로 쓰인 파일을 돌려준다.

    PNG 는 알파가 있고 배경이 투명(0,0,0,0)으로 저장된다(실측). 알파를 버리는 곳
    (영상)에서는 배경이 검게 된다. 뷰포트 배경색이 필요하면 jpg 로 받는다 - JPG 는
    배경 회색이 그대로 남는다. BMP 는 배경이 더 어둡게, TGA 는 PNG 처럼 투명하게
    저장됐다.
    """
    output = directory / f"snapshot.{image_format}"

    settings = viewer.flipbookSettings().stash()
    settings.frameRange([frame, frame])
    settings.outputToMPlay(False)
    settings.useResolution(True)
    settings.resolution((width, height))
    settings.output(str(output))
    settings.cropOutMaskOverlay(crop_to_camera)
    # 뷰포트는 선형이 아니라 보정된 색으로 보이므로 감마를 맞춰 준다.
    settings.overrideGamma(2.2)

    # 격자와 기준면은 결과 판단에 방해가 되므로 잠시 감춘다.
    reference = viewer.referencePlane()
    construction = viewer.constructionPlane()
    was_reference = reference.isVisible()
    was_construction = construction.isVisible()
    reference.setIsVisible(False)
    construction.setIsVisible(False)
    try:
        viewer.flipbook(viewport=viewer.curViewport(), settings=settings)
    finally:
        reference.setIsVisible(was_reference)
        construction.setIsVisible(was_construction)

    written = _find_output(output)
    if written is None:
        raise RuntimeError(
            "캡처 파일이 만들어지지 않았습니다. 뷰포트가 그릴 수 있는 상태인지 "
            "확인하세요."
        )
    return written


def _find_output(expected: Path) -> Path | None:
    """flipbook 이 실제로 쓴 파일을 찾는다.

    프레임 패턴을 주지 않아도 Houdini 가 파일명에 프레임 번호를 붙일 수 있어서,
    기대한 이름이 없으면 같은 디렉토리에서 같은 확장자 파일을 찾는다.
    """
    if expected.exists():
        return expected
    candidates = sorted(expected.parent.glob(f"*{expected.suffix}"))
    return candidates[0] if candidates else None


@tool()
def frame_node(path: str | None = None) -> dict[str, Any]:
    """뷰포트를 특정 노드의 지오메트리에, 또는 path 를 비우면 씬 전체에 맞춘다.

    캡처 전에 부르면 만든 것이 화면 밖에 있는 일을 막을 수 있다. SOP 이면 그
    지오메트리, OBJ 이면 표시 SOP 의 지오메트리에 오브젝트 변환을 곱한 월드
    바운딩 박스에 맞춘다.

    Args:
        path: SOP 또는 OBJ 노드 경로. 예: /obj/castle/castle_wall, /obj/castle.
            생략하면 씬 전체(Frame All)에 맞춘다.
    """
    if path is None or path == "":
        viewport = _scene_viewer().curViewport()
        viewport.frameAll()
        return {"framed": "all"}

    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}. 씬 전체에 맞추려면 path 를 비우세요.")

    bbox = _world_bbox(node)
    viewport = _scene_viewer().curViewport()
    viewport.frameBoundingBox(bbox)
    return {"framed": node.path(), "center": list(bbox.center()), "size": list(bbox.sizevec())}


def _world_bbox(node: hou.Node) -> hou.BoundingBox:
    """노드의 월드 바운딩 박스. SOP 은 부모 OBJ 의 변환을, OBJ 는 자기 변환을 곱한다."""
    obj = node
    sop = node
    if getattr(node, "geometry", None) is None:
        display = getattr(node, "displayNode", None)
        sop = display() if display is not None else None
        if sop is None or getattr(sop, "geometry", None) is None:
            raise ValueError(
                f"{node.path()} ({node.type().category().name()}) 에는 지오메트리가 없습니다. "
                f"SOP 이나 표시 SOP 이 있는 OBJ 경로를 주세요. 전체를 맞추려면 frame_node() 를 path 없이 부르세요."
            )
    else:
        # SOP 이면 변환을 가진 가장 가까운 조상(OBJ)의 월드 변환을 쓴다.
        obj = node.parent()
        while obj is not None and getattr(obj, "worldTransform", None) is None:
            obj = obj.parent()
    geo = sop.geometry()
    if geo is None:
        raise ValueError(f"{sop.path()} 의 지오메트리를 읽지 못했습니다. cook_node 로 먼저 쿡해 보세요.")
    bbox = geo.boundingBox()
    transform = getattr(obj, "worldTransform", None) if obj is not None else None
    if transform is not None and bbox.isValid():
        bbox = _transformed(bbox, transform())
    return bbox


def _transformed(bbox: hou.BoundingBox, matrix: hou.Matrix4) -> hou.BoundingBox:
    """여덟 모서리를 옮겨 다시 감싼 박스."""
    lo, hi = bbox.minvec(), bbox.maxvec()
    corners = [
        hou.Vector3(x, y, z) * matrix
        for x in (lo[0], hi[0])
        for y in (lo[1], hi[1])
        for z in (lo[2], hi[2])
    ]
    # hou.BoundingBox() 기본값은 원점에 붙은 "유효한" 0 크기 박스다(22.0.368 실측) -
    # 거기서 enlargeToContain 하면 원점까지 늘어난다. 첫 모서리로 시작한다.
    first = corners[0]
    out = hou.BoundingBox(first[0], first[1], first[2], first[0], first[1], first[2])
    for corner in corners[1:]:
        out.enlargeToContain(corner)
    return out


@tool()
def viewport_info() -> dict[str, Any]:
    """현재 뷰포트의 이름, 크기, 카메라 상태, 지금 시점(피벗·거리·방위각·고도).

    view 는 set_view 에 그대로 되돌려 줄 수 있는 모양이다. 캡처하려고 시점을 바꾸기
    전에 읽어 두면 끝나고 사용자의 시점으로 되돌릴 수 있다.
    """
    viewer = _scene_viewer()
    viewport = viewer.curViewport()
    size = viewport.size()
    camera = viewport.camera()
    return {
        "view": _current_view(viewport),
        "name": viewport.name(),
        "size": [size[2], size[3]],
        "type": str(viewport.type()),
        "camera": _viewport_camera_path(viewport, camera),
        "camera_locked": viewport.isCameraLockedToView(),
        "frame": hou.frame(),
        "viewing_scene_graph": viewer.isViewingSceneGraph(),
        # Hydra 렌더러는 LOP 스테이지를 볼 때만 있다. /obj 를 보는 뷰어에서
        # currentHydraRenderer() 를 부르면 "not a scene graph view" 로 예외가
        # 난다(GUI 실측 - hython 에는 hou.ui 가 없어 테스트로 잡지 못했다).
        "renderer": viewer.currentHydraRenderer() if viewer.isViewingSceneGraph() else None,
    }


def _viewport_camera_path(viewport: Any, camera: Any) -> str | None:
    """보고 있는 카메라. OBJ 카메라 노드면 노드 경로, USD 카메라 프림이면 프림 경로.

    USD 프림을 볼 때 viewport.camera() 는 None 이다(GUI 실측) - cameraPath() 로 읽는다.
    """
    if camera is not None:
        return camera.path()
    try:
        path = viewport.cameraPath()
    except (hou.Error, AttributeError):
        return None
    return path or None


# ---- 뷰 방향·표시 방식 ------------------------------------------------
#
# 캡처 전에 무엇을 어떻게 볼지 정하는 것들이다. 같은 씬도 위에서 보느냐 앞에서
# 보느냐에 따라 알 수 있는 것이 다르다 - 배치가 맞는지는 위에서, 높이가 맞는지는
# 앞에서 봐야 안다.

DIRECTIONS = {
    "top": hou.geometryViewportType.Top,
    "bottom": hou.geometryViewportType.Bottom,
    "front": hou.geometryViewportType.Front,
    "back": hou.geometryViewportType.Back,
    "left": hou.geometryViewportType.Left,
    "right": hou.geometryViewportType.Right,
    "persp": hou.geometryViewportType.Perspective,
    "uv": hou.geometryViewportType.UV,
}

SHADING = {
    "wire": hou.glShadingType.Wire,
    "wire_ghost": hou.glShadingType.WireGhost,
    "hidden_line": hou.glShadingType.HiddenLineInvisible,
    "hidden_line_ghost": hou.glShadingType.HiddenLineGhost,
    "flat": hou.glShadingType.Flat,
    "flat_wire": hou.glShadingType.FlatWire,
    "smooth": hou.glShadingType.Smooth,
    "smooth_wire": hou.glShadingType.SmoothWire,
    "bbox": hou.glShadingType.WireBoundingBox,
}


@tool()
def set_viewport_camera(path: str | None = None, lock: bool = False) -> dict[str, Any]:
    """뷰포트를 카메라로 본다. 렌더가 실제로 무엇을 담는지 확인할 때 쓴다.

    OBJ 카메라 노드(/obj/shot_cam)와, LOP 스테이지를 보고 있을 때는 USD 카메라 프림
    경로(/cameras/shot_cam)를 받는다. path 를 생략하면 자유 시점으로 돌아간다.
    카메라가 아니면 씬의 카메라 목록을 알려 준다.

    Args:
        path: 카메라 노드 경로 또는 USD 카메라 프림 경로. 예: /obj/shot_cam, /cameras/shot_cam
        lock: True 면 뷰를 카메라에 잠가 실수로 시점이 움직이지 않게 한다.
    """
    viewer = _scene_viewer()
    viewport = viewer.curViewport()
    if path is None:
        viewport.useDefaultCamera()
        return {"camera": None, "note": "자유 시점으로 돌아갔습니다."}

    camera = hou.node(path)
    if camera is None and viewer.isViewingSceneGraph():
        # LOP 스테이지를 볼 때는 USD 카메라 프림 경로를 받는다. setCamera 는 없는
        # 프림 경로도 말없이 받고 빈 화면을 보여 주므로(22.0.368 GUI 실측) 먼저 확인한다.
        usd_cams = _stage_cameras(viewer)
        if usd_cams is not None and path not in usd_cams:
            raise ValueError(
                f"{path}: 스테이지에 그런 USD 카메라 프림이 없습니다. 스테이지의 카메라: "
                f"{', '.join(usd_cams) or '(없음 - houdini_mcp_lop 의 create_camera 로 만드세요)'}."
            )
        try:
            viewport.setCamera(path)
        except (hou.Error, TypeError) as exc:
            raise ValueError(
                f"USD 카메라 프림 {path} 로 보지 못했습니다({exc}). 스테이지에 그 프림이 있는지 "
                f"stage_info 등으로 확인하세요."
            ) from exc
        viewport.lockCameraToView(lock)
        return {"camera": path, "usd_prim": True, "locked": lock}
    if camera is None or not camera.type().name().startswith("cam"):
        cams = _scene_cameras()
        what = "그런 노드가 없습니다" if camera is None else f"카메라가 아닙니다({camera.type().name()})"
        raise ValueError(
            f"{path}: {what}. 씬의 카메라: {', '.join(cams) or '(없음 - create_node 로 cam 을 만드세요)'}. "
            f"USD 카메라 프림은 LOP 스테이지를 띄운 뷰어에서만 받습니다 - set_current_network(\"/stage\") 로 먼저 스테이지를 띄우세요."
        )

    viewport.setCamera(camera)
    viewport.lockCameraToView(lock)
    return {"camera": camera.path(), "comment": camera.comment(), "locked": lock}


def _stage_cameras(viewer: hou.SceneViewer) -> list[str] | None:
    """뷰어가 띄운 USD 스테이지의 카메라 프림 경로들. 스테이지를 못 읽으면 None."""
    try:
        from pxr import UsdGeom

        stage = viewer.stage()
    except Exception:  # noqa: BLE001 - 확인을 못 하면 setCamera 에 맡긴다
        return None
    if stage is None:
        return None
    return [
        str(prim.GetPath())
        for prim in stage.Traverse()
        # 뷰어가 자유 시점용으로 끼워 넣는 내부 카메라는 뺀다.
        if prim.IsA(UsdGeom.Camera) and not prim.GetName().startswith("__")
    ][:50]


def _scene_cameras() -> list[str]:
    root = hou.node("/obj")
    if root is None:
        return []
    return [n.path() for n in root.allSubChildren() if n.type().name().startswith("cam")][:20]


Direction = Literal["top", "bottom", "front", "back", "left", "right", "persp", "uv"]
Shading = Literal[
    "wire", "wire_ghost", "hidden_line", "hidden_line_ghost", "flat", "flat_wire",
    "smooth", "smooth_wire", "bbox",
]


@tool()
def set_viewport_direction(direction: Direction = "persp") -> dict[str, Any]:
    """뷰포트를 정해진 직교 방향(top/front/...)이나 persp·uv 뷰로 바꾼다. 자유 각도는 set_view.

    직교 뷰와 UV 뷰 전용이다. "3/4 각도에서 내려다보기" 같은 임의의 방위각·고도는
    `set_view(azimuth, elevation)` 가 잡는다.

    배치가 맞는지는 top 에서, 높이가 맞는지는 front 에서 봐야 안다. 방향을
    바꾸고 `frame_node()` 로 맞춘 뒤 `viewport_snapshot` 을 찍는 것이 보통이다.

    Args:
        direction: top / bottom / front / back / left / right / persp / uv
    """
    if direction not in DIRECTIONS:
        raise ValueError(
            f"direction 은 {', '.join(DIRECTIONS)} 중 하나여야 합니다: {direction!r}"
        )
    viewport = _scene_viewer().curViewport()
    viewport.changeType(DIRECTIONS[direction])
    return {"direction": direction, "type": str(viewport.type())}


_MARKERS = {
    "point_numbers": "showPointNumbers",
    "prim_numbers": "showPrimNumbers",
    "vertex_numbers": "showVertexNumbers",
    "point_markers": "showPointMarkers",
    "point_normals": "showPointNormals",
    "prim_normals": "showPrimNormals",
    "vertex_normals": "showVertexNormals",
    "backfaces": "showPrimBackfaces",
}
"""표시 옵션 이름 -> hou.GeometryViewportDisplaySet 메서드(22.0.368 에서 확인)."""


@tool()
def set_viewport_display(
    shading: Shading | None = None,
    ghost_others: bool = False,
    point_numbers: bool | None = None,
    prim_numbers: bool | None = None,
    vertex_numbers: bool | None = None,
    point_markers: bool | None = None,
    point_normals: bool | None = None,
    prim_normals: bool | None = None,
    vertex_normals: bool | None = None,
    backfaces: bool | None = None,
) -> dict[str, Any]:
    """뷰포트가 지오메트리를 어떻게 그릴지 정한다. 셰이딩과 번호·노멀·백페이스 표시.

    형태만 볼 때는 `smooth`, 토폴로지를 볼 때는 `wire` 나 `smooth_wire`, 아주 무거운
    씬은 `bbox` 가 빠르다. 노멀이 뒤집혔는지(point_normals/prim_normals, backfaces),
    점 순서가 맞는지(point_numbers) 를 스냅샷으로 확인할 때 켠다. 준 것만 바뀐다.

    ghost_others 를 켜면 지금 작업 중인 오브젝트 말고는 반투명으로 그린다.

    Args:
        shading: wire / wire_ghost / hidden_line / hidden_line_ghost / flat / flat_wire /
            smooth / smooth_wire / bbox. 생략하면 그대로.
        ghost_others: 작업 중이 아닌 오브젝트를 반투명으로.
        point_numbers: 포인트 번호 표시.
        prim_numbers: 프리미티브 번호 표시.
        vertex_numbers: 버텍스 번호 표시.
        point_markers: 포인트 마커 표시.
        point_normals: 포인트 노멀 표시.
        prim_normals: 프리미티브(면) 노멀 표시.
        vertex_normals: 버텍스 노멀 표시.
        backfaces: 뒷면을 다른 색으로 표시(뒤집힌 면 찾기).
    """
    if shading is not None and shading not in SHADING:
        raise ValueError(
            f"shading 은 {', '.join(SHADING)} 중 하나여야 합니다: {shading!r}"
        )
    settings = _scene_viewer().curViewport().settings()
    display_sets = [
        settings.displaySet(hou.displaySetType.SceneObject),
        settings.displaySet(hou.displaySetType.DisplayModel),
    ]

    changed: dict[str, Any] = {}
    if shading is not None:
        for display_set in display_sets:
            display_set.setShadedMode(SHADING[shading])
        changed["shading"] = shading
    if ghost_others:
        settings.displaySet(hou.displaySetType.GhostObject).setShadedMode(
            hou.glShadingType.WireGhost
        )
        changed["ghost_others"] = True
    wanted = {
        "point_numbers": point_numbers, "prim_numbers": prim_numbers,
        "vertex_numbers": vertex_numbers, "point_markers": point_markers,
        "point_normals": point_normals, "prim_normals": prim_normals,
        "vertex_normals": vertex_normals, "backfaces": backfaces,
    }
    for key, value in wanted.items():
        if value is None:
            continue
        for display_set in display_sets:
            getattr(display_set, _MARKERS[key])(bool(value))
        changed[key] = bool(value)
    if not changed:
        raise ValueError("바꿀 것을 적어도 하나 주세요. 예: shading='smooth_wire', point_numbers=True")
    return {"changed": changed, "applied_to": ["scene_objects", "display_model"]}


def _current_view(viewport: Any) -> dict[str, Any]:
    """기본 카메라가 바라보는 점·거리·방위각·고도. set_view 와 같은 좌표계.

    뷰포트 기본 카메라(GeometryViewportCamera)의 모델은 22.0.368 GUI 실측으로 정했다:

    - rotation() 은 카메라 방향 행렬의 **전치**(월드->카메라)다. OBJ 카메라처럼
      buildRotate((-elevation, azimuth, 0)) 를 그대로 넣으면 아래에서 올려다본다.
    - translation() 은 피벗 기준이 아니라 피벗을 포함한 값이다. 눈 위치는
      pivot + (translation - pivot) * C (C = 카메라 방향 행렬).

    피벗은 회전 중심일 뿐 바라보는 점이 아닐 수 있다(사용자가 팬 했을 때). 그래서
    target 은 눈에서 시선 방향으로 distance 만큼 간 점으로 계산한다 - 이 값을 set_view 에
    그대로 주면 같은 눈 위치·시선이 된다.
    """
    try:
        camera = viewport.defaultCamera()
        pivot = hou.Vector3(camera.pivot())
        offset = hou.Vector3(camera.translation()) - pivot
        rotation = camera.rotation().transposed()
    except (hou.Error, AttributeError):
        return {}
    matrix = hou.Matrix4(1.0)
    for row in range(3):
        for column in range(3):
            matrix.setAt(row, column, rotation.at(row, column))
    distance = abs(offset[2])
    eye = pivot + offset * matrix
    forward = (hou.Vector3(0.0, 0.0, -1.0) * matrix).normalized()
    target = eye + forward * distance
    # 각도는 시선 벡터에서 바로 구한다. 오일러(extractRotates)는 azimuth 90 에서
    # 짐벌락으로 elevation 을 0 으로 돌려준다(실측).
    back = -forward
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, back[1]))))
    azimuth = math.degrees(math.atan2(back[0], back[2]))
    return {
        "target": [round(value, 6) for value in target],
        "distance": round(distance, 4),
        "elevation": round(elevation, 3),
        "azimuth": round(azimuth, 3),
        "orthographic": bool(camera.isOrthographic()),
    }


@tool()
def set_view(
    azimuth: float = 45.0,
    elevation: float = 30.0,
    distance: float | None = None,
    target: str | list[float] | None = None,
) -> dict[str, Any]:
    """자유 시점을 각도·거리·바라볼 대상으로 정한다. 카메라 노드를 만들지 않는다.

    직교 뷰(top/front 등)나 UV 뷰로 바꾸는 것은 `set_viewport_direction` 이다.

    "3/4 각도에서 위로 내려다보기" 같은 확인 시점을 씬을 오염시키지 않고 잡는다.
    viewport_info 의 view 를 그대로 주면 사용자가 보던 시점으로 되돌아간다.

    Args:
        azimuth: 위에서 봤을 때의 방위각(도). 0 은 +Z 쪽(앞)에서, 90 은 +X 쪽에서 본다.
        elevation: 고도(도). 양수면 위에서 내려다본다. -89~89.
        distance: 대상까지의 거리. 생략하면 대상의 크기로 정한다.
        target: 바라볼 노드 경로(SOP/OBJ) 또는 [x, y, z]. 생략하면 지금 피벗.
    """
    if not -89.0 <= elevation <= 89.0:
        raise ValueError(f"elevation 은 -89~89 도여야 합니다: {elevation}")
    viewport = _scene_viewer().curViewport()
    if viewport.camera() is not None:
        viewport.useDefaultCamera()
    camera = viewport.defaultCamera()

    size = None
    if isinstance(target, str):
        node = hou.node(target)
        if node is None:
            raise ValueError(f"그런 노드가 없습니다: {target}")
        bbox = _world_bbox(node)
        pivot = hou.Vector3(bbox.center())
        size = max(bbox.sizevec())
    elif target is not None:
        if len(target) != 3:
            raise ValueError(f"target 은 노드 경로나 [x, y, z] 여야 합니다: {target}")
        pivot = hou.Vector3(target)
    else:
        current = _current_view(viewport)
        pivot = hou.Vector3(current.get("target") or camera.pivot())
    if distance is None:
        distance = max(size * 2.0, 0.1) if size else max(_current_view(viewport).get("distance") or 0.0, 1.0)
    if distance <= 0:
        raise ValueError(f"distance 는 0보다 커야 합니다: {distance}")

    # 뷰포트 카메라의 rotation 은 방향 행렬의 전치, translation 은 피벗을 포함한다
    # (_current_view 의 설명과 같은 실측).
    direction = hou.hmath.buildRotate((-elevation, azimuth, 0.0)).extractRotationMatrix3()
    camera.setPivot(pivot)
    camera.setRotation(direction.transposed())
    camera.setTranslation(pivot + hou.Vector3(0.0, 0.0, float(distance)))
    viewport.setDefaultCamera(camera)
    return {"view": _current_view(viewport), "requested": {
        "azimuth": azimuth, "elevation": elevation, "distance": distance,
        "target": list(pivot),
    }}


@tool()
def set_viewport_renderer(name: str | None = None) -> dict[str, Any]:
    """뷰포트용 Hydra 렌더러를 바꾼다. 이름을 생략하면 고를 수 있는 것을 알려 준다.

    뷰포트(`viewer.hydraRenderers()`) 전용이다. husk 최종 렌더에 쓸 수 있는 델리게이트
    목록은 houdini_mcp_render 의 `list_renderers` 가 준다 - 둘의 목록은 출처가 다르다.

    기본은 Houdini GL 이다. Karma XPU 로 바꾸면 실제 렌더에 가까운 그림을
    볼 수 있지만 훨씬 느리다 - 캡처 한 장을 위해 몇 초에서 몇 분이 걸린다.
    최종 확인이 필요할 때만 바꾸고, 끝나면 되돌린다.

    LOP 스테이지(/stage 등)를 보고 있을 때만 쓸 수 있다. /obj 를 보는 뷰어에는
    Hydra 렌더러가 없다.

    Args:
        name: 렌더러 이름. 생략하면 지금 것과 고를 수 있는 것만 돌려준다.
    """
    viewer = _scene_viewer()
    if not viewer.isViewingSceneGraph():
        raise ValueError(
            f"뷰어가 {viewer.pwd().path()} 를 보고 있어 Hydra 렌더러가 없습니다. "
            f"렌더러는 LOP 스테이지를 볼 때만 바뀝니다 - set_current_network('/stage') 로 "
            f"LOP 네트워크를 띄운 뒤 다시 부르세요."
        )
    available = list(viewer.hydraRenderers())
    if name is None:
        return {"current": viewer.currentHydraRenderer(), "available": available}

    if name not in available:
        raise ValueError(
            f"그런 렌더러가 없습니다: {name!r}. 쓸 수 있는 것: {', '.join(available)}"
        )
    viewer.setHydraRenderer(name)
    return {"current": viewer.currentHydraRenderer(), "available": available}


# ---- 패널 ------------------------------------------------------------


@tool()
def list_panes() -> dict[str, Any]:
    """지금 열려 있는 패널 탭들. 사용자가 무엇을 보고 있는지 알 수 있다.

    네트워크 에디터가 어느 네트워크를 열고 있는지도 함께 주므로,
    "이거 고쳐 줘" 처럼 대상이 생략된 요청의 맥락을 잡는 데 쓴다.
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "UI 가 없는 세션이라 패널을 볼 수 없습니다. Houdini 를 GUI 로 실행하세요."
        )
    tabs = []
    for tab in hou.ui.paneTabs():
        entry: dict[str, Any] = {
            "name": tab.name(),
            "type": str(tab.type()).rsplit(".", 1)[-1],
            "current": bool(tab.isCurrentTab()),
        }
        pwd = getattr(tab, "pwd", None)
        if pwd is not None:
            try:
                entry["network"] = pwd().path()
            except hou.OperationFailed:
                pass
        tabs.append(entry)
    return {"count": len(tabs), "panes": tabs}


@tool()
def set_current_network(path: str) -> dict[str, Any]:
    """네트워크 에디터가 보는 네트워크를 바꾼다.

    작업한 곳을 사용자에게 열어 보여줄 때 쓴다. `set_selection` 과 함께 쓰면
    "여기 이것들을 만들었습니다" 가 화면에 그대로 뜬다.

    Args:
        path: 열 네트워크 경로. 예: /obj/castle
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "UI 가 없는 세션이라 네트워크 에디터를 다룰 수 없습니다. "
            "Houdini 를 GUI 로 실행하세요."
        )
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")

    editors = [
        tab for tab in hou.ui.paneTabs() if tab.type() == hou.paneTabType.NetworkEditor
    ]
    if not editors:
        raise RuntimeError(
            "열려 있는 네트워크 에디터가 없습니다. 네트워크 뷰 패널을 하나 열어 주세요."
        )

    changed = []
    for editor in editors:
        editor.setPwd(node)
        changed.append(editor.name())
    return {"network": node.path(), "comment": node.comment(), "editors": changed}
