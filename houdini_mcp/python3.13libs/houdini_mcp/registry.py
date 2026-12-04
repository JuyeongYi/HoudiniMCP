"""MCP tool registry.

This module is pure Python that depends on neither `hou` nor `mcp`. Thanks to that it can be unit tested
without Houdini, and tool packages do not need to know the server's implementation details.

Tool packages only register here from pythonrc.py, and the server package reads what is
registered from uiready.py and exposes it as MCP tools. Houdini guarantees the boundary between the two stages
(see tests/package_order), so there is no need to care about the packages' load order.

Query API: `pack_status()` gives pack entries (key, description, loaded or not, tools, load failures), and `tool_schema(name)`
gives the full description and inputSchema of one tool. The core tools (get_entries /
describe_tool in entries.py) read these. Only tool_schema reads pydantic/the SDK inside the
function to build the input schema (schema.py).
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from . import docstrings, policy

Affinity = str
"""Which thread a tool must run on.

"main" - Must run on the Houdini main thread. Anything that touches `hou` is this.
"any"  - Safe on any thread. Pure computation or file I/O at most.
"""

AFFINITY_MAIN: Affinity = "main"
AFFINITY_ANY: Affinity = "any"


@dataclass(frozen=True)
class ToolSpec:
    """One registered tool."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    affinity: Affinity = AFFINITY_MAIN
    title: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    package: str = ""
    """Which tool pack this tool came from. Used to split logs per pack.

    The decorator fills it in automatically from the top-level name of the function's __module__.
    """

    summary: str = ""
    """First paragraph of the docstring. For short displays such as the README and pack list."""

    arg_docs: dict[str, str] = field(default_factory=dict)
    """Argument name -> description from the docstring Args section. The adapter carries it in inputSchema."""

    undoable: bool = False
    """Whether the tool is wrapped with `@undoable` (changes the scene; one call is one Undo)."""

    writes: bool = False
    """Whether the tool has side effects that Undo cannot revert - file writes, processes, opening/saving scenes, session state.
    Dropped together with undoable tools in a read-only session (HOUDINI_MCP_READ_ONLY)."""

    code: bool = False
    """Whether the tool runs code given by the model (run_python, HDA script sections). Dropped in a session with code execution
    turned off (HOUDINI_MCP_ALLOW_CODE=0)."""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Tool name must not be empty.")
        if self.affinity not in (AFFINITY_MAIN, AFFINITY_ANY):
            raise ValueError(
                f"affinity must be {AFFINITY_MAIN!r} or {AFFINITY_ANY!r}: "
                f"{self.affinity!r}"
            )


Listener = Callable[[], None]


class ToolRegistry:
    """Tool registry. Changes can be subscribed to.

    Lets subscribers reflect tools added after the server is already up.
    A device to avoid depending on load order.
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._listeners: list[Listener] = []
        self._batch_depth = 0
        self._batch_dirty = False

    # ---- registration ------------------------------------------------

    def register(self, spec: ToolSpec, *, replace: bool = False) -> None:
        if spec.name in self._tools and not replace:
            raise ValueError(
                f"Tool already registered: {spec.name!r}. "
                f"Pass replace=True to replace it intentionally."
            )
        self._tools[spec.name] = spec
        self._notify()

    def unregister(self, name: str) -> bool:
        """Unregister. True if actually removed."""
        if self._tools.pop(name, None) is None:
            return False
        self._notify()
        return True

    # ---- lookup ------------------------------------------------------

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        """Registered tools in name order. The returned list is a snapshot."""
        return [self._tools[name] for name in sorted(self._tools)]

    def names(self) -> list[str]:
        return sorted(self._tools)

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(self.all())

    @contextlib.contextmanager
    def batch(self) -> Iterator[None]:
        """Collect registrations/unregistrations that happen inside and send the notification only once at the end.

        Loading or unloading one pack changes dozens of tools. Notifying per tool would repeat the server sync and
        the client list-change notification that many times.
        """
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0 and self._batch_dirty:
                self._batch_dirty = False
                self._notify()

    # ---- change subscription -----------------------------------------

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Subscribe to change notifications. Returns an unsubscribe function."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return unsubscribe

    def _notify(self) -> None:
        if self._batch_depth:
            self._batch_dirty = True
            return
        # Even if one subscriber fails, the rest must receive the notification.
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - a subscriber error must not break registration
                import traceback

                traceback.print_exc()


_REGISTRY = ToolRegistry()


def get_registry() -> ToolRegistry:
    """Process-global registry."""
    return _REGISTRY


def tool(
    name: str | None = None,
    *,
    description: str | None = None,
    affinity: Affinity = AFFINITY_MAIN,
    title: str | None = None,
    replace: bool = False,
    writes: bool = False,
    code: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator that registers a function as a tool.

    The name is the function name by default. The docstring is split with docstrings.parse, and
    **the whole thing minus the Args section** becomes the MCP tool description, while the per-argument descriptions of the Args section become
    the description of each argument in inputSchema (the adapter carries it). The first paragraph is
    used as a one-line summary in the README and pack list, so keep it short.

        from houdini_mcp.registry import tool

        @tool()
        def scene_path() -> str:
            "Return the current scene path."
            import hou
            return hou.hipFile.path()

    For tools that touch `hou`, do not touch affinity - the default is "main", so
    the server hands them to the main thread on its own.

    Args:
        name: Tool name. Defaults to the function name.
        description: Description to use instead of the docstring. Rarely needed - fix the docstring.
        affinity: "main" (default) or "any".
        title: Human-readable title. Optional.
        replace: Replace if the same name already exists (for hot reload).
        writes: Has side effects that Undo cannot revert (file writes, processes, opening/saving scenes,
            session state). A tool that only changes the scene is fine with `@undoable`. Dropped in a read-only session.
        code: Runs code given by the model as is (Python, HScript, script sections). Dropped in a session
            with code execution turned off. Tools whose values may carry code are not marked; codeguard checks their values.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        parsed = docstrings.parse(fn.__doc__)
        spec = ToolSpec(
            name=name or fn.__name__,
            fn=fn,
            description=description if description is not None else parsed.description,
            affinity=affinity,
            title=title,
            package=infer_package(fn),
            summary=parsed.summary,
            arg_docs=dict(parsed.args),
            undoable=is_undoable(fn),
            writes=writes,
            code=code,
        )
        # Tools blocked by policy are not registered. describe_tool and get_entries tell why they are missing.
        reason = policy.tool_block_reason(
            spec.name, package=spec.package, undoable=spec.undoable, writes=spec.writes, code=spec.code
        )
        if reason is not None:
            _BLOCKED[spec.name] = {"package": spec.package, "reason": reason}
            get_registry().unregister(spec.name)  # when it became blocked through a hot reload
            return fn
        _BLOCKED.pop(spec.name, None)
        get_registry().register(spec, replace=replace)
        return fn

    return decorate


_BLOCKED: dict[str, dict[str, str]] = {}
"""Tools not registered because of policy: name -> {"package", "reason"}."""


def blocked_tools() -> dict[str, dict[str, str]]:
    return {name: dict(info) for name, info in _BLOCKED.items()}


UNDO_MARKER = "__houdini_mcp_undo__"
"""Marker that `undo.undoable` leaves on the function it wraps (the value is the Undo label)."""


def is_undoable(fn: Callable[..., Any]) -> bool:
    return getattr(fn, UNDO_MARKER, None) is not None


def infer_package(fn: Callable[..., Any]) -> str:
    """Infer the name of the tool pack the function belongs to.

    Extracts the top-level `houdini_mcp_tools_demo` from a module name such as
    `houdini_mcp_tools_demo.scene`. Used to split logs per tool pack.
    """
    module = getattr(fn, "__module__", "") or ""
    return module.split(".", 1)[0] if module else "unknown"


# ---- pack entries (read by get_entries / load_package in houdini_mcp.entries) ----------


@dataclass
class PackRecord:
    """The entry of one pack, left by register_pack.

    A pack does not load its tools right away when registered. Only the key, description and tool list (read statically from source) are
    left as the entry, and load_package imports the modules and loads the tools when called. Only the always-loaded pack
    (base) and packs listed in HOUDINI_MCP_PRELOAD are loaded at startup.
    """

    pack: str
    key: str = ""
    """Short name. houdini_mcp_sop -> sop. The value load_package accepts."""

    modules: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    """[{"module": short module name, "error": "ExceptionClass: message"}]"""

    doc: str = ""
    """First paragraph of the pack's __init__.py docstring."""

    tools: list[dict[str, str]] = field(default_factory=list)
    """[{"name", "summary"}] - tool list read from source without importing. Shows what exists even before loading."""

    always: bool = False
    """Always-loaded pack (cannot be unloaded)."""

    loaded: bool = False
    targets: list[str] = field(default_factory=list, repr=False)
    """Module paths to import."""

    imported: bool = False
    """Whether the modules have been imported at least once. When unloaded and loaded again, cached is registered again."""

    cached: list[ToolSpec] = field(default_factory=list, repr=False)
    """Tools removed from the registry when unloaded. Restored without importing when loaded again."""

    disabled: str = ""
    """Reason denied by HOUDINI_MCP_DISABLE_PACKAGES. If empty, it can be loaded."""

    preload: str = ""
    """Pattern from HOUDINI_MCP_PRELOAD that matched this pack. pack.apply_preload loads in name order."""

    skills_dir: str = ""
    """Directory of the pack's skills (skills.py). Set even if the pack has none; empty if the pack cannot be imported."""


_PACKS: dict[str, PackRecord] = {}


def record_pack(record: PackRecord) -> None:
    """Called by register_pack. Registering the same pack again (hot reload) overwrites it."""
    _PACKS[record.pack] = record


def get_pack(name: str) -> PackRecord | None:
    """Find an entry by pack name or key. Accepts both houdini_mcp_sop and sop."""
    if name in _PACKS:
        return _PACKS[name]
    for record in _PACKS.values():
        if record.key == name:
            return record
    return None


def pack_records() -> list[PackRecord]:
    return [_PACKS[name] for name in sorted(_PACKS)]


def pack_status() -> list[dict[str, Any]]:
    """Per-pack status. In name order.

    Returns both packs that went through register_pack and packages with registered tools even without it (the core, etc.).
    `tools` is the current registry's if loaded, otherwise the list read from source.
    """
    live: dict[str, list[str]] = {}
    for spec in get_registry().all():
        live.setdefault(spec.package, []).append(spec.name)
    blocked: dict[str, set[str]] = {}
    for name, info in _BLOCKED.items():
        blocked.setdefault(info["package"], set()).add(name)
    out = []
    for pack in sorted(set(_PACKS) | set(live)):
        record = _PACKS.get(pack)
        if record is None:
            # Tools without an entry are the core (houdini_mcp). Always up.
            record = PackRecord(pack, key=pack, always=True, loaded=True)
        disabled_tools = set(blocked.get(pack, ()))
        if pack in live:
            tools = sorted(live[pack])
        else:
            # For a pack not yet imported, try applying the same policy to the list read from source.
            tools = []
            for entry in record.tools:
                reason = policy.tool_block_reason(
                    entry["name"], package=pack,
                    undoable=bool(entry.get("undoable")), writes=bool(entry.get("writes")),
                    code=bool(entry.get("code")),
                )
                if reason:
                    disabled_tools.add(entry["name"])
                else:
                    tools.append(entry["name"])
            tools.sort()
        out.append(
            {
                "pack": pack,
                "key": record.key or pack,
                "summary": record.doc,
                "loaded": pack in live or record.loaded,
                "always": record.always,
                "modules": list(record.modules),
                "tools": tools,
                "failed": [dict(item) for item in record.failed],
                "disabled": record.disabled or None,
                "disabled_tools": sorted(disabled_tools),
            }
        )
    return out


def tool_schema(name: str) -> dict[str, Any]:
    """Full description and input schema of one tool. Same as what MCP tools/list gives.

    Raises:
        KeyError: Unregistered name. The message includes similar names.
    """
    spec = get_registry().get(name)
    if spec is None and name in _BLOCKED:
        raise KeyError(f"Tool {name!r} is disabled in this session: {_BLOCKED[name]['reason']}.")
    if spec is None:
        import difflib

        close = difflib.get_close_matches(name, get_registry().names(), n=5)
        hint = f" Similar names: {', '.join(close)}." if close else ""
        owner = next(
            (r for r in _PACKS.values() if any(t["name"] == name for t in r.tools)), None
        )
        if owner is not None and not owner.loaded:
            raise KeyError(
                f"Tool {name!r} belongs to package {owner.key!r}, which is not loaded. "
                f"Call load_package({owner.key!r}) first."
            )
        raise KeyError(
            f"Unknown tool: {name!r}.{hint} Call get_entries to see every package and its tools."
        )
    # schema uses pydantic/mcp, so it is read only here. This module stays pure Python.
    from .schema import input_schema

    return {
        "name": spec.name,
        "description": spec.description,
        "input_schema": input_schema(spec),
        "pack": spec.package,
        "summary": spec.summary,
        "undoable": spec.undoable,
        "writes": spec.writes,
        "code": spec.code,
        "affinity": spec.affinity,
    }
