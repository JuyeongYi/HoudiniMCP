"""Path helpers. No tools; not listed in TOOL_MODULES.

Copied from `houdini_mcp_base.paths` only the parts this pack uses. Packs are
independent and do not import other packs (code duplication is allowed). The rationale for the rules and
the measurement records are in base's docstring. Only the gist is carried over here.

- The original text (`$HIP/data/P.npy`) is the source of truth. Expand only at the moment the filesystem is touched.
- `hou.text.expandString` **executes HScript expressions inside backticks** - they reach
    shell commands through `system()`. So the string is not passed in whole; only variable tokens
    are expanded one by one (_expand_vars). Backticks stay as literal characters.
- `hou.text.expandString` silently turns unknown variables into empty strings.
    Guard against it with `require_resolved` before writing.
- expandString reads backslashes as escapes. Convert os.sep to a
    slash before expanding.
- Calling mkdir on `Path("$HIP/x")` creates a `$HIP` folder in the current directory.
    Create the parent directory from the expanded form.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import codeguard

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes per frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are empty strings and indistinguishable
from unknown variables, so they are excluded from the check."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Separators to slash. Strips leading/trailing whitespace."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str) -> str:
    """Expand only variable tokens (`$HIP`, `${F4}`), one by one.

    Passing the whole string to expandString actually runs HScript expressions inside backticks - they reach
    shell commands through `system()` (measured). A path handed over by the model must not become an execution route (tools
    visible even to read-only sessions go through this function), so backticks are left as literal characters. A leading `~` is `$HOME`, as in Houdini
    (measured: only `~/x` and `~` are expanded; `a/~/b` and `~user` are left as is).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]
    return _VAR.sub(lambda match: hou.text.expandString(match.group(0)), text)


def expand(raw: str | Path) -> str:
    """Expand Houdini variables and `~`. Does not raise exceptions."""
    text = _normalize(raw)
    return _expand_vars(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """Expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw))


def to_parm(raw: str | Path) -> str:
    """Original text. Variables kept as they are, separators as slashes."""
    text = _normalize(raw)
    # In sessions with code execution disabled, do not put a path containing backticks (HScript expressions) into a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that expand to an empty string. If empty, everything expands."""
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


def require_resolved(raw: str | Path) -> None:
    """Whether all variables expand. Call before writing - if they do not, it writes to the wrong place."""
    names = unresolved_vars(raw)
    if names:
        listed = ", ".join(f"${name}" for name in names)
        raise ValueError(
            f"Cannot resolve path: {to_parm(raw)}. {listed} expanded to an empty string "
            f"and vanished from the path. Check the variable names."
        )


def ensure_parent(target: Path) -> None:
    """Create the parent directory of the expanded form."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the path is writable."
        ) from exc


def describe(raw: str | Path) -> dict[str, Any]:
    """Path bundle for tool responses. `path` is the source of truth, `resolved` is the location as seen on this machine."""
    resolved = to_path(raw)
    entry: dict[str, Any] = {
        "path": to_parm(raw),
        "resolved": resolved.as_posix(),
        "exists": resolved.exists(),
    }
    missing = unresolved_vars(raw)
    if missing:
        entry["unresolved"] = missing
    return entry
