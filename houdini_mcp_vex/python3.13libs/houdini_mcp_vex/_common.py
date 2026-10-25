"""Path helpers this pack uses. It has no tools.

Packs must be fully independent of each other (see the tool pack separation rules
in CLAUDE.md) - this does not import `houdini_mcp_base`. The original lives in
`houdini_mcp_base/paths.py`, and the measurement notes there are more detailed.
Only as much as this pack actually uses was copied over here - it is used to expand
and check vcc's `-I` (include directories) and the OpenCL `kernelfile` parameter.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import hou

MAX_SIBLINGS = 8
"""Number of other names in the same place to show when reporting a missing directory."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Convert separators to slashes. hou.text.expandString reads backslashes as
    escapes and mangles the path (measured, see houdini_mcp_base/paths.py), so this
    must always run before expansion.
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str) -> str:
    """Expand only the variable tokens (`$HIP`, `${F4}`), one at a time.

    If the whole string goes into expandString, HScript expressions inside backticks
    actually run - `system()` reaches the shell (measured). A path supplied by the
    model must not become an execution channel (tools visible even in a read-only
    session go through this function), so backticks are left literally. A leading `~`
    means `$HOME`, as in Houdini (measured: only `~/x` and `~` expand; `a/~/b` and
    `~user` are left alone).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]
    return _VAR.sub(lambda match: hou.text.expandString(match.group(0)), text)


def expand(raw: str | Path) -> str:
    """Expand Houdini variables. Never raises - an unknown variable becomes an empty string."""
    text = _normalize(raw)
    return _expand_vars(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """The expanded form to hand to the filesystem."""
    return Path(expand(raw))


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that expand to an empty string. If empty, all of them resolved."""
    names: list[str] = []
    for match in _VAR.finditer(_normalize(raw)):
        name = match.group(1) or match.group(2)
        if name in names:
            continue
        if hou.text.expandString(f"${name}") == "":
            names.append(name)
    return names


def require_dir(raw: str | Path) -> Path:
    """The expanded form of an existing directory. If missing, explains what is wrong."""
    resolved = to_path(raw)
    if resolved.is_dir():
        return resolved

    missing = unresolved_vars(raw)
    if missing:
        listed = ", ".join(f"${name}" for name in missing)
        raise ValueError(
            f"No such directory: {resolved.as_posix()}. "
            f"{listed} expanded to an empty string and vanished from the path. Check the variable names."
        )
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a file, not a directory.")

    hint = ""
    parent = resolved.parent
    if parent.is_dir():
        siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
        if siblings:
            hint = f" Entries in the same directory: {', '.join(siblings)}"
    raise ValueError(f"No such directory: {resolved.as_posix()}.{hint}")


def hfs_bin(name: str) -> Path | None:
    """An executable in `$HFS/bin`. None if absent.

    shutil.which honours Windows PATHEXT and finds the `.exe`. Do not append the
    extension by hand.
    """
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def help_zip(name: str) -> Path | None:
    """A help zip under `$HFS/houdini/help`. None if absent.

    Args:
        name: Zip file name. E.g. "vex.zip", "expressions.zip"
    """
    hfs = expand("$HFS")
    if not hfs:
        return None
    candidate = Path(hfs) / "houdini" / "help" / name
    return candidate if candidate.is_file() else None
