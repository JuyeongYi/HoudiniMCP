"""VEX/HScript language reference: contexts, globals, function signatures and docs.

All signatures are taken from `vcc`. Documentation is not scraped and headers are not parsed.
vcc's `--list-context-json` gives the global variables and function signatures of each
context in one go (measured: 1,036 functions in the sop context). However, vcc gives neither
argument **names** nor a one-line **summary** - `args` is only types like `"const float"`.
So searching by purpose and the human-readable summaries come from the installed help zips
(the `helpdocs` module).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from . import compiler, helpdocs

CONTEXT_ALIASES = {"displacement": "displace"}
"""Names that differ between the hou side and the vcc side. The rest match once lowercased (measured)."""

MAX_MATCHES = 40
MAX_SIGNATURES = 24
MAX_SEARCH = 20


def _vcc_name(context: hou.VexContext) -> str:
    name = (context.name() or "").lower()
    return CONTEXT_ALIASES.get(name, name)


def _signature(function: str, entry: dict[str, Any]) -> str:
    """One line in the form `float noise(const float, const float)`."""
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
    """List VEX contexts; with one context, also list its global variables.

    A context is where VEX code runs. Wrangle snippets are all cvex; shaders
    use surface/displace and the like. Globals are values the context injects
    into the code, used without declaration.

    Args:
        context: Context whose globals to list, e.g. sop, cvex, surface.
            Omit to list contexts only.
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
            "Leave context alone when validating wrangle snippets - they are "
            "all cvex."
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
    """Look up VEX functions by name or by purpose. Check signatures before writing code.

    With name (partial is fine): shows the overloads and argument counts, which
    is faster than guessing and reading compile errors. An exact name returns
    the vcc type signatures (accurate, but without argument names) plus the
    installed help's summary and named usages (`named_usages`, which vcc does
    not provide).

    With query (purpose only): searches the installed function help (summary,
    tags, group, argument names). Name matches come first, then entries
    matching all words, then partial matches (word order and phrasing are
    ignored). For the exact signature, call again with name set to the found
    function.

    Args:
        name: Function name; partial is fine. Use instead of query. E.g. "noise", "pcopen", "prim".
        query: Search by purpose. Use instead of name. English words match best
            because the help is in English. E.g. "point cloud", "ray intersect", "curl noise".
        context: With name: the context to check availability in; default
            "cvex" (all wrangle snippets); change to "surface" etc. only for
            shader source. With query: keeps only functions usable in that
            context; default searches all contexts (usually leave it unset
            for wrangles).
        offset: Start position to continue a query with many results.
    """
    if not (name and name.strip()) and not (query and query.strip()):
        raise ValueError(
            "Give either name or query. Use name if you know the (partial) "
            "name, query if you only know the purpose."
        )
    if offset < 0:
        raise ValueError(f"offset must be 0 or greater: {offset}")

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
                        f"{needle} is not a function but a global variable of the {vcc_context} context. "
                        f"Use it as is, without declaring it."
                    ),
                }
            raise ValueError(
                f"No VEX function containing {needle!r} in the {vcc_context} context. "
                f"If the name may be misspelled, check the context with list_vex_contexts; "
                f"if you only know the purpose, use vex_function_info(query=...)."
            )

        trimmed = matches[:MAX_MATCHES]
        return {
            "query": needle,
            "context": vcc_context,
            "exact_match": False,
            "match_count": len(matches),
            "matches": [_doc_brief(docs[n]) if n in docs else {"name": n} for n in trimmed],
            "truncated": len(matches) > MAX_MATCHES,
            "hint": "Give an exact name to get the signatures.",
        }

    assert query is not None
    if not docs:
        raise RuntimeError(
            "Could not read the VEX function help. Check that $HFS/houdini/help/vex.zip "
            "exists in the installation."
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
        "hint": "Once you have a name, call vex_function_info(name=...) for the exact signatures.",
    }


@tool()
def expression_function_info(
    name: str | None = None, query: str | None = None, offset: int = 0
) -> dict[str, Any]:
    """Look up HScript expression functions, as used in parameter expressions (e.g. set_expression).

    A separate function set from VEX: `ch()`, `centroid()`, `clamp()` and the
    like work only inside parameter expressions. `ch()` inside wrangle code is
    different (VEX's channel reference function; look it up with
    vex_function_info).

    With an exact name, returns its usage; otherwise finds similar names. With
    query, searches by purpose instead of name.

    Args:
        name: Exact or partial function name, e.g. "ch", "centroid", "clamp".
        query: Search by purpose. Use instead of name, e.g. "distance", "random".
        offset: Start position to continue a query with many results.
    """
    if not (name and name.strip()) and not (query and query.strip()):
        raise ValueError(
            "Give either name or query. Use name if you know the exact name, "
            "query if you only know the purpose."
        )
    if offset < 0:
        raise ValueError(f"offset must be 0 or greater: {offset}")

    docs = helpdocs.expression_docs()
    if not docs:
        raise RuntimeError(
            "Could not read the HScript expression function help. "
            "Check that $HFS/houdini/help/expressions.zip exists in the installation."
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
                f"No such HScript expression function: {needle!r}. Try query to "
                f"search by purpose."
            )
        trimmed = matches[:MAX_MATCHES]
        return {
            "query": needle,
            "exact_match": False,
            "match_count": len(matches),
            "matches": [_doc_brief(doc) for doc in trimmed],
            "truncated": len(matches) > MAX_MATCHES,
            "hint": "Give an exact name to get the usage.",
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
