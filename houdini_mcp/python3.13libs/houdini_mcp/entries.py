"""Core tools: list the package entries and load or unload packages.

Tools the core owns directly - listing package entries and loading/unloading packs.

The core normally owns no tools (CLAUDE.md). This module and feedback (report_issue) are the exceptions. Knowing which packs
exist and what to load is the server's business, not a pack's, and the model must be able to call these even when no
pack is loaded. That is why they are always registered when houdini_mcp is imported (__init__.py).

The MCP SDK is not imported. The client notification that the tool list changed is sent by the server side
(server.ListChangedNotifier), which watches the registry for changes.

Tool descriptions and error messages go to the model, so they are written in English.
"""

from __future__ import annotations

from typing import Any

from . import pack as _pack
from . import policy
from .registry import AFFINITY_ANY, pack_status, tool, tool_schema


@tool(affinity=AFFINITY_ANY)
def get_entries(package: str | None = None) -> dict[str, Any]:
    """List the tool packages: key, description, whether loaded, and the tools each one contains.

    Packages are registered as entries and are not loaded until you ask. Call this first when
    you need a capability that is not in your tool list, find the package whose tools cover it,
    then call load_package with its key. The tool names and summaries are listed even for
    unloaded packages, so you can pick a package without loading it. `skills` are the URIs of
    the skills that teach the package: load them the way your client loads MCP skills, or read
    the URI as a resource if it has no skill support.

    A package marked `disabled` cannot be loaded in this session, and tools listed under
    `disabled_tools` are switched off (by the user's settings or a read-only session); do
    the task another way or tell the user what is needed.

    Args:
        package: Show only this package (key such as "sop", or full name). Omit for all.
    """
    status = pack_status()
    if package:
        wanted = package if package.startswith(_pack.PACK_PREFIX) else _pack.PACK_PREFIX + package
        status = [e for e in status if e["pack"] in (package, wanted) or e["key"] == package]
        if not status:
            _pack._require(package)  # raises with the list of valid keys
    records = {r.pack: r for r in _pack.pack_records()}
    skill_uris = _pack.skill_uris()
    entries = []
    for entry in status:
        record = records.get(entry["pack"])
        summaries = {t["name"]: t["summary"] for t in (record.tools if record else [])}
        item: dict[str, Any] = {
            "key": entry["key"],
            "package": entry["pack"],
            "summary": entry["summary"],
            "loaded": entry["loaded"],
            "always_loaded": entry["always"],
            "tool_count": len(entry["tools"]),
        }
        if entry["disabled"]:
            # A pack that cannot be loaded does not list its tools - so the model does not try to load it in vain.
            item["disabled"] = entry["disabled"]
        else:
            item["tools"] = [{"name": n, "summary": summaries.get(n, "")} for n in entry["tools"]]
            if entry["disabled_tools"]:
                item["disabled_tools"] = entry["disabled_tools"]
        skill_key = _pack.CORE_KEY if entry["pack"] == policy.CORE_PACKAGE else entry["key"]
        if skill_key in skill_uris:
            item["skills"] = skill_uris[skill_key]
        if entry["failed"]:
            item["failed"] = entry["failed"]
        entries.append(item)
    optional = _pack.loaded_optional()
    result: dict[str, Any] = {
        "entries": entries,
        "loaded_packages": [r.key for r in optional],
        "limit": _pack.max_packages(),
        "slots_left": _pack.max_packages() - len(optional),
    }
    if policy.read_only():
        result["read_only"] = (
            "This session is read-only: tools that change the scene or write files are not available."
        )
    if not policy.code_allowed():
        result["code_off"] = (
            "Running code is switched off: tools that run code are not available and values that "
            "would run code are refused."
        )
    return result


@tool(affinity=AFFINITY_ANY)
def load_package(package: str) -> dict[str, Any]:
    """Load a tool package so its tools become callable. Returns the tools that were added.

    Only a few packages can be loaded at once (the limit and the free slots are in the result
    and in get_entries). When the limit is reached this fails and names the loaded packages -
    unload one you no longer need with unload_package, then load again. The always-loaded
    base package does not count toward the limit.

    Args:
        package: Package key from get_entries, such as "sop", "dop", "lop". The full name
            (houdini_mcp_sop) is accepted too.
    """
    return _pack.load(package)


@tool(affinity=AFFINITY_ANY)
def unload_package(package: str) -> dict[str, Any]:
    """Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable.

    Unloading does not touch the scene - nodes the package created stay. Load it again with
    load_package whenever you need it; reloading is instant.

    Args:
        package: Package key from get_entries, such as "sop".
    """
    return _pack.unload(package)


@tool(affinity=AFFINITY_ANY)
def describe_tool(name: str) -> dict[str, Any]:
    """Show one loaded tool's full description, argument schema, package and undo behaviour.

    Use it when a tool's arguments or allowed values are unclear. For a tool of a package that is
    not loaded, this says which package to load.

    Args:
        name: Tool name, such as "create_node".
    """
    try:
        return tool_schema(name)
    except KeyError as exc:
        raise ValueError(str(exc.args[0]) if exc.args else str(exc)) from None

