"""Viewport capture and control tools.

`viewport_snapshot` is the core. After building a scene you must be able to check the result
by eye; that is the basis for fixing it.

Capture runs Houdini's flipbook for a single frame. It is the same approach Houdini itself uses in
`husd/assetutils.py: saveThumbnailFromViewer()`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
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
"""Maximum pixels per side. An image that is too large makes the response heavy before the model even receives it."""


def _scene_viewer() -> hou.SceneViewer:
    """Get the current scene viewer.

    Uses must_be_current=False. Capture must work even when the user is looking at another
    tab.
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "No UI in this session, so the viewport is unavailable. "
            "Run Houdini with the GUI."
        )
    viewer = toolutils.sceneViewer(must_be_current=False)
    if viewer is None:
        raise RuntimeError("No scene viewer found. Open a Scene View pane.")
    return viewer


@tool()
def viewport_snapshot(
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    frame: float | None = None,
    crop_to_camera: bool = False,
) -> Any:
    """Capture the current viewport and return it as an image.

    Use it after creating or editing nodes to check what the result actually looks like.

    Args:
        width: Width in pixels.
        height: Height in pixels.
        frame: Frame to capture. Defaults to the current frame.
        crop_to_camera: Crop away everything outside the camera mask. Only meaningful
            while looking through a camera.
    """
    if width < 1 or height < 1:
        raise ValueError(f"Invalid resolution: {width}x{height}. Width and height must be at least 1.")
    if width > MAX_SIDE or height > MAX_SIDE:
        raise ValueError(
            f"Resolution too large: {width}x{height}. Keep each side at {MAX_SIDE} or below."
        )

    viewer = _scene_viewer()
    at_frame = hou.frame() if frame is None else float(frame)
    with tempfile.TemporaryDirectory(prefix="hmcp_snap_") as tmp:
        written = _flipbook_frame(viewer, at_frame, width, height, Path(tmp), crop_to_camera)
        return image_result(written.read_bytes(), "png")


MAX_SEQUENCE_FRAMES = 16
"""Number of frames that fit on one sheet. If the cells get smaller they cannot be read."""


@tool()
def viewport_sequence(
    frames: list[float],
    columns: int = 4,
    tile_width: int = 480,
    tile_height: int = 270,
) -> Any:
    """Capture several frames into one contact-sheet image, to see what happens over time.

    Results that change per frame (simulations) cannot be judged from one frame; you
    need frames side by side. Each tile is labelled with its frame number in the top
    left. The user's current frame is restored afterwards.

    Simulations cook from the earliest frame onward, so the first capture of a late
    frame is slow.

    Args:
        frames: Frames to capture, at most 16. Example: [1, 12, 20, 24, 36, 48]
        columns: Tiles per row.
        tile_width: Width of one tile in pixels.
        tile_height: Height of one tile in pixels.
    """
    if not frames:
        raise ValueError("frames is empty. Example: [1, 12, 24, 48]")
    if len(frames) > MAX_SEQUENCE_FRAMES:
        raise ValueError(
            f"{len(frames)} frames given; at most {MAX_SEQUENCE_FRAMES} fit on one sheet. "
            f"Pick fewer frames with wider spacing."
        )
    if columns < 1:
        raise ValueError(f"columns must be at least 1: {columns}")
    rows = -(-len(frames) // columns)
    sheet_w, sheet_h = tile_width * min(columns, len(frames)), tile_height * rows
    if min(tile_width, tile_height) < 16 or max(sheet_w, sheet_h) > MAX_SIDE:
        raise ValueError(
            f"Tiles of {tile_width}x{tile_height} give a {sheet_w}x{sheet_h} sheet. "
            f"Keep each tile side at 16 or more and each sheet side at {MAX_SIDE} or below."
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
                # Lay a white shadow under black text so it stays readable on a white background.
                label = f"F {frame:g}"
                oiio.ImageBufAlgo.render_text(tile, 9, 29, label, 22, "", (1.0, 1.0, 1.0))
                oiio.ImageBufAlgo.render_text(tile, 8, 28, label, 22, "", (0.0, 0.0, 0.0))
                col, row = index % columns, index // columns
                oiio.ImageBufAlgo.paste(sheet, col * tile_width, row * tile_height, 0, 0, tile)
            output = Path(tmp) / "sequence.png"
            if not sheet.write(str(output)):
                raise RuntimeError(f"Could not write the combined image: {sheet.geterror()}")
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
    """Write one frame to an image with flipbook and return the file actually written.

    PNG has alpha and is saved with a transparent (0,0,0,0) background (measured). Where alpha is
    dropped (video) the background turns black. If you need the viewport background color, take
    jpg - JPG keeps the gray background as is. BMP was saved with a darker background, and TGA
    transparent like PNG.
    """
    output = directory / f"snapshot.{image_format}"

    settings = viewer.flipbookSettings().stash()
    settings.frameRange([frame, frame])
    settings.outputToMPlay(False)
    settings.useResolution(True)
    settings.resolution((width, height))
    settings.output(str(output))
    settings.cropOutMaskOverlay(crop_to_camera)
    # The viewport shows corrected color, not linear, so match the gamma.
    settings.overrideGamma(2.2)

    # The grid and ground plane get in the way of judging the result, so hide them for a moment.
    reference = viewer.referencePlane()
    construction = viewer.constructionPlane()
    was_reference = reference.isVisible()
    was_construction = construction.isVisible()
    reference.setIsVisible(False)
    construction.setIsVisible(False)
    _settle(viewer)
    try:
        viewer.flipbook(viewport=viewer.curViewport(), settings=settings)
    finally:
        reference.setIsVisible(was_reference)
        construction.setIsVisible(was_construction)

    written = _find_output(output)
    if written is None:
        raise RuntimeError(
            "The capture file was not created. Check that the viewport is in a "
            "drawable state."
        )
    return written


def _settle(viewer: hou.SceneViewer) -> None:
    """Cook the displayed SOP before capture and redraw the viewport.

    Capturing right after set_view or a cook sometimes captured the previous screen from before
    the cook finished (fine on retry; 2026-10-06 test session report H6). Cook the same node the
    viewport draws first and request a screen refresh. It is an auxiliary step of capture, so a
    failure does not block the capture. Can only be verified in the GUI.
    """
    try:
        network = viewer.pwd()
        shown = network.displayNode() if hasattr(network, "displayNode") else None
        if shown is not None:
            shown.cook()
    except hou.Error:
        pass
    try:
        viewer.curViewport().draw()
        hou.ui.triggerUpdate()
    except (AttributeError, hou.Error):
        pass


def _find_output(expected: Path) -> Path | None:
    """Find the file flipbook actually wrote.

    Even when no frame pattern is given, Houdini may append a frame number to the file name, so
    if the expected name is missing, look for a file with the same extension in the same directory.
    """
    if expected.exists():
        return expected
    candidates = sorted(expected.parent.glob(f"*{expected.suffix}"))
    return candidates[0] if candidates else None


@tool()
def frame_node(path: str | None = None) -> dict[str, Any]:
    """Frame the viewport on a node's geometry, or on the whole scene when path is empty.

    Call it before a capture so the result is not off screen. For a SOP it fits that
    geometry; for an OBJ it fits the display SOP's geometry times the object transform
    (world bounding box).

    Args:
        path: SOP or OBJ node path. Example: /obj/castle/castle_wall, /obj/castle.
            Omit to frame the whole scene (Frame All).
    """
    if path is None or path == "":
        viewport = _scene_viewer().curViewport()
        viewport.frameAll()
        return {"framed": "all"}

    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}. Leave path empty to frame the whole scene.")

    bbox = _world_bbox(node)
    viewport = _scene_viewer().curViewport()
    viewport.frameBoundingBox(bbox)
    return {"framed": node.path(), "center": list(bbox.center()), "size": list(bbox.sizevec())}


def _world_bbox(node: hou.Node) -> hou.BoundingBox:
    """World bounding box of a node. For a SOP multiply the parent OBJ transform, for an OBJ its own transform."""
    obj = node
    sop = node
    if getattr(node, "geometry", None) is None:
        display = getattr(node, "displayNode", None)
        sop = display() if display is not None else None
        if sop is None or getattr(sop, "geometry", None) is None:
            raise ValueError(
                f"{node.path()} ({node.type().category().name()}) has no geometry. "
                f"Pass a SOP, or an OBJ that has a display SOP. To frame everything, call frame_node() without path."
            )
    else:
        # For a SOP, use the world transform of the nearest ancestor (OBJ) that has a transform.
        obj = node.parent()
        while obj is not None and getattr(obj, "worldTransform", None) is None:
            obj = obj.parent()
    geo = sop.geometry()
    if geo is None:
        raise ValueError(f"Could not read geometry of {sop.path()}. Cook it first with cook_node.")
    bbox = geo.boundingBox()
    transform = getattr(obj, "worldTransform", None) if obj is not None else None
    if transform is not None and bbox.isValid():
        bbox = _transformed(bbox, transform())
    return bbox


def _transformed(bbox: hou.BoundingBox, matrix: hou.Matrix4) -> hou.BoundingBox:
    """Box that wraps the eight transformed corners again."""
    lo, hi = bbox.minvec(), bbox.maxvec()
    corners = [
        hou.Vector3(x, y, z) * matrix
        for x in (lo[0], hi[0])
        for y in (lo[1], hi[1])
        for z in (lo[2], hi[2])
    ]
    # hou.BoundingBox() default is a "valid" zero-size box pinned at the origin (measured in 22.0.368) -
    # calling enlargeToContain on it stretches to the origin as well. Start from the first corner.
    first = corners[0]
    out = hou.BoundingBox(first[0], first[1], first[2], first[0], first[1], first[2])
    for corner in corners[1:]:
        out.enlargeToContain(corner)
    return out


@tool()
def viewport_info() -> dict[str, Any]:
    """Current viewport name, size, camera state and view (target, distance, azimuth, elevation).

    The view dict can be passed straight back to set_view. Read it before changing the
    view for a capture so you can restore the user's view afterwards.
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
        # A Hydra renderer exists only when looking at a LOP stage. Calling
        # currentHydraRenderer() on a viewer looking at /obj raises "not a scene graph view"
        # (measured in the GUI - hython has no hou.ui, so tests could not catch it).
        "renderer": viewer.currentHydraRenderer() if viewer.isViewingSceneGraph() else None,
    }


def _viewport_camera_path(viewport: Any, camera: Any) -> str | None:
    """The camera being viewed. Node path for an OBJ camera node, prim path for a USD camera prim.

    When viewing a USD prim, viewport.camera() is None (measured in the GUI) - read cameraPath().
    """
    if camera is not None:
        return camera.path()
    try:
        path = viewport.cameraPath()
    except (hou.Error, AttributeError):
        return None
    return path or None


# ---- View direction and display mode ---------------------------------
#
# These decide what to look at and how before capture. The same scene reveals different
# things from above and from the front - whether the layout is right is visible from above,
# whether the heights are right only from the front.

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
    """Look through a camera in the viewport, to check what a render will actually contain.

    Accepts an OBJ camera node (/obj/shot_cam) or, while viewing a LOP stage, a USD
    camera prim path (/cameras/shot_cam). Omit path to return to the free view. If path
    is not a camera, the error lists the scene's cameras.

    Args:
        path: Camera node path or USD camera prim path. Example: /obj/shot_cam, /cameras/shot_cam
        lock: True locks the view to the camera so it cannot be moved by accident.
    """
    viewer = _scene_viewer()
    viewport = viewer.curViewport()
    if path is None:
        viewport.useDefaultCamera()
        return {"camera": None, "note": "Returned to the free view."}

    camera = hou.node(path)
    if camera is None and viewer.isViewingSceneGraph():
        # When viewing a LOP stage, accept a USD camera prim path. setCamera quietly accepts
        # a nonexistent prim path too and shows an empty screen (22.0.368 GUI measured), so check first.
        usd_cams = _stage_cameras(viewer)
        if usd_cams is not None and path not in usd_cams:
            raise ValueError(
                f"{path}: no such USD camera prim on the stage. Stage cameras: "
                f"{', '.join(usd_cams) or '(none - create one with create_camera (lop package))'}."
            )
        try:
            viewport.setCamera(path)
        except (hou.Error, TypeError) as exc:
            raise ValueError(
                f"Could not view through USD camera prim {path} ({exc}). Check that the prim exists "
                f"on the stage, e.g. with stage_info (lop package)."
            ) from exc
        viewport.lockCameraToView(lock)
        return {"camera": path, "usd_prim": True, "locked": lock}
    if camera is None or not camera.type().name().startswith("cam"):
        cams = _scene_cameras()
        what = "no such node" if camera is None else f"not a camera ({camera.type().name()})"
        raise ValueError(
            f"{path}: {what}. Scene cameras: {', '.join(cams) or '(none - create a cam with create_node)'}. "
            f"USD camera prims only work in a viewer showing a LOP stage - call set_current_network(\"/stage\") first."
        )

    viewport.setCamera(camera)
    viewport.lockCameraToView(lock)
    return {"camera": camera.path(), "comment": camera.comment(), "locked": lock}


def _stage_cameras(viewer: hou.SceneViewer) -> list[str] | None:
    """Camera prim paths of the USD stage the viewer has up. None if the stage cannot be read."""
    try:
        from pxr import UsdGeom

        stage = viewer.stage()
    except Exception:  # noqa: BLE001 - if it cannot be checked, leave it to setCamera
        return None
    if stage is None:
        return None
    return [
        str(prim.GetPath())
        for prim in stage.Traverse()
        # Leave out the internal camera the viewer inserts for free-look.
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
    """Switch the viewport to a fixed direction (top/front/...) or the persp or uv view. For free angles use set_view.

    Only for orthographic and UV views; arbitrary azimuth/elevation such as a
    three-quarter view is `set_view(azimuth, elevation)`.

    Check layout from top and heights from front. Typical flow: set the direction,
    `frame_node()`, then `viewport_snapshot`.

    Args:
        direction: top / bottom / front / back / left / right / persp / uv
    """
    if direction not in DIRECTIONS:
        raise ValueError(
            f"direction must be one of {', '.join(DIRECTIONS)}: {direction!r}"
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
"""Display option name -> hou.GeometryViewportDisplaySet method (confirmed in 22.0.368)."""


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
    """Set how the viewport draws geometry: shading, numbers, normals and backfaces.

    Use `smooth` to judge form, `wire` or `smooth_wire` for topology, `bbox` for very
    heavy scenes. Turn on normals (point_normals/prim_normals, backfaces) or point_numbers
    to check for flipped normals or point order in a snapshot. Only the arguments you pass
    change.

    ghost_others draws everything except the object being worked on as translucent.

    Args:
        shading: wire / wire_ghost / hidden_line / hidden_line_ghost / flat / flat_wire /
            smooth / smooth_wire / bbox. Omit to leave unchanged.
        ghost_others: Draw non-active objects translucent.
        point_numbers: Show point numbers.
        prim_numbers: Show primitive numbers.
        vertex_numbers: Show vertex numbers.
        point_markers: Show point markers.
        point_normals: Show point normals.
        prim_normals: Show primitive (face) normals.
        vertex_normals: Show vertex normals.
        backfaces: Show back faces in a different colour (find flipped faces).
    """
    if shading is not None and shading not in SHADING:
        raise ValueError(
            f"shading must be one of {', '.join(SHADING)}: {shading!r}"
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
        raise ValueError("Pass at least one setting to change. Example: shading='smooth_wire', point_numbers=True")
    return {"changed": changed, "applied_to": ["scene_objects", "display_model"]}


def _current_view(viewport: Any) -> dict[str, Any]:
    """Point, distance, azimuth and elevation the default camera looks at. Same coordinate system as set_view.

    The model of the viewport default camera (GeometryViewportCamera) was settled by 22.0.368 GUI measurement:

    - rotation() is the **transpose** of the camera orientation matrix (world->camera). Feeding
      buildRotate((-elevation, azimuth, 0)) as is, like an OBJ camera, looks up from below.
    - translation() is not relative to the pivot; it includes the pivot. Eye position is
      pivot + (translation - pivot) * C (C = camera orientation matrix).

    The pivot is only the center of rotation and may not be the point looked at (when the user
    panned). So target is computed as the point distance away from the eye along the view
    direction - passing this value to set_view as is gives the same eye position and view.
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
    # Angles come straight from the view vector. Euler (extractRotates) returns elevation 0
    # at azimuth 90 because of gimbal lock (measured).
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
    """Set the free view by angles, distance and target. Creates no camera node.

    For orthographic views (top/front) or the UV view use `set_viewport_direction`. A viewport
    that is in one of those views is switched back to perspective first.

    Sets up a checking view such as a three-quarter look from above without polluting the
    scene. Passing the view from viewport_info restores the user's original view.

    Args:
        azimuth: Azimuth in degrees seen from above. 0 looks from +Z (front), 90 from +X.
        elevation: Elevation in degrees, -89 to 89. Positive looks down from above.
        distance: Distance to the target. Omit to derive it from the target's size.
        target: Node path (SOP/OBJ) to look at, or [x, y, z]. Omit to keep the current pivot.
    """
    if not -89.0 <= elevation <= 89.0:
        raise ValueError(f"elevation must be between -89 and 89 degrees: {elevation}")
    viewport = _scene_viewer().curViewport()
    if viewport.camera() is not None:
        viewport.useDefaultCamera()
    # The camera of a fixed orthographic view (top/front ...) does not accept rotation - it failed with "Cannot change the rotation of
    # fixed orthographic views" (2026-10-06 tool log, H11). Free look is a perspective view.
    if viewport.type() != hou.geometryViewportType.Perspective:
        viewport.changeType(hou.geometryViewportType.Perspective)
    camera = viewport.defaultCamera()

    size = None
    if isinstance(target, str):
        node = hou.node(target)
        if node is None:
            raise ValueError(f"No such node: {target}")
        bbox = _world_bbox(node)
        pivot = hou.Vector3(bbox.center())
        size = max(bbox.sizevec())
    elif target is not None:
        if len(target) != 3:
            raise ValueError(f"target must be a node path or [x, y, z]: {target}")
        pivot = hou.Vector3(target)
    else:
        current = _current_view(viewport)
        pivot = hou.Vector3(current.get("target") or camera.pivot())
    if distance is None:
        distance = max(size * 2.0, 0.1) if size else max(_current_view(viewport).get("distance") or 0.0, 1.0)
    if distance <= 0:
        raise ValueError(f"distance must be greater than 0: {distance}")

    # The viewport camera rotation is the transpose of the orientation matrix, and translation includes the pivot
    # (same measurement as the _current_view description).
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
    """Switch the viewport's Hydra renderer. Omit name to list the available ones.

    Viewport only (`viewer.hydraRenderers()`). For the delegates usable in a final husk
    render use `list_renderers` (render package); the two lists come from different sources.

    The default is Houdini GL. Karma XPU looks closer to a real render but is much slower
    (seconds to minutes per capture). Switch only for a final check, then switch back.

    Works only while viewing a LOP stage (/stage etc.); a viewer on /obj has no Hydra renderer.

    Args:
        name: Renderer name. Omit to just return the current and available renderers.
    """
    viewer = _scene_viewer()
    if not viewer.isViewingSceneGraph():
        raise ValueError(
            f"The viewer is showing {viewer.pwd().path()}, which has no Hydra renderer. "
            f"The renderer can only change while viewing a LOP stage - open the LOP network "
            f"with set_current_network('/stage') and call again."
        )
    available = list(viewer.hydraRenderers())
    if name is None:
        return {"current": viewer.currentHydraRenderer(), "available": available}

    if name not in available:
        raise ValueError(
            f"No such renderer: {name!r}. Available: {', '.join(available)}"
        )
    viewer.setHydraRenderer(name)
    return {"current": viewer.currentHydraRenderer(), "available": available}


# ---- Panels ----------------------------------------------------------


@tool()
def list_panes() -> dict[str, Any]:
    """List the open pane tabs, to see what the user is looking at.

    Includes which network each network editor has open, so use it to find the context
    of requests with an omitted target such as "fix this".
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "No UI in this session, so panes are unavailable. Run Houdini with the GUI."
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
    """Change which network the network editors show.

    Use it to show the user where you worked. Combined with `set_selection`, the nodes you
    created are highlighted on screen.

    Args:
        path: Network path to open. Example: /obj/castle
    """
    if not hou.isUIAvailable():
        raise RuntimeError(
            "No UI in this session, so network editors are unavailable. "
            "Run Houdini with the GUI."
        )
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")

    editors = [
        tab for tab in hou.ui.paneTabs() if tab.type() == hou.paneTabType.NetworkEditor
    ]
    if not editors:
        raise RuntimeError(
            "No network editor is open. Open a Network View pane."
        )

    changed = []
    for editor in editors:
        editor.setPwd(node)
        changed.append(editor.name())
    return {"network": node.path(), "comment": node.comment(), "editors": changed}
