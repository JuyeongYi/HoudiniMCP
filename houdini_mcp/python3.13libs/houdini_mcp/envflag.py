"""Read on/off environment variables. Only the values `0` and `1` are used (user decision, 2026-10-06):

    "1"        on
    "0"        off
    unset/empty  default
    anything else  use the default and record it in INVALID

Logging is configured only after this value is read (ENABLE_HOUDINI_MCP_LOG itself is read through this), so
a bad value cannot be reported here directly. The server emits INVALID as a warning when it starts (server.HoudiniMCPServer.start).
Imports no other module - logs uses this first of all.
"""

from __future__ import annotations

import os

INVALID: dict[str, str] = {}
"""Variable that was not 0 or 1 and so was read as the default -> the value it held."""


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if raw == "1":
        return True
    if raw == "0":
        return False
    INVALID[name] = raw
    return default


def invalid_messages() -> list[str]:
    """INVALID as warning sentences for people to read. Emitted when the server starts."""
    return [
        f"{name}={raw!r} is not 0 or 1, so the default is used. Set it to 0 or 1."
        for name, raw in sorted(INVALID.items())
    ]
