"""Wrap the registry's ToolSpecs as MCP tools and attach them to the server.

Same role as UE's FToolsetRegistryToolAdapter. The registry does not know MCP,
and the MCP server does not know individual tools. Only this module knows both.
"""

from __future__ import annotations

import functools
import json
import time
from typing import Any, Callable

from .envflag import env_flag
from .logs import ENABLED, LOG_VALUES, fields, get_logger, get_tool_logger
from .mainthread import run_in_main_thread
from .registry import AFFINITY_MAIN, ToolRegistry, ToolSpec
from .schema import attach as attach_arg_docs
from .schema import forbid_unknown_arguments

_log = get_logger("adapter")

ACTIVITY_ENV = "HOUDINI_MCP_SHOW_ACTIVITY"
SHOW_ACTIVITY = env_flag(ACTIVITY_ENV)
"""When on, show what was done in the Houdini status bar each time a main-thread tool finishes.

This is to let the user know that the model is changing the scene they are looking at. While a tool runs,
the main thread is held and the UI is not redrawn, so only the one line after it finishes is visible.
"""

VALUE_CHARS = 200
"""Maximum length of one argument value logged with HOUDINI_MCP_LOG_VALUES."""


def bind(spec: ToolSpec) -> Callable[..., Any]:
    """Wrap a ToolSpec as a function for MCP to call.

    Tools that touch `hou` (affinity "main") are handed to the main thread, calls are logged
    when logging is on, and exceptions are turned into ToolError so the message reaches the model.
    The original signature is preserved with functools.wraps - MCPServer builds the input schema from it.
    On top of that a `__signature__` carrying the Args-section argument descriptions of the docstring is set
    (schema.py).
    """
    fn = spec.fn
    if spec.affinity == AFFINITY_MAIN:
        body = _with_activity(spec) if SHOW_ACTIVITY else spec.fn
        fn = functools.wraps(spec.fn)(functools.partial(run_in_main_thread, body))
    call = logged(spec, fn)

    @functools.wraps(spec.fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return call(*args, **kwargs)
        except Exception as exc:
            raise _as_tool_error(exc) from exc

    return attach_arg_docs(wrapper, spec)


def _with_activity(spec: ToolSpec) -> Callable[..., Any]:
    """Run the tool on the main thread and show a one-line result in the status bar. Status bar failures are ignored."""
    fn = spec.fn

    def run(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except Exception:
            _status(f"Houdini MCP: {spec.name} failed", warning=True)
            raise
        _status(f"Houdini MCP: {spec.name} ({_ms(started)} ms)")
        return result

    return functools.wraps(fn)(run)


def _status(message: str, warning: bool = False) -> None:
    try:
        import hou

        if hou.isUIAvailable():
            severity = hou.severityType.Warning if warning else hou.severityType.Message
            hou.ui.setStatusMessage(message, severity=severity)
    except Exception:  # noqa: BLE001 - a notification failure must not change the tool result
        pass


def _brief(value: Any) -> Any:
    """Argument value to log. Strings and JSON keep only the head, with the original length appended."""
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= VALUE_CHARS:
        return text
    return f"{text[:VALUE_CHARS]}... ({len(text)} chars)"


def _logged(spec: ToolSpec, fn: Callable[..., Any]) -> Callable[..., Any]:
    """Log call / done / failed to the pack's logger. scripts/tool_stats.py aggregates these fields.

    Why `call` is logged separately before running: when Houdini hangs, the last `call` without a `done` is the culprit.
    Calls rejected by schema validation do not get this far - observe.py catches them.
    """
    logger = get_tool_logger(spec.package or "unknown")
    name = spec.name

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        sent = sorted(kwargs)   # by default only argument names. Values are scene paths / code snippets, so logged only when enabled
        extra: dict[str, Any] = {"event": "call", "tool": name, "args": sent}
        if LOG_VALUES:
            extra["values"] = {key: _brief(value) for key, value in kwargs.items()}
        logger.info("call %s", name, extra=fields(**extra))
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            logger.exception("failed %s", name, extra=fields(
                event="failed", tool=name, args=sent, elapsed_ms=_ms(started), error=type(exc).__name__))
            raise
        logger.info("done %s", name, extra=fields(event="done", tool=name, args=sent, elapsed_ms=_ms(started)))
        return result

    return wrapper


def _unlogged(spec: ToolSpec, fn: Callable[..., Any]) -> Callable[..., Any]:
    return fn


logged = _logged if ENABLED else _unlogged
"""Chosen once at import. When off, tool calls pay no logging cost."""


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _as_tool_error(exc: Exception) -> Exception:
    """Turn an exception into ToolError so the message reaches the model.

    The MCP SDK sends a message to the client only for ToolError. Other exceptions are
    treated as crashes and only `Error executing tool <name>` is returned, so the model cannot tell what
    went wrong and loses the chance to fix it itself.

    The original exception and stack are already logged as ERROR (when logging is on), so
    no diagnostic information is lost.
    """
    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        # Without the SDK, re-raise as is. This is the unit test path.
        return exc
    if isinstance(exc, ToolError):
        return exc
    return ToolError(f"{type(exc).__name__}: {exc}")


class ToolSync:
    """Reflect the registry contents on the MCP server, and follow later changes too.

    Tools registered before the server starts are attached at the first sync(), and tools registered after it starts
    are attached by the subscription callback. Thanks to this, package load order does not matter.
    """

    def __init__(
        self, server: Any, registry: ToolRegistry, on_change: Callable[[], None] | None = None
    ) -> None:
        self._server = server
        self._registry = registry
        self._on_change = on_change
        """Called after tools are attached or removed. Used by the server to tell clients about the list change."""
        self._bound: set[str] = set()
        self._unsubscribe: Callable[[], None] | None = None

    def sync(self) -> tuple[list[str], list[str]]:
        """Sync the registry and the server. Returns (added names, removed names)."""
        current = {spec.name: spec for spec in self._registry.all()}

        removed = sorted(self._bound - set(current))
        for name in removed:
            try:
                self._server.remove_tool(name)
            except Exception:  # noqa: BLE001 - fine if it is already gone
                pass
            self._bound.discard(name)

        added = []
        for name in sorted(current):
            if name in self._bound:
                continue
            spec = current[name]
            self._server.add_tool(
                bind(spec),
                name=spec.name,
                title=spec.title,
                description=spec.description or None,
                meta=spec.meta or None,
            )
            manager = getattr(self._server, "_tool_manager", None)
            if manager is not None:
                forbid_unknown_arguments(manager.get_tool(spec.name))
            self._bound.add(name)
            added.append(name)

        return added, removed

    def start(self) -> None:
        """Do the first sync and subscribe to later changes."""
        if self._unsubscribe is None:
            self._unsubscribe = self._registry.subscribe(self._on_registry_changed)
        self.sync()

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _on_registry_changed(self) -> None:
        added, removed = self.sync()
        if added or removed:
            _log.info(
                "tools updated +%d -%d (added: %s)", len(added), len(removed), ", ".join(added)
            )
            if self._on_change is not None:
                self._on_change()
