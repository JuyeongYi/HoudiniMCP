"""VEX 언어 자체의 레퍼런스 - 컨텍스트, 전역 변수, 함수 시그니처.

시그니처는 전부 `vcc` 에서 받아온다. 문서를 긁거나 헤더를 파싱하지 않는다.
vcc 의 `--list-context-json` 이 컨텍스트별로 전역 변수와 함수 시그니처를
통째로 준다(실측: sop 컨텍스트에 함수 1,036개). 다만 vcc 는 인자 **이름**도
한 줄 **요약**도 주지 않는다 - `args` 는 `"const float"` 처럼 타입뿐이다.
그래서 목적으로 찾는 검색과 사람이 읽을 요약은 설치본 도움말 zip 에서
가져온다(`helpdocs` 모듈).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from . import compiler, helpdocs

CONTEXT_ALIASES = {"displacement": "displace"}
"""hou 쪽 이름과 vcc 쪽 이름이 다른 것. 나머지는 소문자로 맞추면 같다(실측)."""

MAX_MATCHES = 40
MAX_SIGNATURES = 24
MAX_SEARCH = 20


def _vcc_name(context: hou.VexContext) -> str:
    name = (context.name() or "").lower()
    return CONTEXT_ALIASES.get(name, name)


def _signature(function: str, entry: dict[str, Any]) -> str:
    """`float noise(const float, const float)` 형태로 한 줄."""
    args = ", ".join(entry.get("args") or [])
    text = f"{entry.get('return', 'void')} {function}({args})"
    if entry.get("variadic"):
        text += "  …"
    return text


def _doc_brief(doc: helpdocs.FunctionDoc) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": doc.name}
    if doc.summary:
        entry["summary"] = doc.summary
    if doc.group:
        entry["group"] = doc.group
    return entry


@tool()
def list_vex_contexts(context: str | None = None) -> dict[str, Any]:
    """VEX 컨텍스트 목록. 하나를 지정하면 그 컨텍스트의 전역 변수까지 준다.

    컨텍스트는 VEX 코드가 어디서 도는지다. wrangle 스니펫은 전부 cvex 고,
    셰이더는 surface/displace 같은 것들이다. 전역 변수는 그 컨텍스트가 코드에
    그냥 넣어 주는 값이라 선언 없이 쓴다.

    Args:
        context: 전역 변수를 볼 컨텍스트. 예: sop, cvex, surface.
            생략하면 목록만 준다.
    """
    known = compiler.contexts()
    by_vcc_name = {_vcc_name(c): c for c in hou.vexContexts()}

    entries = []
    for name in known:
        houdini = by_vcc_name.get(name)
        category = houdini.nodeTypeCategory() if houdini is not None else None
        entries.append(
            {
                "name": name,
                "label": houdini.name() if houdini is not None else None,
                "node_type_category": category.name() if category else None,
            }
        )

    result: dict[str, Any] = {"contexts": entries, "count": len(entries)}
    if context is None:
        result["hint"] = (
            "wrangle 스니펫을 검증할 때는 context 를 건드리지 않습니다 - 전부 "
            "cvex 입니다."
        )
        return result

    info = compiler.context_info(context)
    globals_ = info.get("globals") or {}
    result["context"] = context
    result["globals"] = [
        {
            "name": name,
            "type": spec.get("type"),
            "read": spec.get("read", False),
            "write": spec.get("write", False),
        }
        for name, spec in sorted(globals_.items())
    ]
    result["function_count"] = len(info.get("functions") or {})
    return result


@tool()
def vex_function_info(
    name: str | None = None,
    query: str | None = None,
    context: str | None = None,
    offset: int = 0,
) -> dict[str, Any]:
    """VEX 함수를 찾는다. 이름을 알면 name, 목적만 알면 query 로 찾는다.

    이름을 알면(정확하지 않아도 된다) 인자를 몇 개 받는지, 어떤 타입으로
    오버로드돼 있는지 확인하고 나서 코드를 쓴다. 추측해서 쓰고 컴파일 에러를
    보는 것보다 빠르다. 이름을 정확히 맞히면 vcc 의 타입 시그니처(정확하지만
    인자 이름이 없다)와 설치본 도움말의 요약·이름 있는 사용례(`named_usages`,
    vcc 가 안 주는 정보)를 함께 준다.

    이름을 모르고 목적만 안다면 query 를 준다 - 설치본 함수 도움말(요약·태그·
    그룹·인자 이름)을 뒤진다. 이름 자체가 걸리는 것을 먼저, 그다음 낱말이
    전부 걸리는 것을, 그다음 일부만 걸리는 것을 준다(순서·구문은 안 본다).
    정확한 시그니처가 필요하면 찾은 이름으로 다시 name 을 줘서 부른다.
    (2026-09 정리: 이전엔 이 둘이 `vex_function_info`/`search_vex_functions`
    로 나뉜 툴이었다. `expression_function_info` 와 같은 모양으로 하나로
    합쳤다.)

    Args:
        name: 함수 이름. 일부만 줘도 된다. query 대신 준다. 예: "noise", "pcopen", "prim"
        query: 목적으로 찾을 때. name 대신 준다. 영어 낱말이 가장 잘 걸린다 -
            도움말이 영어다. 예: "point cloud", "ray intersect", "curl noise".
        context: name 조회에서는 어느 컨텍스트에서 쓸 수 있는지 볼지 - 생략하면
            "cvex"(wrangle 스니펫은 전부 이것). 셰이더 소스를 볼 때만 "surface"
            등으로 바꾼다. query 검색에서는 그 컨텍스트에서 실제로 쓸 수 있는
            함수만 남긴다 - 생략하면 모든 컨텍스트에서 찾는다(wrangle 은 전부
            cvex 이므로 보통 생략해도 된다).
        offset: query 로 찾을 때 결과가 많으면 이어서 볼 시작 위치.
    """
    if not (name and name.strip()) and not (query and query.strip()):
        raise ValueError(
            "name 이나 query 중 하나는 주어야 합니다. 정확한(또는 일부) 이름을 알면 "
            "name, 목적만 안다면 query 를 쓰세요."
        )
    if offset < 0:
        raise ValueError(f"offset 은 0 이상이어야 합니다: {offset}")

    docs = helpdocs.vex_docs()

    if name and name.strip():
        vcc_context = context or "cvex"
        info = compiler.context_info(vcc_context)
        functions = info.get("functions") or {}
        needle = name.strip()

        entries = functions.get(needle)
        if entries is not None:
            signatures = [_signature(needle, entry) for entry in entries[:MAX_SIGNATURES]]
            result: dict[str, Any] = {
                "name": needle,
                "context": vcc_context,
                "signature_count": len(entries),
                "signatures": signatures,
                "truncated": len(entries) > MAX_SIGNATURES,
                "docs": f"https://www.sidefx.com/docs/houdini/vex/functions/{needle}.html",
            }
            doc = docs.get(needle)
            if doc is not None:
                if doc.summary:
                    result["summary"] = doc.summary
                if doc.usages:
                    result["named_usages"] = list(doc.usages)
                if doc.tags:
                    result["tags"] = list(doc.tags)
            return result

        lowered = needle.lower()
        matches = sorted(n for n in functions if lowered in n.lower())
        if not matches:
            globals_ = info.get("globals") or {}
            if needle in globals_:
                spec = globals_[needle]
                return {
                    "name": needle,
                    "context": vcc_context,
                    "kind": "global",
                    "type": spec.get("type"),
                    "read": spec.get("read", False),
                    "write": spec.get("write", False),
                    "note": (
                        f"{needle} 은 함수가 아니라 {vcc_context} 컨텍스트의 전역 변수입니다. "
                        f"선언 없이 그대로 씁니다."
                    ),
                }
            raise ValueError(
                f"{vcc_context} 컨텍스트에 {needle!r} 이 들어간 VEX 함수가 없습니다. "
                f"이름을 아는데 철자가 다를 수 있으면 list_vex_contexts 로 컨텍스트를 "
                f"확인하고, 목적만 안다면 vex_function_info(query=...) 로 찾아 보세요."
            )

        trimmed = matches[:MAX_MATCHES]
        return {
            "query": needle,
            "context": vcc_context,
            "exact_match": False,
            "match_count": len(matches),
            "matches": [_doc_brief(docs[n]) if n in docs else {"name": n} for n in trimmed],
            "truncated": len(matches) > MAX_MATCHES,
            "hint": "이름을 정확히 주면 시그니처를 돌려줍니다.",
        }

    assert query is not None
    if not docs:
        raise RuntimeError(
            "VEX 함수 도움말을 읽지 못했습니다. $HFS/houdini/help/vex.zip 이 "
            "설치본에 있는지 확인하세요."
        )

    matches = helpdocs.search(docs, query)
    if context is not None:
        allowed = set((compiler.context_info(context).get("functions") or {}).keys())
        matches = [doc for doc in matches if doc.name in allowed]

    total = len(matches)
    page = matches[offset : offset + MAX_SEARCH]
    return {
        "query": query,
        "context": context,
        "total": total,
        "offset": offset,
        "results": [_doc_brief(doc) for doc in page],
        "has_more": offset + len(page) < total,
        "hint": "이름을 찾았으면 vex_function_info(name=...) 로 정확한 시그니처를 보세요.",
    }


@tool()
def expression_function_info(
    name: str | None = None, query: str | None = None, offset: int = 0
) -> dict[str, Any]:
    """HScript 식 함수를 찾는다. set_expression 등 파라미터 식에서 쓰는 함수다.

    VEX 함수와는 다른 별도 함수 집합이다 - `ch()`, `centroid()`, `clamp()`
    처럼 파라미터의 식(HScript expression) 안에서만 쓰인다. wrangle 코드
    안의 `ch()` 는 이것과 별개다(VEX 의 채널 참조 함수이고, vex_function_info
    로 찾는다).

    name 을 정확히 알면 그 함수의 사용법을 주고, 모르면 비슷한 이름을 찾아
    준다. query 를 주면 이름 대신 목적으로 찾는다.

    Args:
        name: 정확한(또는 부분) 함수 이름. 예: "ch", "centroid", "clamp".
        query: 목적으로 찾을 때. name 대신 준다. 예: "distance", "random".
        offset: query 로 찾을 때 결과가 많으면 이어서 볼 시작 위치.
    """
    if not (name and name.strip()) and not (query and query.strip()):
        raise ValueError(
            "name 이나 query 중 하나는 주어야 합니다. 정확한 이름을 알면 name, "
            "목적만 안다면 query 를 쓰세요."
        )
    if offset < 0:
        raise ValueError(f"offset 은 0 이상이어야 합니다: {offset}")

    docs = helpdocs.expression_docs()
    if not docs:
        raise RuntimeError(
            "HScript 식 함수 도움말을 읽지 못했습니다. "
            "$HFS/houdini/help/expressions.zip 이 설치본에 있는지 확인하세요."
        )

    if name and name.strip():
        needle = name.strip()
        doc = docs.get(needle)
        if doc is not None:
            return {
                "name": doc.name,
                "summary": doc.summary,
                "group": doc.group,
                "usages": list(doc.usages),
                "docs": f"https://www.sidefx.com/docs/houdini/expressions/{doc.name}.html",
            }
        matches = helpdocs.search(docs, needle)
        if not matches:
            raise ValueError(
                f"그런 HScript 식 함수가 없습니다: {needle!r}. query 로 목적을 "
                f"찾아 보세요."
            )
        trimmed = matches[:MAX_MATCHES]
        return {
            "query": needle,
            "exact_match": False,
            "match_count": len(matches),
            "matches": [_doc_brief(doc) for doc in trimmed],
            "truncated": len(matches) > MAX_MATCHES,
            "hint": "이름을 정확히 주면 사용법을 돌려줍니다.",
        }

    assert query is not None
    matches = helpdocs.search(docs, query)
    total = len(matches)
    page = matches[offset : offset + MAX_SEARCH]
    return {
        "query": query,
        "total": total,
        "offset": offset,
        "results": [_doc_brief(doc) for doc in page],
        "has_more": offset + len(page) < total,
    }
