"""Helpers that read render settings from a USD stage and check it before rendering. No tools.

파라미터 이름을 하드코딩하지 않는 이유가 여기 있다. `karmarendersettings` 의
파라미터 이름은 버전이 올라가면 바뀌지만, 스테이지에 찍히는 `UsdRender`
스키마는 USD 표준이라 바뀌지 않는다. 노드가 아니라 결과물(스테이지)을 본다.

UsdRender 스키마: https://openusd.org/release/api/usd_render_page_front.html
"""

from __future__ import annotations

from typing import Any

from pxr import Sdf, UsdGeom, UsdLux, UsdRender, UsdShade

from . import _paths as paths
from ._common import writable_dir

MAX_LISTED = 20
"""예시로 보여줄 프림 개수. 전부 보내면 컨텍스트만 태운다."""


# ---- 스테이지 질의 ----------------------------------------------------


def find_settings_prims(stage) -> list[str]:
    """스테이지에 있는 RenderSettings 프림 전부."""
    return [
        prim.GetPath().pathString
        for prim in stage.TraverseAll()
        if prim.IsA(UsdRender.Settings)
    ]


def resolve_settings(stage, prim_path: str | None = None) -> UsdRender.Settings:
    """쓸 RenderSettings 를 정한다.

    prim_path 를 주면 그것을, 아니면 스테이지 메타데이터의 기본 설정을 쓴다.
    그것도 없고 후보가 여럿이면 고르라고 한다 - 아무거나 고르면 엉뚱한 것을
    렌더한다.
    """
    if prim_path:
        prim = stage.GetPrimAtPath(Sdf.Path(prim_path))
        if not prim or not prim.IsValid():
            found = find_settings_prims(stage)
            raise ValueError(
                f"No such prim on the stage: {prim_path}. "
                f"RenderSettings candidates: {', '.join(found) or 'none'}"
            )
        settings = UsdRender.Settings(prim)
        if not settings:
            raise ValueError(
                f"{prim_path} is not a RenderSettings prim "
                f"(type={prim.GetTypeName()}). "
                f"RenderSettings candidates: {', '.join(find_settings_prims(stage)) or 'none'}"
            )
        return settings

    default = UsdRender.Settings.GetStageRenderSettings(stage)
    if default:
        return default

    found = find_settings_prims(stage)
    if len(found) == 1:
        return UsdRender.Settings(stage.GetPrimAtPath(Sdf.Path(found[0])))
    if not found:
        raise ValueError(
            "There is no RenderSettings prim on the stage. Create and attach a "
            "Karma Render Settings LOP with set_render_settings."
        )
    raise ValueError(
        f"There are several RenderSettings prims but no stage default: {', '.join(found)}. "
        f"Pick one with settings_prim."
    )


def _targets(rel) -> list[str]:
    if not rel:
        return []
    return [path.pathString for path in rel.GetTargets()]


def value_now(attr) -> Any:
    """어트리뷰트의 지금 값. 타임 샘플이 있으면 현재 프레임에서 읽는다.

    실측: Houdini 는 `$F4` 가 든 출력 경로처럼 시간에 따라 바뀌는 파라미터를 타임
    샘플로 쓴다(productName 에 샘플 240개). 기본 시간으로 `Get()` 하면 빈 문자열이
    나와 "출력 경로가 없다" 는 잘못된 진단을 낸다. USD 도 특정 시간에서는 타임
    샘플이 기본값을 이긴다.
    """
    if not attr:
        return None
    if attr.GetNumTimeSamples():
        import hou

        return attr.Get(hou.frame())
    return attr.Get()


def _get(attr) -> Any:
    """어트리뷰트 값을 JSON 으로 나갈 수 있는 형태로."""
    return _plain(value_now(attr))


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Sdf.AssetPath):
        return value.path
    if hasattr(value, "__len__") and not isinstance(value, str):
        try:
            return [_plain(item) for item in value]
        except TypeError:
            pass
    return str(value)


def describe_var(prim) -> dict[str, Any]:
    """RenderVar(AOV) 하나."""
    var = UsdRender.Var(prim)
    return {
        "prim": prim.GetPath().pathString,
        "source_name": _get(var.GetSourceNameAttr()),
        "source_type": _get(var.GetSourceTypeAttr()),
        "data_type": _get(var.GetDataTypeAttr()),
    }


def describe_product(stage, path: str) -> dict[str, Any]:
    """RenderProduct 하나 - 어디에 무엇을 쓰는지."""
    prim = stage.GetPrimAtPath(Sdf.Path(path))
    if not prim or not prim.IsValid():
        return {"prim": path, "missing": True}
    product = UsdRender.Product(prim)
    var_paths = _targets(product.GetOrderedVarsRel())
    return {
        "prim": path,
        "product_type": _get(product.GetProductTypeAttr()),
        "product_name": _get(product.GetProductNameAttr()),
        "resolution": _get(product.GetResolutionAttr()),
        "camera": _targets(product.GetCameraRel()),
        "vars": [
            describe_var(stage.GetPrimAtPath(Sdf.Path(vp)))
            for vp in var_paths[:MAX_LISTED]
            if stage.GetPrimAtPath(Sdf.Path(vp))
        ],
        "var_count": len(var_paths),
    }


def describe_settings(stage, settings: UsdRender.Settings) -> dict[str, Any]:
    """RenderSettings 하나를 통째로. 스키마가 정의한 것만 이름으로 읽는다."""
    product_paths = _targets(settings.GetProductsRel())
    return {
        "prim": settings.GetPath().pathString,
        "resolution": _get(settings.GetResolutionAttr()),
        "camera": _targets(settings.GetCameraRel()),
        "pixel_aspect_ratio": _get(settings.GetPixelAspectRatioAttr()),
        "aspect_ratio_conform_policy": _get(
            settings.GetAspectRatioConformPolicyAttr()
        ),
        "data_window_ndc": _get(settings.GetDataWindowNDCAttr()),
        "included_purposes": _get(settings.GetIncludedPurposesAttr()),
        "material_binding_purposes": _get(settings.GetMaterialBindingPurposesAttr()),
        "disable_motion_blur": _get(settings.GetDisableMotionBlurAttr()),
        "disable_depth_of_field": _get(settings.GetDisableDepthOfFieldAttr()),
        "instantaneous_shutter": _get(settings.GetInstantaneousShutterAttr()),
        "rendering_color_space": _get(settings.GetRenderingColorSpaceAttr()),
        "products": [describe_product(stage, p) for p in product_paths[:MAX_LISTED]],
        "product_count": len(product_paths),
        "renderer_settings": _renderer_attrs(settings.GetPrim()),
    }


def _renderer_attrs(prim, limit: int = 40) -> dict[str, Any]:
    """스키마 밖의, 실제로 값을 써 넣은 어트리뷰트들.

    `karma:global:samplesperpixel` 처럼 델리게이트가 읽는 설정이 여기 들어온다.
    이름을 미리 알 필요 없이 "찍혀 있는 것"을 그대로 보여준다.
    """
    schema_names = set(UsdRender.Settings.GetSchemaAttributeNames(True))
    out: dict[str, Any] = {}
    for attr in prim.GetAttributes():
        name = attr.GetName()
        if name in schema_names or not attr.HasAuthoredValue():
            continue
        out[name] = _plain(value_now(attr))
        if len(out) >= limit:
            out["…"] = "more exist"
            break
    return out


def stage_frame_range(stage) -> dict[str, Any]:
    return {
        "start": stage.GetStartTimeCode() if stage.HasAuthoredTimeCodeRange() else None,
        "end": stage.GetEndTimeCode() if stage.HasAuthoredTimeCodeRange() else None,
        "fps": stage.GetFramesPerSecond(),
    }


# ---- 렌더 전 점검 ------------------------------------------------------


def expected_product_outputs(
    stage, settings_prim: str | None, frames: list[float] | None = None
) -> list[str]:
    """RenderSettings 가 프레임마다 어디에 쓸 것이라고 말하는지(전개판). 모르면 빈 목록.

    productName 은 `$F4` 때문에 프레임마다 다른 타임 샘플로 찍힌다. 프레임별로 읽는다.
    """
    try:
        settings = resolve_settings(stage, settings_prim)
    except ValueError:
        return []
    out: list[str] = []
    for path in _targets(settings.GetProductsRel()):
        prim = stage.GetPrimAtPath(Sdf.Path(path))
        if not prim:
            continue
        attr = UsdRender.Product(prim).GetProductNameAttr()
        if frames and attr.GetNumTimeSamples():
            names = [attr.Get(frame) for frame in frames]
        else:
            names = [value_now(attr)]
        for name in names:
            if not name:
                continue
            resolved = paths.to_path(str(name)).as_posix()
            if resolved not in out:
                out.append(resolved)
    return out


def render_checks(stage, settings_prim: str | None = None) -> dict[str, Any]:
    """렌더를 걸기 전에 무엇이 빠졌는지 전부 훑는다.

    렌더는 비싸다. 걸고 나서 새까만 것을 보고 알아차리는 대신, 걸기 전에
    안다. errors 가 하나라도 있으면 렌더해 봐야 소용이 없고, warnings 는
    나올 그림이 의도와 다를 수 있다는 뜻이다.
    """
    errors: list[str] = []
    warnings: list[str] = []
    facts: dict[str, Any] = {}

    # 1. RenderSettings
    try:
        settings = resolve_settings(stage, settings_prim)
    except ValueError as exc:
        return {
            "ok": False,
            "errors": [str(exc)],
            "warnings": [],
            "checks": {"settings_prims": find_settings_prims(stage)},
        }
    facts["settings_prim"] = settings.GetPath().pathString

    # 2. 해상도
    resolution = value_now(settings.GetResolutionAttr())
    facts["resolution"] = _plain(resolution)
    if not resolution or min(resolution) <= 0:
        errors.append(
            f"Invalid resolution: {_plain(resolution)}. Set the RenderSettings "
            f"resolution to at least 1."
        )

    # 3. 카메라
    camera_targets = _targets(settings.GetCameraRel())
    facts["camera"] = camera_targets
    cameras = [
        prim.GetPath().pathString
        for prim in stage.TraverseAll()
        if prim.IsA(UsdGeom.Camera)
    ]
    facts["cameras_on_stage"] = cameras[:MAX_LISTED]
    if not camera_targets:
        errors.append(
            "RenderSettings does not point to a camera. Cameras on the stage: "
            f"{', '.join(cameras) or 'none - create one with a camera LOP (lop package: create_camera)'}"
        )
    else:
        for target in camera_targets:
            prim = stage.GetPrimAtPath(Sdf.Path(target))
            if not prim or not prim.IsValid():
                errors.append(
                    f"The camera RenderSettings points to is not on the stage: {target}. "
                    f"Available cameras: {', '.join(cameras) or 'none'}"
                )
            elif not prim.IsA(UsdGeom.Camera):
                errors.append(
                    f"{target} is not a camera (type={prim.GetTypeName()}). "
                    f"Available cameras: {', '.join(cameras) or 'none'}"
                )

    # 4. 라이트 - 없으면 husk 가 헤드라이트를 만들거나 새까맣게 나온다
    lights = [
        prim.GetPath().pathString
        for prim in stage.TraverseAll()
        if prim.HasAPI(UsdLux.LightAPI)
    ]
    facts["lights"] = lights[:MAX_LISTED]
    facts["light_count"] = len(lights)
    if not lights:
        warnings.append(
            "There are no lights. husk creates a temporary headlight by default "
            "(--headlight distant), but that is not the intended picture. Add a "
            "domelight or distantlight LOP."
        )

    # 5. 렌더할 지오메트리
    gprims = [
        prim
        for prim in stage.TraverseAll()
        if prim.IsA(UsdGeom.Gprim) and prim.IsActive()
    ]
    facts["gprim_count"] = len(gprims)
    if not gprims:
        errors.append(
            "There is no geometry (Gprim) to render on the stage. Bring something "
            "in with a sopimport or reference LOP."
        )

    # 6. 머티리얼 바인딩
    unbound = []
    for prim in gprims:
        binding = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
        if not binding or not binding[0] or not binding[0].GetPrim().IsValid():
            unbound.append(prim.GetPath().pathString)
    facts["unbound_gprims"] = unbound[:MAX_LISTED]
    facts["unbound_count"] = len(unbound)
    if unbound:
        warnings.append(
            f"{len(unbound)} geometry prim(s) have no material bound "
            f"(e.g. {', '.join(unbound[:3])}). Karma renders them default grey. "
            f"Assign one with assign_material (mat package)."
        )

    # 7. 출력 경로
    products = []
    for path in _targets(settings.GetProductsRel()):
        info = describe_product(stage, path)
        name = info.get("product_name")
        if not name:
            errors.append(
                f"RenderProduct {path} has no output path (productName). "
                f"Set an output path with set_render_settings(output=...)."
            )
        else:
            resolved = paths.to_path(str(name))
            ok, reason = writable_dir(resolved)
            info["output"] = resolved.as_posix()
            info["output_writable"] = ok
            info["output_note"] = reason
            if not ok:
                errors.append(f"Cannot write to the output path: {resolved} - {reason}")
            if not info.get("vars"):
                warnings.append(
                    f"RenderProduct {path} has no RenderVar (AOV). "
                    f"At least a beauty var is needed to get a picture."
                )
        products.append(info)
    facts["products"] = products
    if not products:
        errors.append(
            "RenderSettings has no RenderProduct, so nothing says where to write. "
            "Set an output path with set_render_settings(output=...)."
        )

    # 8. 프레임 범위
    facts["frame_range"] = stage_frame_range(stage)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": facts,
    }
