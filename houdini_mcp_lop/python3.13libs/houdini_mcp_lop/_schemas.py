"""USD schema registry helpers (no tools; not in TOOL_MODULES).

`Usd.SchemaRegistry` 에서 스키마 목록·정의·속성 타입을 꺼낸다. schema 모듈의
usd_schema_info, 새 어트리뷰트의 타입과 적용할 API 스키마를 정해야 하는 attrs 의
set_usd_attribute, prim_info 의 light 섹션(_lightcommon)이 함께 쓴다.

실측(22.0.368, OpenUSD 0.26):

- 스키마 목록은 `Tf.Type.FindByName("UsdSchemaBase").GetAllDerivedTypes()` 에서
  `GetSchemaTypeName` 이 빈 문자열이 아닌 것. 160 여 개.
- 스키마 이름(`SphereLight`)과 TfType 이름(`UsdLuxSphereLight`)이 다르다. 프림
  패턴 `%type:` 과 prune 의 primtype 메뉴는 TfType 이름을 쓴다. 둘 다 받는다.
- 속성 정의는 `PrimDefinition.GetAttributeDefinition(name)` 이
  `GetTypeName / GetFallbackValue / GetVariability / GetDocumentation` 을 준다.
- `Sdf.ValueTypeNames.GetAll()` 은 없다. 모듈 속성을 훑어 모은다.
- `inputs:shaping:*` 는 ShapingAPI, `inputs:shadow:*` 는 ShadowAPI 하나만 정의한다.
  `inputs:intensity` 처럼 LightAPI·MeshLightAPI·VolumeLightAPI 가 함께 정의하는
  이름도 있다. `prim.CanApplyAPI("ShapingAPI")` 는 스키마 이름 문자열을 받는다.
"""

from __future__ import annotations

import difflib
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=1)
def all_schemas() -> tuple[dict[str, Any], ...]:
    """등록된 스키마 전부. {name, type_name, kind, concrete, applied_api, multiple_apply}."""
    from pxr import Tf, Usd

    registry = Usd.SchemaRegistry()
    entries = []
    for tf_type in Tf.Type.FindByName("UsdSchemaBase").GetAllDerivedTypes():
        name = Usd.SchemaRegistry.GetSchemaTypeName(tf_type)
        if not name:
            continue
        entries.append(
            {
                "name": str(name),
                "type_name": tf_type.typeName,
                "kind": str(Usd.SchemaRegistry.GetSchemaKind(tf_type)).rsplit(".", 1)[-1],
                "concrete": registry.IsConcrete(tf_type),
                "applied_api": registry.IsAppliedAPISchema(tf_type),
                "multiple_apply": registry.IsMultipleApplyAPISchema(tf_type),
            }
        )
    entries.sort(key=lambda e: e["name"])
    return tuple(entries)


def find_schema(name: str) -> dict[str, Any] | None:
    """스키마 이름이나 TfType 이름으로 찾는다. 대소문자는 무시하고 한 번 더 본다."""
    for entry in all_schemas():
        if name in (entry["name"], entry["type_name"]):
            return entry
    lowered = name.lower()
    for entry in all_schemas():
        if lowered in (entry["name"].lower(), entry["type_name"].lower()):
            return entry
    return None


def close_schema_names(name: str, n: int = 8) -> list[str]:
    """없는 이름을 받았을 때 줄 후보."""
    names = [e["name"] for e in all_schemas()] + [e["type_name"] for e in all_schemas()]
    return difflib.get_close_matches(name, names, n=n, cutoff=0.4)


def prim_definition(entry: dict[str, Any]):
    """스키마의 PrimDefinition. 추상 타입이나 비적용 API 는 None."""
    from pxr import Usd

    registry = Usd.SchemaRegistry()
    if entry["concrete"]:
        return registry.FindConcretePrimDefinition(entry["name"])
    if entry["applied_api"]:
        return registry.FindAppliedAPIPrimDefinition(entry["name"])
    return None


def api_attribute(name: str) -> list[dict[str, str]]:
    """이 어트리뷰트 이름을 정의하는 단일 적용 API 스키마들과 그 타입.

    프림에 아직 적용되지 않은 API 의 속성(예: 라이트에 ShapingAPI 가 없을 때
    `inputs:shaping:cone:angle`)의 타입을 추정할 때 쓴다.
    """
    found = []
    for entry in all_schemas():
        if not entry["applied_api"] or entry["multiple_apply"]:
            continue
        definition = prim_definition(entry)
        if definition is None:
            continue
        attr = definition.GetAttributeDefinition(name)
        if attr:
            found.append({"api": entry["name"], "type": str(attr.GetTypeName())})
    return found


def typed_owners(name: str) -> list[str]:
    """이 어트리뷰트 이름을 정의하는 구체 프림 타입 이름들.

    프림 자신의 타입이 정의하지 않는 이름(예: DistantLight 에 `inputs:radius`)을
    받았을 때, 그 이름이 어느 타입의 것인지 실패 메시지로 알려 주는 데 쓴다.
    """
    owners = []
    for entry in all_schemas():
        if not entry["concrete"]:
            continue
        definition = prim_definition(entry)
        if definition is not None and definition.GetAttributeDefinition(name):
            owners.append(entry["name"])
    return owners


def api_definition(name: str):
    """적용 API 스키마의 PrimDefinition. 없으면 None."""
    from pxr import Usd

    return Usd.SchemaRegistry().FindAppliedAPIPrimDefinition(name)


@lru_cache(maxsize=1)
def value_type_names() -> tuple[str, ...]:
    """Sdf 값 타입 이름 전부(double, float3, token, float3[] ...)."""
    from pxr import Sdf

    names = set()
    for attr in dir(Sdf.ValueTypeNames):
        value = getattr(Sdf.ValueTypeNames, attr)
        if isinstance(value, Sdf.ValueTypeName):
            names.add(str(value))
    return tuple(sorted(names))


def close_type_names(name: str, n: int = 6) -> list[str]:
    return difflib.get_close_matches(name, value_type_names(), n=n, cutoff=0.4)


def first_sentence(text: str, limit: int = 160) -> str:
    """문서 문자열의 첫 문장. 스키마 문서는 길어서 목록에 통째로 싣지 않는다."""
    text = " ".join((text or "").split())
    cut = text.find(". ")
    if 0 < cut < limit:
        return text[: cut + 1]
    return text[:limit] + ("..." if len(text) > limit else "")
