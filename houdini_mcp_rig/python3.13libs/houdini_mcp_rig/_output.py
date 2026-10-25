"""Disk-output helpers (ROP path and frame-range handling; no tools here).

Disk-output helpers. There are no tools here - do not put it in TOOL_MODULES.

Packs are independent of each other (`CLAUDE.md` "packs are fully independent"), so this
does not import base's `rop.py` and `paths.py`; it carries over only the parts this pack uses.
Code duplication is allowed.

It rests on what was confirmed by measurement (Houdini 22.0.368).

- A ROP's `f1`/`f2` carry `$FSTART`/`$FEND` expressions. Setting a value without
  clearing the expression lets the expression win. The same was true of the
  `framerange` of `kinefx::motionclip`.
- `hou.text.expandString` reads backslashes as escapes and silently turns unknown
  variables into an empty string. So convert to slashes before expanding, and block
  variables that do not resolve.
- The raw text (`$HIP/...`) is what goes on the parameter, so it still resolves after the scene moves.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Sequence

import hou

from houdini_mcp import codeguard

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP frame-range parameters. Their defaults are expressions, so clear them before writing."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_FRAME_VAR = re.compile(r"(?:SF|FF|F)\d*")


def to_parm(raw: str) -> str:
    """Raw text to put on a node parameter. Leaves variables alone and only converts separators to slashes.

    Putting a path with backslashes on a ROP parameter makes the write fail (measured in base).
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    # In a session with code execution off, a path containing backticks (HScript expressions) is not put on a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def _expand_vars(text: str) -> str:
    """Expand only variable tokens (`$HIP`, `${F4}`), one at a time.

    Passing the whole string to expandString makes HScript expressions inside backticks actually
    run - `system()` reaches shell commands (measured). A path from the model must not become an
    execution channel (tools visible even in read-only sessions go through this function), so
    backticks are left as literal characters. A leading `~` is `$HOME`, as in Houdini
    (measured: only `~/x` and `~` are expanded; `a/~/b` and `~user` are left as is).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]
    return _VAR.sub(lambda match: hou.text.expandString(match.group(0)), text)


def expand(raw: str) -> Path:
    """Expanded form to hand to the filesystem."""
    return Path(_expand_vars(to_parm(raw)))


def require_resolved(raw: str, what: str) -> None:
    """Block if any variable resolves to an empty string. Left alone, it would write somewhere wrong, like the root."""
    missing: list[str] = []
    for match in _VAR.finditer(to_parm(raw)):
        name = match.group(1) or match.group(2)
        if _FRAME_VAR.fullmatch(name) or name in missing:
            continue
        if hou.text.expandString(f"${name}") == "":
            missing.append(name)
    if missing:
        raise ValueError(
            f"The {what} path {raw!r} uses {', '.join('$' + n for n in missing)}, which "
            f"does not resolve (it expands to an empty string). Pass an absolute path or a "
            f"$HIP-relative path."
        )


def has_frame_expressions(node: hou.Node, names: Sequence[str] = FRAME_PARMS[:2]) -> bool:
    """Whether the frame-range parameter has an expression ($FSTART etc.) on it."""
    for name in names:
        parm = node.parm(name)
        if parm is None:
            continue
        try:
            parm.expression()
        except hou.OperationFailed:
            continue
        return True
    return False


def set_values(node: hou.Node, values: dict[str, float]) -> None:
    """Clear the expression and set the value. Leaving the expression makes the value ignored (measured)."""
    for name, value in values.items():
        parm = node.parm(name)
        if parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name}. Check the node type."
            )
        parm.deleteAllKeyframes()
        parm.set(value)


def parse_range(frame_range: Sequence[float] | None) -> tuple[float, float, float] | None:
    """Validate [start, end] or [start, end, step] and return a tuple."""
    if frame_range is None:
        return None
    values = [float(v) for v in frame_range]
    if len(values) == 2:
        values.append(1.0)
    if len(values) != 3:
        raise ValueError(
            f"frame_range must be [start, end] or [start, end, step]: {list(frame_range)}"
        )
    start, end, step = values
    if end < start:
        raise ValueError(f"frame_range end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"frame_range step must be greater than 0: {step:g}")
    return start, end, step


def set_range(rop: hou.Node, frames: tuple[float, float, float]) -> dict[str, Any]:
    """Set the range on the ROP's f1/f2/f3. Clears the expression first."""
    set_values(rop, dict(zip(FRAME_PARMS, frames)))
    return {"start": frames[0], "end": frames[1], "step": frames[2]}


def file_report(raw: str) -> dict[str, Any]:
    """Whether the written file really exists. Looks at the disk before claiming it does."""
    path = expand(raw)
    exists = path.is_file()
    return {
        "file": to_parm(raw),
        "resolved": path.as_posix(),
        "exists": exists,
        "bytes": path.stat().st_size if exists else 0,
    }
