"""Shared light helpers (no tools; not in TOOL_MODULES).

lights(라이트 하나씩 만들고 고치기)와 lightrig(검증용 기본 조명)가 함께 쓴다.
모듈 하나가 깨져도 다른 쪽 툴은 등록되도록 툴 모듈끼리 서로 import 하지 않고
여기에 둔다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from .usdcommon import jsonify, set_usd_parm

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
"""라이트 종류 -> (LOP 노드 타입, lighttype 토큰). 실측으로 확인한 토큰이다.

돔은 `light::2.0` 의 lighttype 에 없고 전용 노드다. 22.0 의 `domelight::3.0` 은
`UsdLuxDomeLight_1` 프림을 만든다(새 돔 스키마).
"""

LIGHT_PROPERTIES: dict[str, tuple[str, str, str | None]] = {
    "intensity": ("inputs:intensity", "float", None),
    "exposure": ("inputs:exposure", "float", None),
    "color": ("inputs:color", "color3f", None),
    "diffuse": ("inputs:diffuse", "float", None),
    "specular": ("inputs:specular", "float", None),
    "normalize": ("inputs:normalize", "bool", None),
    "color_temperature": ("inputs:colorTemperature", "float", None),
    "enable_color_temperature": ("inputs:enableColorTemperature", "bool", None),
    "radius": ("inputs:radius", "float", None),
    "width": ("inputs:width", "float", None),
    "height": ("inputs:height", "float", None),
    "length": ("inputs:length", "float", None),
    "angle": ("inputs:angle", "float", None),
    "texture": ("inputs:texture:file", "asset", None),
    "cone_angle": ("inputs:shaping:cone:angle", "float", "ShapingAPI"),
    "cone_softness": ("inputs:shaping:cone:softness", "float", "ShapingAPI"),
    "focus": ("inputs:shaping:focus", "float", "ShapingAPI"),
    "focus_tint": ("inputs:shaping:focusTint", "color3f", "ShapingAPI"),
    "ies_file": ("inputs:shaping:ies:file", "asset", "ShapingAPI"),
    "ies_normalize": ("inputs:shaping:ies:normalize", "bool", "ShapingAPI"),
    "ies_angle_scale": ("inputs:shaping:ies:angleScale", "float", "ShapingAPI"),
    "shadow_enable": ("inputs:shadow:enable", "bool", "ShadowAPI"),
    "shadow_color": ("inputs:shadow:color", "color3f", "ShadowAPI"),
    "shadow_distance": ("inputs:shadow:distance", "float", "ShadowAPI"),
    "shadow_falloff": ("inputs:shadow:falloff", "float", "ShadowAPI"),
    "shadow_falloff_gamma": ("inputs:shadow:falloffGamma", "float", "ShadowAPI"),
}
"""별칭 -> (USD 속성 이름, USD 타입, 먼저 적용해야 할 API 스키마).

읽기(light_info)와 쓰기(create_light / set_light)가 **같은 별칭**을 쓴다.
별칭 대신 `inputs:*` USD 이름을 그대로 줘도 된다 - 그때 타입은 프림이나 API
스키마 정의에서 얻는다. 셰이핑·섀도는 API 가 붙어 있어야 렌더러가 읽으므로
set_light 는 필요하면 API 까지 적용한다.
"""

SHAPING_ALIASES = ("cone_angle", "cone_softness", "focus", "ies_file")
SHADOW_ALIASES = ("shadow_enable", "shadow_color", "shadow_distance")

SHAPE_PROPERTIES: dict[str, set[str]] = {
    "SphereLight": {"radius"},
    "DiskLight": {"radius"},
    "RectLight": {"width", "height", "texture"},
    "CylinderLight": {"radius", "length"},
    "DistantLight": {"angle"},
    "DomeLight": {"texture"},
    "DomeLight_1": {"texture"},
}
"""프림 타입별로 의미가 있는 모양 속성. 나머지는 공통(intensity 등)이다."""


def light_brief(prim) -> dict[str, Any]:
    """라이트 프림 하나를 요약한다."""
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


def property_usd_name(key: str) -> str:
    """별칭이면 USD 이름으로. `inputs:` 로 시작하면 그대로."""
    if key in LIGHT_PROPERTIES:
        return LIGHT_PROPERTIES[key][0]
    if key.startswith("inputs:"):
        return key
    raise ValueError(
        f"Unknown light property: {key!r}. Use an alias "
        f"({', '.join(sorted(LIGHT_PROPERTIES))}) or a USD name starting with 'inputs:'. "
        f"Look up per-light-type properties with usd_schema_info(name=\"SphereLight\")."
    )


def set_light_parms(node: hou.Node, properties: dict[str, Any]) -> list[dict[str, Any]]:
    """라이트 LOP 노드에 속성을 파라미터로 건다. `_control` 도 set 으로 올린다."""
    return [
        set_usd_parm(node, property_usd_name(key), value)
        for key, value in properties.items()
    ]
