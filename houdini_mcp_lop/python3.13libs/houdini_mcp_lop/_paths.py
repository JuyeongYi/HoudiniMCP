r"""Path helpers (no tools; not in TOOL_MODULES).

Only the parts this pack uses were copied from `houdini_mcp_base.paths`. Packs are independent of each other
(CLAUDE.md "packs are fully independent"), so it does not import base. Code duplication is
allowed. The rationale for the rules (measurements) is in the base module docstring. Only the gist is carried over.

    To set on a node parameter       to_parm(raw)    keeps variables, slashes
    Python file ops, HOM calls       to_path(raw)    expanded Path
    Tool responses                   describe(raw)   both

- `hou.text.expandString` reads backslashes as escapes. Before expanding, os.sep is
  turned into slashes (_normalize).
- An unknown variable becomes an empty string without raising. unresolved_vars catches that.
- `Path("$HIP/x")` does not know variables. Always hand the filesystem the expanded form.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import codeguard

MAX_SIBLINGS = 8
"""Number of other names in the same directory to show when reporting a missing file."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes every frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are empty strings and
cannot be told apart from unknown variables, so they are left out of the check."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Separators to slashes. Strips surrounding whitespace."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str, frame: float | None = None) -> str:
    """Expand only the variable tokens (`$HIP`, `${F4}`), one by one.

    Putting the whole string into expandString really runs HScript expressions inside backticks - they
    reach shell commands via `system()` (measured). A path the model passes must not become an execution route (tools
    visible even in read-only sessions go through this function), so backticks are left literal. A leading `~` is `$HOME`
    as in Houdini (measured: only `~/x` and `~` expand; `a/~/b` and `~user` are left as they are).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]

    def one(match: re.Match[str]) -> str:
        if frame is None:
            return hou.text.expandString(match.group(0))
        return hou.text.expandStringAtFrame(match.group(0), float(frame))

    return _VAR.sub(one, text)


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Expand Houdini variables and a leading `~`. Backtick expressions are not expanded. Never raises."""
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text, frame)


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """The original text to put in a node parameter. Variables kept, separators as slashes."""
    text = _normalize(raw)
    # In sessions with code execution off, a path containing backticks (HScript expressions) is not put in a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that resolve to an empty string. Empty means all of them resolve."""
    names: list[str] = []
    for match in _VAR.finditer(_normalize(raw)):
        name = match.group(1) or match.group(2)
        if name in names or name in CONTEXT_VARS:
            continue
        if FRAME_TOKENS.fullmatch(f"${name}"):
            continue
        if hou.text.expandString(f"${name}") == "":
            names.append(name)
    return names


def describe(raw: str | Path, frame: float | None = None) -> dict[str, Any]:
    """The path bundle to put in a tool response. `path` is the canonical one (the original text set on the parameter).

    Unlike the base version, sequence tokens are not handled. The path this pack accepts is a single
    USD layer.
    """
    resolved = to_path(raw, frame)
    entry: dict[str, Any] = {
        "path": to_parm(raw),
        "resolved": resolved.as_posix(),
        "exists": resolved.exists(),
    }
    missing_vars = unresolved_vars(raw)
    if missing_vars:
        entry["unresolved"] = missing_vars
    return entry


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} expanded to an empty string and vanished from the path. Check the variable names."


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject is a noun phrase ("file")."""
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Other entries in the same directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    return ValueError(f"No such {subject}: {resolved.as_posix()}.{hint}")


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form of an existing file. If it does not exist, say what the problem is."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    raise _not_found(raw, resolved, "file")
