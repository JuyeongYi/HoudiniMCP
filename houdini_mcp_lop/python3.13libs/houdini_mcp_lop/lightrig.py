"""Verification light rig: 3-point lighting plus environment dome, placed relative to a target and camera.

For look-dev, turntables and "just make it visible" checks. It is not a final lighting design. The directions are set not by fixed
angles but **relative to the azimuth from which the camera looks at the target**, and the distance is set from the size of the target's
bound. So it lights the same way regardless of scene size or camera position.

    key   45 degrees right of the camera, 40 degrees up
    fill  50 degrees left of the camera, 15 degrees up (weak)
    rim   behind the target (opposite the camera), slightly right, 30 degrees up

Key, fill and rim are distant lights, so only the direction they shine in matters. Still, the positions are
placed around the target so that it is visible in the viewport where the light comes from.
"""

from __future__ import annotations

import math
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._lightcommon import LIGHT_TYPES, light_brief
from .usdcommon import (
    expand_pattern,
    insert_lop,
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

RIG_PLAN = (
    # Name, azimuth relative to the camera (degrees, + is to the camera's right), elevation (degrees), label
    ("key_light", 45.0, 40.0, "Key light"),
    ("fill_light", -50.0, 15.0, "Fill light"),
    ("rim_light", 160.0, 30.0, "Rim light"),
)

DISTANCE_SCALE = 3.0
"""How many times the target radius away to place the light. Distant lights use only direction, so this is for display."""


def _normalize(v):
    length = math.sqrt(sum(c * c for c in v)) or 1.0
    return [c / length for c in v]


def _cross(a, b):
    return [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]


def _view_frame(stage, camera: str | None, center, up):
    """(horizontal vector back pointing toward the camera, right vector right, camera position used)."""
    from pxr import UsdGeom

    if camera:
        prim = prim_at(stage, camera)
        if not prim.IsA(UsdGeom.Camera):
            raise ValueError(
                f"{camera} is not a camera (type {prim.GetTypeName()}). "
                f"Find cameras with find_prims(pattern='%type:Camera') or "
                f"create one with create_camera."
            )
        eye = list(
            UsdGeom.Xformable(prim).ComputeLocalToWorldTransform(0).ExtractTranslation()
        )
    else:
        # With no camera, assume it is viewed from the front (+Z if Y-up, -Y if Z-up).
        front = [0.0, 0.0, 1.0] if up[1] == 1.0 else [0.0, -1.0, 0.0]
        eye = [c + f for c, f in zip(center, front)]

    to_eye = [e - c for e, c in zip(eye, center)]
    # Remove the up component to make it horizontal. If the camera is directly above, use the front.
    dot = sum(a * b for a, b in zip(to_eye, up))
    back = [a - dot * b for a, b in zip(to_eye, up)]
    if math.sqrt(sum(c * c for c in back)) < 1e-6:
        back = [0.0, 0.0, 1.0] if up[1] == 1.0 else [0.0, -1.0, 0.0]
    back = _normalize(back)
    forward = [-c for c in back]
    right = _normalize(_cross(forward, up))
    return back, right, eye


@tool()
@undoable("Create light rig")
def create_light_rig(
    lop: str,
    comment: str,
    target: str | None = None,
    camera: str | None = None,
    root: str = "/lights",
    key_intensity: float = 3.0,
    fill_intensity: float = 1.0,
    rim_intensity: float = 2.0,
    dome_texture: str | None = None,
    dome_intensity: float = 0.3,
) -> dict[str, Any]:
    """Create a basic verification rig: 3-point lights (key/fill/rim) plus an environment dome, relative to a target and camera.

    For quick look-dev and render checks, not final lighting; build final lighting one
    light at a time with create_light. Adjust any light afterwards with
    set_usd_attribute(values={"inputs:intensity": ..., ...}); prim_info shows a light's
    current values. Key is upper right of the camera, fill is weaker on the left, rim is
    behind the target; angles are measured from the camera's bearing to the target.
    Without a camera, the view is assumed to be from the front (+Z for Y-up).

    Args:
        lop: Input LOP node or network path.
        comment: What this rig lights. Stored as the node comment (English).
        target: Prim pattern to light, e.g. "/world/hero", "/world/**". Omit to use the
            whole stage bounds.
        camera: Camera prim path that defines the bearing, e.g. /cameras/shot_cam.
        root: Prim path that holds the lights, e.g. /lights.
        key_intensity: Key light intensity.
        fill_intensity: Fill light intensity.
        rim_intensity: Rim light intensity.
        dome_texture: HDRI file for the environment dome. Omit for a uniform color.
        dome_intensity: Environment dome intensity.
    """
    _, source = resolve_target(lop)
    base = root.rstrip("/") or "/lights"

    if source is not None:
        stage = stage_of(source)
        paths = expand_pattern(source, target) if target else ["/"]
        bound = world_bound(stage, paths)
        up = list(up_vector(stage))
    else:
        if target or camera:
            raise ValueError(
                f"{lop} has no stage, so target / camera cannot be found. "
                f"Pass the path of a LOP node that contains geometry."
            )
        stage, bound, up = None, None, [0.0, 1.0, 0.0]

    center = bound[2] if bound else [0.0, 0.0, 0.0]
    radius = bound[3] if bound else 1.0
    if stage is not None:
        back, right, eye = _view_frame(stage, camera, center, up)
    else:
        back, right, eye = [0.0, 0.0, 1.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]
    distance = radius * DISTANCE_SCALE

    created: list[str] = []
    placements: list[dict[str, Any]] = []
    current = None
    intensities = {
        "key_light": key_intensity,
        "fill_light": fill_intensity,
        "rim_light": rim_intensity,
    }
    for name, azimuth, elevation, label in RIG_PLAN:
        az, el = math.radians(azimuth), math.radians(elevation)
        horizontal = [
            b * math.cos(az) + r * math.sin(az) for b, r in zip(back, right)
        ]
        direction = [
            h * math.cos(el) + u * math.sin(el) for h, u in zip(horizontal, up)
        ]
        position = [c + d * distance for c, d in zip(center, direction)]
        rotate = look_at_rotation(position, center, up)

        node_type, token = LIGHT_TYPES["distant"]
        light_comment = f"{label} of the verification rig"
        if current is None:
            light, _ = place_lop(lop, node_type, name, light_comment)
        else:
            light, _ = insert_lop(current, node_type, name, light_comment)
        light.parm("primpath").set(f"{base}/{name}")
        light.parm("lighttype").set(token)
        set_usd_parm(light, "inputs:intensity", intensities[name])
        set_xform_parms(light, position, rotate)
        created.append(light.path())
        placements.append(
            {"name": name, "azimuth": azimuth, "elevation": elevation,
             "translate": position, "rotate": rotate}
        )
        current = light

    dome, _ = insert_lop(
        current, LIGHT_TYPES["dome"][0], "env_dome", "Environment dome of the rig"
    )
    dome.parm("primpath").set(f"{base}/env_dome")
    set_usd_parm(dome, "inputs:intensity", dome_intensity)
    if dome_texture:
        set_usd_parm(dome, "inputs:texture:file", dome_texture)
    created.append(dome.path())

    # The comment describing the whole rig goes on the last node. This is the rig's output.
    dome.setComment(comment)
    dome.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    from pxr import Usd, UsdLux

    after = stage_of(dome)
    rig_paths = {f"{base}/{name}" for name, *_ in RIG_PLAN} | {f"{base}/env_dome"}
    lights = [
        light_brief(prim)
        for prim in Usd.PrimRange(after.GetPseudoRoot(), Usd.PrimDefaultPredicate)
        if prim.HasAPI(UsdLux.LightAPI) and str(prim.GetPath()) in rig_paths
    ]

    return node_report(
        dome,
        {
            "root": base,
            "nodes": created,
            "reference": {
                "target": target or "/",
                "camera": camera,
                "eye": eye,
                "center": center,
                "radius": radius,
                "up": up,
            },
            "placements": placements,
            "lights": lights,
        },
    )
