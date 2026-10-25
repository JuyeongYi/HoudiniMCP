"""USD schema registry helpers (no tools; not in TOOL_MODULES).

Pulls the schema list, definitions and attribute types out of `Usd.SchemaRegistry`. Used together by
usd_schema_info in the schema module, set_usd_attribute in attrs (which must decide the type of a new attribute and the API schema to apply),
and the light section of prim_info (_lightcommon).

Measurements (22.0.368, OpenUSD 0.26):

- The schema list is the types from `Tf.Type.FindByName("UsdSchemaBase").GetAllDerivedTypes()`
  whose `GetSchemaTypeName` is not an empty string. About 160 of them.
- The schema name (`SphereLight`) and the TfType name (`UsdLuxSphereLight`) differ. The prim
  pattern `%type:` and the primtype menu of prune use the TfType name. Both are accepted.
- Attribute definitions: `PrimDefinition.GetAttributeDefinition(name)` gives
  `GetTypeName / GetFallbackValue / GetVariability / GetDocumentation`.
- `Sdf.ValueTypeNames.GetAll()` does not exist. Scan the module attributes and collect them.
- `inputs:shaping:*` is defined only by ShapingAPI and `inputs:shadow:*` only by ShadowAPI.
  Some names, like `inputs:intensity`, are defined jointly by LightAPI, MeshLightAPI and VolumeLightAPI.
  `prim.CanApplyAPI("ShapingAPI")` takes the schema name string.
"""

from __future__ import annotations

import difflib
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=1)
def all_schemas() -> tuple[dict[str, Any], ...]:
    """Every registered schema. {name, type_name, kind, concrete, applied_api, multiple_apply}."""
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
    """Find by schema name or TfType name. Ignoring case, look once more."""
    for entry in all_schemas():
        if name in (entry["name"], entry["type_name"]):
            return entry
    lowered = name.lower()
    for entry in all_schemas():
        if lowered in (entry["name"].lower(), entry["type_name"].lower()):
            return entry
    return None


def close_schema_names(name: str, n: int = 8) -> list[str]:
    """Candidates to give when an unknown name is received."""
    names = [e["name"] for e in all_schemas()] + [e["type_name"] for e in all_schemas()]
    return difflib.get_close_matches(name, names, n=n, cutoff=0.4)


def prim_definition(entry: dict[str, Any]):
    """The schema's PrimDefinition. None for abstract types or non-applied APIs."""
    from pxr import Usd

    registry = Usd.SchemaRegistry()
    if entry["concrete"]:
        return registry.FindConcretePrimDefinition(entry["name"])
    if entry["applied_api"]:
        return registry.FindAppliedAPIPrimDefinition(entry["name"])
    return None


def api_attribute(name: str) -> list[dict[str, str]]:
    """The single-apply API schemas that define this attribute name, and their types.

    Used to guess the type of an attribute of an API not yet applied to the prim (e.g. when a light lacks ShapingAPI,
    `inputs:shaping:cone:angle`).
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
    """The concrete prim type names that define this attribute name.

    When a name the prim's own type does not define is received (e.g. `inputs:radius` on a DistantLight),
    used to tell, in the failure message, which types the name belongs to.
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
    """The PrimDefinition of an applied API schema. None if there is none."""
    from pxr import Usd

    return Usd.SchemaRegistry().FindAppliedAPIPrimDefinition(name)


@lru_cache(maxsize=1)
def value_type_names() -> tuple[str, ...]:
    """Every Sdf value type name (double, float3, token, float3[] ...)."""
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
    """The first sentence of a doc string. Schema docs are long, so they are not put whole in the list."""
    text = " ".join((text or "").split())
    cut = text.find(". ")
    if 0 < cut < limit:
        return text[: cut + 1]
    return text[:limit] + ("..." if len(text) > limit else "")
