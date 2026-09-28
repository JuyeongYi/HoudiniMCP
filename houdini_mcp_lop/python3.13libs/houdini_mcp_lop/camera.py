"""USD 카메라 - camera LOP 을 만들고 대상 프림에 맞춰 프레이밍한다.

카메라는 `UsdGeom.Camera` 프림이라 스테이지의 일부다(lop 소유). 렌더 설정의
camera 관계를 거는 것은 렌더 설정 쓰기이므로 houdini_mcp_render 의 일이다.

프레이밍은 `UsdGeom.BBoxCache` 로 대상의 월드 바운드를 재고, 바운드를 담는 구가
화각(가로·세로 중 좁은 쪽)에 들어오는 거리에 카메라를 둔다. 바라보는 회전은
`hou.hmath.buildRotateLookAt` 으로 만든다(카메라는 로컬 -Z 로 본다).

camera LOP 파라미터(22.0.368 실측): focalLength, horizontalAperture,
verticalAperture 는 인코딩이 필요 없는 이름이다. 세로 조리개의 짝 메뉴 이름은
`aperture` 이고 `setratio` 면 aspectratiox / aspectratioy 로 세로를 정한다.
clippingRange 는 clippingRange1 / clippingRange2 로 나뉜다.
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
"""프레이밍 방향 기본값(대상에서 카메라 쪽). 정면에서 약간 오른쪽 위 - 3/4 뷰."""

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
    """USD 카메라를 만든다(camera LOP). frame_prims 를 주면 그 프림들이 화면에 차게 놓는다.

    프림 경로와 노드 이름은 역할이 드러나게 짓는다 - `/cameras/shot_cam`,
    `turntable_cam` 처럼. 결과에 월드 위치·회전·화각·대상 바운드가 붙는다.
    뷰포트로 들여다보거나 렌더 설정에 거는 것은 다른 팩의 일이다(base 뷰포트,
    render 의 렌더 설정). 빈 LOP 네트워크를 주면 입력 없이 만든다.

    Args:
        lop: 입력이 될 LOP 노드 또는 네트워크 경로.
        primpath: 만들 카메라 프림 경로. 예: /cameras/shot_cam
        comment: 이 카메라가 무엇을 보는지. 노드 코멘트로 남는다. 영어로 쓴다.
        frame_prims: 화면에 담을 프림 패턴. 예: "/world/hero", "/world/**",
            "%type:Mesh". 생략하면 프레이밍하지 않고 translate/rotate 를 쓴다.
        focal: 초점 거리(mm). 생략하면 50.
        resolution: [가로, 세로] 픽셀. 세로 조리개를 이 비율로 맞춘다.
            예: [1920, 1080]. 생략하면 노드 기본 비율.
        direction: 대상에서 카메라 쪽으로 향하는 방향 [x, y, z]. frame_prims 와
            함께 쓴다. 예: [0, 0, 1] 은 정면, [1, 0, 0] 은 오른쪽.
            생략하면 약간 오른쪽 위에서 보는 3/4 뷰.
        padding: 프레이밍 여유 배율. 1.0 이면 바운드 구가 화면에 꽉 찬다.
        translate: 프레이밍하지 않을 때 위치 [x, y, z].
        rotate: 프레이밍하지 않을 때 회전 [rx, ry, rz] (도). 카메라는 -Z 로 본다.
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
    """
    from pxr import UsdGeom

    if frame_prims and (translate is not None or rotate is not None):
        raise ValueError(
            "frame_prims 와 translate/rotate 를 함께 줄 수 없습니다. 프레이밍하려면 "
            "frame_prims 와 direction 을, 직접 놓으려면 translate/rotate 만 주세요."
        )
    if resolution is not None and (
        len(resolution) != 2 or min(resolution) <= 0
    ):
        raise ValueError(
            f"resolution 은 [가로, 세로] 양의 정수 둘이어야 합니다: {resolution!r}"
        )
    if padding <= 0:
        raise ValueError(f"padding 은 0 보다 커야 합니다: {padding}")
    if focal is not None and focal <= 0:
        raise ValueError(f"focal 은 0 보다 커야 합니다: {focal}")
    if direction is not None and not frame_prims:
        raise ValueError("direction 은 frame_prims 와 함께 씁니다.")
    if direction is not None and (len(direction) != 3 or not any(direction)):
        raise ValueError(f"direction 은 0 이 아닌 [x, y, z] 여야 합니다: {direction!r}")

    framing: dict[str, Any] | None = None
    if frame_prims:
        _, source = resolve_target(lop)
        if source is None:
            raise ValueError(
                f"{lop} 에 스테이지가 없어 {frame_prims!r} 를 찾을 수 없습니다. "
                f"대상이 있는 LOP 노드 경로를 주세요."
            )
        stage = stage_of(source)
        paths = expand_pattern(source, frame_prims)
        bound = world_bound(stage, paths)
        if bound is None:
            raise ValueError(
                f"{frame_prims!r} 에 바운드가 없습니다(지오메트리가 없거나 "
                f"보이지 않습니다). prim_info 의 world_bbox 로 확인하세요."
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
        # 세로 조리개를 가로 조리개와 해상도 비율로 정한다(aperture=setratio).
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
        # 작은 대상이면 기본 near(1.0)가 대상을 자른다. 거리에 맞춰 잡는다.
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
            # 파라미터는 mm, 스테이지 값은 Houdini 가 장면 단위로 바꾼 것이다
            # (35mm -> 0.35). 화각은 둘의 비율이라 같다.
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
