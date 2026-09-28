"""USD 스키마 조회 - 프림 타입과 API 스키마, 그리고 그것이 정의하는 속성.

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
    """USD 프림 타입·API 스키마 목록과, 스키마 하나가 정의하는 속성(이름·타입·기본값).

    `name` 을 주지 않으면 목록이다 - `query` 로 이름을 거른다(예: "Light",
    "Camera", "Shaping"). `name` 을 주면 그 스키마의 속성 전부를 준다. 각 속성에
    USD 타입(set_usd_attribute 의 type_name 에 그대로 넣는다)과 LOP 파라미터
    이름(`lop_parm`, `hou.text.encode` 로 인코딩한 것)이 붙는다.

    스키마 이름(SphereLight)과 TfType 이름(UsdLuxSphereLight) 둘 다 받는다. 프림
    패턴에는 `%type:<type_name>` 으로 쓴다.

    Args:
        name: 자세히 볼 스키마. 예: "SphereLight", "UsdGeomCamera", "ShapingAPI".
            생략하면 목록을 준다.
        query: 목록에서 이름에 이 글자가 든 것만(대소문자 무시). name 이 있으면
            쓰지 않는다.
        kind: 목록 거르기. "all", "typed"(프림 타입), "api"(API 스키마).
        property_query: name 을 줄 때, 속성 이름에 이 글자가 든 것만.
            예: "shadow", "intensity".
        limit: 돌려줄 스키마 수 또는 속성 수 상한.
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
            f"그런 USD 스키마가 없습니다: {name!r}. 가까운 것: "
            f"{', '.join(close_schema_names(name)) or '(없음)'}. "
            f"usd_schema_info(query=...) 로 목록을 먼저 보세요."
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
            "추상 타입이거나 적용하지 않는 API 라 속성 정의가 없습니다. "
            "아래 구체 타입 중 하나를 name 으로 주세요."
        )
        result["concrete_derived"] = derived[:limit]
        return result

    result["documentation"] = first_sentence(definition.GetDocumentation(), 400)
    result["builtin_api_schemas"] = list(definition.GetAppliedAPISchemas())
    if entry["multiple_apply"]:
        result["note"] = (
            "여러 번 적용하는 API 입니다. 속성 이름의 __INSTANCE_NAME__ 자리에 "
            "인스턴스 이름이 들어갑니다(예: collection:lightLink:includes)."
        )

    names = list(definition.GetPropertyNames())
    if property_query:
        needle = property_query.lower()
        names = [n for n in names if needle in n.lower()]
    result["property_count"] = len(names)
    result["truncated"] = len(names) > limit
    result["properties"] = [_property(definition, n) for n in names[:limit]]
    return result
