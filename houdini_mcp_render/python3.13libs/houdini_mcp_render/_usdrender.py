"""Helpers that read render settings from a USD stage and check it before rendering. No tools.

Here is the reason parameter names are not hardcoded. The parameter names of `karmarendersettings`
change as the version goes up, but the `UsdRender` schema stamped on the stage
is a USD standard and does not change. We look at the result (the stage), not the node.

UsdRender schema: https://openusd.org/release/api/usd_render_page_front.html
"""

from __future__ import annotations

from typing import Any

from pxr import Sdf, UsdGeom, UsdLux, UsdRender, UsdShade

from . import _paths as paths
from ._common import writable_dir

MAX_LISTED = 20
"""Number of prims to show as examples. Sending them all would only burn context."""


# ---- stage queries ----------------------------------------------------


def find_settings_prims(stage) -> list[str]:
    """All RenderSettings prims on the stage."""
    return [
        prim.GetPath().pathString
        for prim in stage.TraverseAll()
        if prim.IsA(UsdRender.Settings)
    ]


def resolve_settings(stage, prim_path: str | None = None) -> UsdRender.Settings:
    """Decide which RenderSettings to use.

    If prim_path is given, that one; otherwise the default settings in the stage metadata.
    If there is none of those either and there are several candidates, ask to pick one - picking an arbitrary one would
    render the wrong thing.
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
    """Current value of an attribute. If there are time samples, read at the current frame.

    Measured: Houdini writes parameters that change over time, like an output path containing `$F4`, as time
    samples (240 samples on productName). `Get()` at the default time returns an empty string
    and yields the wrong diagnosis that "there is no output path". In USD too, at a specific time the time
    sample wins over the default value.
    """
    if not attr:
        return None
    if attr.GetNumTimeSamples():
        import hou

        return attr.Get(hou.frame())
    return attr.Get()


def _get(attr) -> Any:
    """Attribute value in a form that can go out as JSON."""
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
    """One RenderVar (AOV)."""
    var = UsdRender.Var(prim)
    return {
        "prim": prim.GetPath().pathString,
        "source_name": _get(var.GetSourceNameAttr()),
        "source_type": _get(var.GetSourceTypeAttr()),
        "data_type": _get(var.GetDataTypeAttr()),
    }


def describe_product(stage, path: str) -> dict[str, Any]:
    """One RenderProduct - what is written where."""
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
    """One RenderSettings in full. Only what the schema defines is read by name."""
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
    """Attributes outside the schema that actually have a value written.

    Settings the delegate reads, like `karma:global:samplesperpixel`, come in here.
    Shows "what is stamped" as it is, without needing to know the names beforehand.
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


# ---- pre-render checks ------------------------------------------------------


def expected_product_outputs(
    stage, settings_prim: str | None, frames: list[float] | None = None
) -> list[str]:
    """Where RenderSettings says it will write per frame (expanded form). Empty list if unknown.

    productName is stamped as a different time sample per frame because of `$F4`. Read it per frame.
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
    """Sweep everything that is missing before launching a render.

    Rendering is expensive. Instead of noticing a pitch-black result after launching, know
    before launching. If there is even one error, rendering is pointless, and warnings
    mean the picture that comes out may differ from the intent.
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

    # 2. Resolution
    resolution = value_now(settings.GetResolutionAttr())
    facts["resolution"] = _plain(resolution)
    if not resolution or min(resolution) <= 0:
        errors.append(
            f"Invalid resolution: {_plain(resolution)}. Set the RenderSettings "
            f"resolution to at least 1."
        )

    # 3. Camera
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

    # 4. Lights - if there are none, husk makes a headlight or the result comes out pitch black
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

    # 5. Geometry to render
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

    # 6. Material binding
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

    # 7. Output path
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

    # 8. Frame range
    facts["frame_range"] = stage_frame_range(stage)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": facts,
    }
