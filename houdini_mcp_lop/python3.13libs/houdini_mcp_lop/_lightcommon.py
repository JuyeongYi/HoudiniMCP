"""Shared light helpers (no tools; not in TOOL_MODULES).

lights(라이트 목록·만들기·링킹), lightrig(검증용 기본 조명), stage(prim_info 의
light 섹션)가 함께 쓴다. 모듈 하나가 깨져도 다른 쪽 툴은 등록되도록 툴 모듈끼리
서로 import 하지 않고 여기에 둔다.

라이트 속성의 이름은 USD 이름 그대로다(inputs:intensity, inputs:shaping:cone:angle ...).
별칭을 두지 않는다. 읽기(prim_info 의 light 섹션)와 쓰기(set_usd_attribute,
create_light 의 properties)가 같은 이름을 쓰므로 읽은 키를 그대로 다시 넣을 수 있다.
값을 고치는 전용 툴도 두지 않는다 - 라이트 속성도 USD 어트리뷰트라 set_usd_attribute
하나로 충분하고, 셰이핑·섀도 API 는 그 툴이 스키마 레지스트리로 찾아 적용한다.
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
"""라이트 종류 -> (LOP 노드 타입, lighttype 토큰). 실측으로 확인한 토큰이다.

돔은 `light::2.0` 의 lighttype 에 없고 전용 노드다. 22.0 의 `domelight::3.0` 은
`UsdLuxDomeLight_1` 프림을 만든다(새 돔 스키마). `point` 는 `treatAsPoint` 가 켜진
SphereLight 다.
"""

LIGHT_API_SECTIONS = (("shaping", "ShapingAPI"), ("shadow", "ShadowAPI"))
"""light 섹션에 따로 묶어 보여 줄 API 스키마 (섹션 키, 스키마 이름).

속성 이름은 스키마 레지스트리에서 얻는다(하드코딩하지 않는다). 렌더러는 API 가
적용돼 있어야 이 속성을 읽는다. 적용되지 않았으면 스키마 기본값을 보여 준다 -
set_usd_attribute 가 이 이름을 받으면 API 를 먼저 적용한다.
"""

POSITION_DIGITS = 6
"""light 섹션의 월드 위치·방향을 반올림할 자릿수. 1e-17 같은 잡음을 걷어 낸다."""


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


def collection_brief(collection) -> dict[str, Any]:
    """라이트·섀도 링킹 콜렉션 하나. set_light_link 의 결과와 light 섹션이 같이 쓴다."""
    include_root = collection.GetIncludeRootAttr().Get()
    return {
        "include_root": bool(include_root) if include_root is not None else None,
        "includes": [str(p) for p in collection.GetIncludesRel().GetTargets()],
        "excludes": [str(p) for p in collection.GetExcludesRel().GetTargets()],
    }


def light_kind(prim) -> str:
    """create_light 의 light_type 어휘로. 맞는 것이 없으면 프림 타입 이름."""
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
    """set_usd_attribute 에 그대로 다시 넣을 수 있는 값. 넣을 값이 없으면 None.

    jsonify 는 에셋 경로를 {asset_path, resolved} 로 풀지만, 그대로 돌려보내면
    문자열이 아니라서 받지 못한다. 여기서는 경로 문자열만 남긴다. 에셋 속성은
    스키마 기본값이 없어 값이 없으면 None 이 온다(inputs:texture:file,
    inputs:shaping:ies:file - 22.0.368 실측). 빈 경로 ""가 같은 뜻(파일 없음)이고
    그대로 다시 넣을 수 있으므로 그것으로 바꾼다.
    """
    from pxr import Sdf

    if isinstance(value, Sdf.AssetPath):
        return value.path
    if value is None and type_name == Sdf.ValueTypeNames.Asset:
        return ""
    return jsonify(value)


def _rounded(vector) -> list[float]:
    # + 0.0 은 -0.0 을 0.0 으로 바꾼다.
    return [round(float(c), POSITION_DIGITS) + 0.0 for c in vector]


def _api_names(api: str) -> list[str]:
    """API 스키마가 정의하는 속성 이름. 스키마가 없으면 빈 목록."""
    definition = api_definition(api)
    if definition is None:
        return []
    return [n for n in definition.GetPropertyNames() if definition.GetAttributeDefinition(n)]


def _api_values(prim, api: str, time) -> dict[str, Any]:
    """API 스키마 하나가 정의하는 속성의 값. 적용 전이면 스키마 기본값."""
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
    """prim_info 가 라이트 프림에 붙이는 `light` 섹션.

    값의 키는 USD 이름이다. attributes 는 셰이핑·섀도를 뺀 `inputs:*` 전부라서
    라이트 종류마다 의미 있는 모양 속성(radius, width ...)만 저절로 들어온다.
    넣을 값이 없는 속성은 뺀다 - 그대로 돌려보낼 수 없기 때문이다.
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
        # 라이트는 로컬 -Z 로 비춘다. 스케일이 섞여 있을 수 있어 정규화한다.
        section["world_position"] = _rounded(matrix.ExtractTranslation())
        section["world_direction"] = _rounded(
            matrix.TransformDir(Gf.Vec3d(0.0, 0.0, -1.0)).GetNormalized()
        )
    return section
