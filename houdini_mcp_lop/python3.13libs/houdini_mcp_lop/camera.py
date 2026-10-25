"""USD cameras: create a camera LOP and frame target prims.

A camera is a `UsdGeom.Camera` prim, so it is part of the stage (owned by lop). Setting the render settings'
camera relationship is a render settings write, so that is the job of houdini_mcp_render.

Framing measures the target's world bound with `UsdGeom.BBoxCache` and puts the camera at the distance where the
sphere containing the bound fits in the field of view (the narrower of horizontal/vertical). The look-at rotation is built with
`hou.hmath.buildRotateLookAt` (a camera looks along local -Z).

camera LOP parameters (measured on 22.0.368): focalLength, horizontalAperture,
verticalAperture are names that need no encoding. The paired menu name of the vertical aperture is
`aperture`, and with `setratio` the vertical is set by aspectratiox / aspectratioy.
clippingRange is split into clippingRange1 / clippingRange2.
"""

from __future__ import annotations

import math
from typing import Any

from houdini_mcp import tool, undoable

from .usdcommon import (
    expand_pattern,
    jsonify,
    look_at_rotation,
    node_report,
    place_lop,
    prim_at,
    resolve_target,
    set_usd_parm,
    set_xform_parms,
    stage_of,
    up_vector,
    world_bound,
)

DEFAULT_DIRECTION_Y_UP = (0.7, 0.45, 1.0)
"""Default framing direction (from the target toward the camera). Slightly up and to the right of front - a 3/4 view."""

DEFAULT_DIRECTION_Z_UP = (0.7, -1.0, 0.45)


@tool()
@undoable("Create camera")
def create_camera(
    lop: str,
    primpath: str,
    comment: str,
    frame_prims: str | None = None,
    focal: float | None = None,
    resolution: list[int] | None = None,
    direction: list[float] | None = None,
    padding: float = 1.1,
    translate: list[float] | None = None,
    rotate: list[float] | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Create a USD camera (camera LOP). With frame_prims, place it so those prims fill the view.

    Name the prim and node by role, e.g. `/cameras/shot_cam`, `turntable_cam`. The result
    includes world position, rotation, field of view and target bounds. Looking through
    it in the viewport (base package) and assigning it in render settings
    (render package) are separate tools. An empty LOP network creates the camera with no input.

    Args:
        lop: Input LOP node or network path.
        primpath: Camera prim path to create, e.g. /cameras/shot_cam.
        comment: What this camera looks at. Stored as the node comment (English).
        frame_prims: Prim pattern to fit in view, e.g. "/world/hero", "/world/**",
            "%type:Mesh". Omit to skip framing and use translate/rotate.
        focal: Focal length in mm. Defaults to 50.
        resolution: [width, height] in pixels; sets the vertical aperture to this ratio,
            e.g. [1920, 1080]. Omit for the node's default ratio.
        direction: Direction [x, y, z] from the target toward the camera; use with
            frame_prims. E.g. [0, 0, 1] is front, [1, 0, 0] is right. Omit for a 3/4 view
            from slightly right and above.
        padding: Framing margin multiplier. 1.0 makes the bounding sphere exactly fill the view.
        translate: Position [x, y, z] when not framing.
        rotate: Rotation [rx, ry, rz] in degrees when not framing. The camera looks down -Z.
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    from pxr import UsdGeom

    if frame_prims and (translate is not None or rotate is not None):
        raise ValueError(
            "Pass either frame_prims or translate/rotate, not both. To frame, use "
            "frame_prims (and direction); to place manually, use only translate/rotate."
        )
    if resolution is not None and (
        len(resolution) != 2 or min(resolution) <= 0
    ):
        raise ValueError(
            f"resolution must be two positive integers [width, height]: {resolution!r}"
        )
    if padding <= 0:
        raise ValueError(f"padding must be greater than 0: {padding}")
    if focal is not None and focal <= 0:
        raise ValueError(f"focal must be greater than 0: {focal}")
    if direction is not None and not frame_prims:
        raise ValueError("direction is used together with frame_prims.")
    if direction is not None and (len(direction) != 3 or not any(direction)):
        raise ValueError(f"direction must be a non-zero [x, y, z]: {direction!r}")

    framing: dict[str, Any] | None = None
    if frame_prims:
        _, source = resolve_target(lop)
        if source is None:
            raise ValueError(
                f"{lop} has no stage, so {frame_prims!r} cannot be found. "
                f"Pass the path of a LOP node that contains the targets."
            )
        stage = stage_of(source)
        paths = expand_pattern(source, frame_prims)
        bound = world_bound(stage, paths)
        if bound is None:
            raise ValueError(
                f"{frame_prims!r} has no bounds (no geometry, or not visible). "
                f"Check world_bbox with prim_info."
            )
        up = list(up_vector(stage))
        framing = {"paths": paths, "bound": bound, "up": up}

    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "camera"
    created, rewired = place_lop(lop, "camera", node_name or leaf, comment)
    created.parm("primpath").set(primpath)

    applied = []
    if focal is not None:
        applied.append(set_usd_parm(created, "focalLength", float(focal)))
    if resolution is not None:
        # Set the vertical aperture from the horizontal aperture and the resolution ratio (aperture=setratio).
        created.parm("aperture").set("setratio")
        created.parm("aspectratiox").set(float(resolution[0]))
        created.parm("aspectratioy").set(float(resolution[1]))

    focal_mm = created.parm("focalLength").eval()
    h_aperture = created.parm("horizontalAperture").eval()
    if resolution is not None:
        v_aperture = h_aperture * resolution[1] / resolution[0]
    else:
        v_aperture = h_aperture * (
            created.parm("aspectratioy").eval() / created.parm("aspectratiox").eval()
        )
    h_fov = 2.0 * math.atan(h_aperture / (2.0 * focal_mm))
    v_fov = 2.0 * math.atan(v_aperture / (2.0 * focal_mm))

    if framing is not None:
        center, radius = framing["bound"][2], framing["bound"][3]
        up = framing["up"]
        default = DEFAULT_DIRECTION_Y_UP if up[1] == 1.0 else DEFAULT_DIRECTION_Z_UP
        towards = list(direction) if direction is not None else list(default)
        length = math.sqrt(sum(c * c for c in towards))
        towards = [c / length for c in towards]
        distance = padding * radius / math.sin(min(h_fov, v_fov) / 2.0)
        eye = [c + t * distance for c, t in zip(center, towards)]
        translate = eye
        rotate = look_at_rotation(eye, center, up)
        # For a small target the default near (1.0) would clip the target. Set it to fit the distance.
        created.parm("clippingRange1").set(max(1e-3, (distance - radius) * 0.1))
        created.parm("clippingRange2").set(max(1e4, (distance + radius) * 10.0))
        set_usd_parm(created, "focusDistance", distance)
        framing = {
            "prims": framing["paths"][:20],
            "prim_count": len(framing["paths"]),
            "bbox": framing["bound"][:2],
            "center": center,
            "radius": radius,
            "distance": distance,
            "direction": towards,
        }

    set_xform_parms(created, translate, rotate)

    prim = prim_at(stage_of(created), primpath)
    camera = UsdGeom.Camera(prim)
    world = UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(0)
    gf_camera = camera.GetCamera(0)

    return node_report(
        created,
        {
            "camera": primpath,
            "world_translate": list(world.ExtractTranslation()),
            "rotate": list(rotate) if rotate is not None else None,
            # The parameter is in mm; the stage value is what Houdini converted to scene units
            # (35mm -> 0.35). The field of view is the ratio of the two, so it is the same.
            "focal_length_mm": focal_mm,
            "horizontal_aperture_mm": h_aperture,
            "usd_focal_length": camera.GetFocalLengthAttr().Get(),
            "usd_horizontal_aperture": camera.GetHorizontalApertureAttr().Get(),
            "usd_vertical_aperture": camera.GetVerticalApertureAttr().Get(),
            "horizontal_fov": gf_camera.GetFieldOfView(gf_camera.FOVHorizontal),
            "vertical_fov": gf_camera.GetFieldOfView(gf_camera.FOVVertical),
            "clipping_range": jsonify(camera.GetClippingRangeAttr().Get()),
            "resolution": resolution,
            "framing": framing,
            "parms": applied,
            "rewired": rewired,
        },
    )
