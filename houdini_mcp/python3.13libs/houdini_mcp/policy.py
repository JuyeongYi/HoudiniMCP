"""Exposure policy set by environment variables - read-only, tool/pack blocking, preload patterns.

Values are set in the Houdini package JSON (the env of `packages/houdini_mcp.json`). Values in the package JSON
override environment variables of the same name set in the shell, and an empty string ("") removes the variable entirely (measured,
Houdini 22.0.368). So for variables that are not used, drop the entry instead of leaving an empty value in the JSON.

Patterns are comma-separated globs (fnmatchcase - `*`, `?`, `[...]`, case-sensitive). Why not regex:

  - Package JSON expands `$name` inside values as a variable. A regex like `^sop$` breaks at the `$`.
  - A glob matches the whole name by default, so `dop` catches only dop and `dop*` catches the whole dop family. There is no
    search/fullmatch confusion of regex, and no problem of `.` matching any character.
  - The other pattern arguments in the repository (find_nodes, list_parms) are wildcards too.

Pack patterns are matched against both the full name (houdini_mcp_sop) and the short key (sop).

Rules:
  - Denial (HOUDINI_MCP_DISABLE_PACKAGES) takes priority over preloading (HOUDINI_MCP_PRELOAD).
  - Always-loaded packs (base) and core tools (houdini_mcp) are not blocked. If a pattern matches them, only a warning is left.
  - Read-only (HOUDINI_MCP_READ_ONLY) does not load tools that change the scene (@undoable), tools that change files,
    processes or sessions (@tool(writes=True)), or tools that run code (@tool(code=True)).
  - Code execution off (HOUDINI_MCP_ALLOW_CODE=0) does not load tools that run code (@tool(code=True)).
    Code carried in the values of other tools is rejected by codeguard.

This module is pure Python like the registry (it does not import hou or mcp).
"""

from __future__ import annotations

import fnmatch
import os
from typing import Iterable

from .envflag import env_flag

PRELOAD_ENV = "HOUDINI_MCP_PRELOAD"
DISABLE_PACKAGES_ENV = "HOUDINI_MCP_DISABLE_PACKAGES"
DISABLE_TOOLS_ENV = "HOUDINI_MCP_DISABLE_TOOLS"
READ_ONLY_ENV = "HOUDINI_MCP_READ_ONLY"
ALLOW_CODE_ENV = "HOUDINI_MCP_ALLOW_CODE"

CORE_PACKAGE = "houdini_mcp"
"""Package where the core tools (get_entries, etc.) live. Not blocked by policy - blocking it would leave no way to load packs."""

def read_only() -> bool:
    return env_flag(READ_ONLY_ENV)


def code_allowed() -> bool:
    return env_flag(ALLOW_CODE_ENV, True)


def patterns(env: str) -> list[str]:
    """Comma-separated glob list. [] if empty."""
    raw = os.environ.get(env, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def first_match(pats: Iterable[str], *names: str) -> str | None:
    """First pattern matching any of names. None if none."""
    for pattern in pats:
        if any(fnmatch.fnmatchcase(name, pattern) for name in names if name):
            return pattern
    return None


def unmatched(pats: Iterable[str], names: Iterable[str]) -> list[str]:
    """Patterns that match no name. Used to warn so typos are not silently buried."""
    pool = [name for name in names if name]
    return [p for p in pats if not any(fnmatch.fnmatchcase(name, p) for name in pool)]


def package_block_reason(package: str, key: str) -> str | None:
    """Reason a pack is denied. None if not blocked. Whether it is always-loaded is checked by the caller."""
    pattern = first_match(patterns(DISABLE_PACKAGES_ENV), package, key)
    if pattern is None:
        return None
    return f"disabled by {DISABLE_PACKAGES_ENV} (pattern {pattern!r})"


def preload_pattern(package: str, key: str) -> str | None:
    return first_match(patterns(PRELOAD_ENV), package, key)


def tool_block_reason(
    name: str, *, package: str, undoable: bool, writes: bool, code: bool = False
) -> str | None:
    """Reason a tool is not loaded. None if it is loaded."""
    if package == CORE_PACKAGE:
        return None
    pattern = first_match(patterns(DISABLE_TOOLS_ENV), name)
    if pattern is not None:
        return f"disabled by {DISABLE_TOOLS_ENV} (pattern {pattern!r})"
    if read_only() and (undoable or writes or code):
        what = "changes the scene" if undoable else "writes files or changes the session" if writes else "runs code"
        return f"this session is read-only ({READ_ONLY_ENV}=1) and the tool {what}"
    if code and not code_allowed():
        return f"running code is switched off ({ALLOW_CODE_ENV}=0) and the tool runs code"
    return None
