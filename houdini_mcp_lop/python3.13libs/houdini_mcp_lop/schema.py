"""USD schema lookup: prim types and API schemas, and the properties they define.

스테이지를 보지 않는다. 설치본의 `Usd.SchemaRegistry` 를 본다. 그래서 스테이지에
아직 없는 타입(만들려는 라이트, 적용하려는 API)의 속성 이름·타입·기본값을 미리
알 수 있다. set_usd_attribute 에 넣을 type_name 과, LOP 파라미터 이름(punycode
인코딩)도 여기서 얻는다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

from ._schemas import all_schemas, close_schema_names, find_schema, first_sentence, prim_definition
from .usdcommon import jsonify

SchemaKind = Literal["all", "typed", "api"]
"""목록을 거르는 기준. typed 는 프림 타입(구체·추상), api 는 API 스키마."""

MAX_SCHEMAS = 200
MAX_PROPERTIES = 200


def _matches(entry: dict[str, Any], kind: SchemaKind) -> bool:
    is_api = entry["name"].endswith("API") or entry["applied_api"]
    if kind == "typed":
        return not is_api
    if kind == "api":
        return is_api
    return True


def _property(definition, name: str) -> dict[str, Any]:
    """속성 하나 - 이름, 타입, 기본값, 문서 첫 문장, LOP 파라미터 이름."""
    attr = definition.GetAttributeDefinition(name)
    if attr:
        return {
            "name": name,
            "kind": "attribute",
            "type": str(attr.GetTypeName()),
            "fallback": jsonify(attr.GetFallbackValue()),
            "variability": str(attr.GetVariability()).rsplit("Variability", 1)[-1].lower(),
            "doc": first_sentence(attr.GetDocumentation()),
            "lop_parm": hou.text.encode(name),
        }
    rel = definition.GetRelationshipDefinition(name)
    return {
        "name": name,
        "kind": "relationship",
        "doc": first_sentence(rel.GetDocumentation()) if rel else "",
    }


@tool()
def usd_schema_info(
    name: str | None = None,
    query: str | None = None,
    kind: SchemaKind = "all",
    property_query: str | None = None,
    limit: int = MAX_PROPERTIES,
) -> dict[str, Any]:
    """List USD prim types / API schemas, or show the properties (name, type, default) one schema defines.

    Without `name`, returns a list filtered by `query` (e.g. "Light", "Camera",
    "Shaping"). With `name`, returns all properties of that schema. Each property has
    its USD type (pass it as type_name to set_usd_attribute) and its LOP parameter name
    (`lop_parm`, encoded with `hou.text.encode`).

    Accepts both schema names (SphereLight) and TfType names (UsdLuxSphereLight). In
    prim patterns use `%type:<type_name>`.

    Args:
        name: Schema to inspect, e.g. "SphereLight", "UsdGeomCamera", "ShapingAPI".
            Omit to get the list.
        query: List only names containing this text (case-insensitive). Ignored when
            name is given.
        kind: List filter: "all", "typed" (prim types) or "api" (API schemas).
        property_query: With name, only properties whose name contains this text,
            e.g. "shadow", "intensity".
        limit: Maximum number of schemas or properties returned.
    """
    if not name:
        needle = (query or "").lower()
        rows = [
            {
                "name": e["name"],
                "type_name": e["type_name"],
                "kind": e["kind"],
            }
            for e in all_schemas()
            if _matches(e, kind)
            and (not needle or needle in e["name"].lower() or needle in e["type_name"].lower())
        ]
        return {
            "query": query,
            "kind": kind,
            "count": min(len(rows), limit),
            "total_matched": len(rows),
            "truncated": len(rows) > limit,
            "schemas": rows[:limit],
        }

    entry = find_schema(name)
    if entry is None:
        raise ValueError(
            f"No such USD schema: {name!r}. Closest: "
            f"{', '.join(close_schema_names(name)) or '(none)'}. "
            f"List schemas first with usd_schema_info(query=...)."
        )

    result: dict[str, Any] = {
        "name": entry["name"],
        "type_name": entry["type_name"],
        "kind": entry["kind"],
        "prim_pattern": None if entry["applied_api"] else f"%type:{entry['type_name']}",
    }

    definition = prim_definition(entry)
    if definition is None:
        # 추상 타입(Gprim, BoundableLightBase)이나 비적용 API. 속성 정의가 없으니
        # 그것을 상속하는 구체 타입을 알려 준다.
        from pxr import Tf

        derived = sorted(
            e["name"]
            for e in all_schemas()
            if e["concrete"]
            and Tf.Type.FindByName(e["type_name"]).IsA(Tf.Type.FindByName(entry["type_name"]))
        )
        result["note"] = (
            "This is an abstract type or a non-applied API, so it has no property "
            "definitions. Pass one of the concrete types below as name."
        )
        result["concrete_derived"] = derived[:limit]
        return result

    result["documentation"] = first_sentence(definition.GetDocumentation(), 400)
    result["builtin_api_schemas"] = list(definition.GetAppliedAPISchemas())
    if entry["multiple_apply"]:
        result["note"] = (
            "This is a multiple-apply API. The instance name replaces __INSTANCE_NAME__ "
            "in property names (e.g. collection:lightLink:includes)."
        )

    names = list(definition.GetPropertyNames())
    if property_query:
        needle = property_query.lower()
        names = [n for n in names if needle in n.lower()]
    result["property_count"] = len(names)
    result["truncated"] = len(names) > limit
    result["properties"] = [_property(definition, n) for n in names[:limit]]
    return result
