"""MCP middleware that records tool calls that never reached the adapter.

adapter.bind logs only when the tool function is actually called. But when the model gets an argument
name wrong (sends `attribute` while the schema says `name`), the MCP SDK rejects it in pydantic validation
and it never reaches the adapter, and the same goes for unregistered tool names. If these calls
drop out of the stats, we cannot see "tools that were attempted but whose schema could not be matched" - the most direct
evidence for fixing argument names and descriptions.

So one is inserted into the SDK's context middleware (`MCPServer.middleware`). It wraps all inbound
messages outside schema validation, so it sees rejected calls too.

The criterion for telling rejections apart is the format of the error text the SDK returns (`tools/base.py`):
    "Error executing tool <name>: <N> validation error(s) for <Model>\n<field>\n  ..."
    "Unknown tool: <name>"
A ToolError raised by the adapter is "Error executing tool <name>: <exception class>: ...", so
it does not overlap with these two. Since it relies on the format, it goes together with the requirements that pin the SDK to 2.x.
If the format changes, tests/logging will break first.

This module does not import `mcp`. Result objects are read by duck typing, so it also runs in
unit tests without the SDK.
"""

from __future__ import annotations

import re
from typing import Any, Awaitable, Callable

from .logs import fields, get_logger, get_tool_logger
from .registry import ToolRegistry

_log = get_logger("adapter")

_SCHEMA = re.compile(r"^Error executing tool (\S+): (\d+) validation errors? for \S+\s*$", re.M)
_UNKNOWN = re.compile(r"^Unknown tool: (\S+)")
_PYDANTIC_FOOTER = "For further information visit"

REASON_SCHEMA = "schema"
REASON_UNKNOWN = "unknown"


def classify(text: str) -> tuple[str, list[str]] | None:
    """Decide whether the error text is a 'rejection that never reached the adapter'.

    Returns:
        (reason, missing) - reason is REASON_SCHEMA / REASON_UNKNOWN, missing is the
        field names pydantic pointed to in a schema rejection. None if it is not a rejection.
    """
    if _UNKNOWN.match(text):
        return REASON_UNKNOWN, []
    header = _SCHEMA.search(text)
    if header is None:
        return None
    # Under the header, pydantic alternates one line of field name and one indented line of explanation.
    missing = []
    for line in text[header.end():].splitlines():
        if not line.strip() or line[0].isspace() or line.startswith(_PYDANTIC_FOOTER):
            continue
        missing.append(line.strip())
    return REASON_SCHEMA, missing


def _error_text(result: Any) -> str | None:
    """The text if the CallToolResult (model or dict) is an error, otherwise None."""
    if result is None:
        return None
    if isinstance(result, dict):
        is_error = result.get("isError") or result.get("is_error")
        content = result.get("content") or []
    else:
        is_error = getattr(result, "is_error", None) or getattr(result, "isError", None)
        content = getattr(result, "content", None) or []
    if not is_error:
        return None
    parts = []
    for item in content:
        text = item.get("text") if isinstance(item, dict) else getattr(item, "text", None)
        if text:
            parts.append(str(text))
    return "\n".join(parts)


class ToolCallObserver:
    """Record rejected `tools/call` requests as `rejected` events.

    Success and failure are already recorded by the adapter, so they are left alone here. For a registered tool
    it logs to that pack's logger, for an unknown name to the adapter logger, so the stats gather per pack.
    """

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    async def __call__(self, ctx: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
        if getattr(ctx, "method", None) != "tools/call":
            return await call_next(ctx)
        params = getattr(ctx, "params", None) or {}
        name = params.get("name") if isinstance(params, dict) else None
        arguments = params.get("arguments") if isinstance(params, dict) else None
        sent = sorted(arguments) if isinstance(arguments, dict) else []
        try:
            result = await call_next(ctx)
        except Exception as exc:
            # The request itself is broken (params validation failed). The SDK raises it as MCPError.
            self._record(name, sent, REASON_SCHEMA, [], str(exc))
            raise
        text = _error_text(result)
        if text is not None:
            verdict = classify(text)
            if verdict is not None:
                reason, missing = verdict
                self._record(name, sent, reason, missing, text)
        return result

    def _record(self, name: str | None, sent: list[str], reason: str, missing: list[str], text: str) -> None:
        spec = self._registry.get(name) if name else None
        logger = get_tool_logger(spec.package) if spec is not None else _log
        logger.warning(
            "rejected %s", name or "?",
            extra=fields(
                event="rejected", tool=name or "?", reason=reason, args=sent, missing=missing,
                detail=text.splitlines()[0][:200] if text else "",
            ),
        )
