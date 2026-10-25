"""Shared light helpers (no tools; not in TOOL_MODULES).

Used together by lights (list/create/link lights), lightrig (default lighting for
verification) and stage (the light section of prim_info). Kept here instead of
having the tool modules import each other, so one broken module does not stop the other tools from registering.

Light attribute names are the USD names as they are (inputs:intensity, inputs:shaping:cone:angle ...).
No aliases. Reading (the light section of prim_info) and writing (set_usd_attribute,
the properties of create_light) use the same names, so a key that was read can be fed back in as is.
There is no dedicated tool for editing values either - light attributes are USD attributes, so
set_usd_attribute alone is enough, and it finds and applies the shaping/shadow APIs via the schema registry.
"""

from __future__ import annotations

from typing import Any, Literal

from ._schemas import api_definition
from .usdcommon import jsonify

LightType = Literal["distant", "sphere", "point", "disk", "rect", "cylinder", "dome"]

LIGHT_TYPES: dict[str, tuple[str, str | None]] = {
    "distant": ("light::2.0", "UsdLuxDistantLight"),
    "sphere": ("light::2.0", "UsdLuxSphereLight"),
    "point": ("light::2.0", "point"),
    "disk": ("light::2.0", "UsdLuxDiskLight"),
    "rect": ("light::2.0", "UsdLuxRectLight"),
    "cylinder": ("light::2.0", "UsdLuxCylinderLight"),
    "dome": ("domelight::3.0", None),
}
"""Light kind -> (LOP node type, lighttype token). The tokens were confirmed by measurement.

The dome is not in the lighttype of `light::2.0`; it has its own node. In 22.0 `domelight::3.0`
creates a `UsdLuxDomeLight_1` prim (the new dome schema). `point` is a SphereLight with
`treatAsPoint` turned on.
"""

LIGHT_API_SECTIONS = (("shaping", "ShapingAPI"), ("shadow", "ShadowAPI"))
"""API schemas shown grouped separately in the light section (section key, schema name).

Attribute names come from the schema registry (not hardcoded). The renderer reads these
attributes only when the API is applied. When it is not applied, the schema defaults are shown -
when set_usd_attribute receives one of these names it applies the API first.
"""

POSITION_DIGITS = 6
"""Digits to round the light section's world position/direction to. Removes noise such as 1e-17."""


def light_brief(prim) -> dict[str, Any]:
    """Summarize one light prim."""
    from pxr import UsdGeom, UsdLux

    light = UsdLux.LightAPI(prim)
    xformable = UsdGeom.Xformable(prim)
    matrix = xformable.ComputeLocalToWorldTransform(0) if xformable else None

    return {
        "path": str(prim.GetPath()),
        "name": prim.GetName(),
        "type": str(prim.GetTypeName()),
        "intensity": light.GetIntensityAttr().Get(),
        "exposure": light.GetExposureAttr().Get(),
        "color": jsonify(light.GetColorAttr().Get()),
        "visibility": str(UsdGeom.Imageable(prim).ComputeVisibility()),
        "active": prim.IsActive(),
        "translate": list(matrix.ExtractTranslation()) if matrix else None,
    }


def collection_brief(collection) -> dict[str, Any]:
    """One light/shadow linking collection. Used by both the result of set_light_link and the light section."""
    include_root = collection.GetIncludeRootAttr().Get()
    return {
        "include_root": bool(include_root) if include_root is not None else None,
        "includes": [str(p) for p in collection.GetIncludesRel().GetTargets()],
        "excludes": [str(p) for p in collection.GetExcludesRel().GetTargets()],
    }


def light_kind(prim) -> str:
    """As the light_type vocabulary of create_light. The prim type name when nothing matches."""
    type_name = str(prim.GetTypeName())
    if type_name == "SphereLight":
        treat = prim.GetAttribute("treatAsPoint")
        return "point" if treat and treat.Get() else "sphere"
    if type_name.startswith("DomeLight"):
        return "dome"
    for kind, (_, token) in LIGHT_TYPES.items():
        if token == f"UsdLux{type_name}":
            return kind
    return type_name or "untyped"


def settable(value: Any, type_name=None) -> Any:
    """A value that can be fed back into set_usd_attribute as is. None when there is no value to feed.

    jsonify unpacks an asset path into {asset_path, resolved}, but sending that back
    is not accepted because it is not a string. Here only the path string is kept. Asset attributes
    have no schema default, so None comes back when there is no value (inputs:texture:file,
    inputs:shaping:ies:file - measured on 22.0.368). The empty path "" means the same (no file)
    and can be fed back as is, so it is substituted.
    """
    from pxr import Sdf

    if isinstance(value, Sdf.AssetPath):
        return value.path
    if value is None and type_name == Sdf.ValueTypeNames.Asset:
        return ""
    return jsonify(value)


def _rounded(vector) -> list[float]:
    # + 0.0 turns -0.0 into 0.0.
    return [round(float(c), POSITION_DIGITS) + 0.0 for c in vector]


def _api_names(api: str) -> list[str]:
    """Attribute names defined by the API schema. An empty list when there is no schema."""
    definition = api_definition(api)
    if definition is None:
        return []
    return [n for n in definition.GetPropertyNames() if definition.GetAttributeDefinition(n)]


def _api_values(prim, api: str, time) -> dict[str, Any]:
    """Values of the attributes one API schema defines. Schema defaults before it is applied."""
    definition = api_definition(api)
    values: dict[str, Any] = {}
    for name in _api_names(api):
        spec = definition.GetAttributeDefinition(name)
        attr = prim.GetAttribute(name)
        raw = attr.Get(time) if attr else spec.GetFallbackValue()
        value = settable(raw, spec.GetTypeName())
        if value is not None:
            values[name] = value
    return {"applied": prim.HasAPI(api), "attributes": values}


def light_section(prim, time) -> dict[str, Any]:
    """The `light` section prim_info attaches to a light prim.

    The keys of the values are USD names. attributes is every `inputs:*` except shaping/shadow, so
    only the shape attributes meaningful for each light kind (radius, width ...) come in by themselves.
    Attributes with no value to feed back are dropped - because they cannot be sent back as is.
    """
    from pxr import Gf, UsdGeom, UsdLux

    sections = {
        key: _api_values(prim, api, time) for key, api in LIGHT_API_SECTIONS
    }
    grouped = {name for _, api in LIGHT_API_SECTIONS for name in _api_names(api)}
    attributes: dict[str, Any] = {}
    for attr in prim.GetAttributes():
        name = attr.GetName()
        if not name.startswith("inputs:") or name in grouped:
            continue
        value = settable(attr.Get(time), attr.GetTypeName())
        if value is not None:
            attributes[name] = value

    light = UsdLux.LightAPI(prim)
    section: dict[str, Any] = {
        "light_type": light_kind(prim),
        "attributes": attributes,
        **sections,
        "light_link": collection_brief(light.GetLightLinkCollectionAPI()),
        "shadow_link": collection_brief(light.GetShadowLinkCollectionAPI()),
    }

    xformable = UsdGeom.Xformable(prim)
    if xformable:
        matrix = xformable.ComputeLocalToWorldTransform(time)
        # A light shines along local -Z. Scale may be mixed in, so normalize.
        section["world_position"] = _rounded(matrix.ExtractTranslation())
        section["world_direction"] = _rounded(
            matrix.TransformDir(Gf.Vec3d(0.0, 0.0, -1.0)).GetNormalized()
        )
    return section
