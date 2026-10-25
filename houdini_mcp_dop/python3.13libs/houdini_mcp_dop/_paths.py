"""Path helpers. There are no tools here - do not put it in TOOL_MODULES.

Only the parts this pack uses were copied from `houdini_mcp_base.paths`. Packs do not
import each other (pack independence rule). Code duplication is allowed, so the measured rules are written
here too. Breaking them goes wrong silently - no exception is raised.

- The raw text (`$HIP/sim/x.$SF.sim`) is canonical. The raw text goes on node parameters.
  The expanded form is made only when touching the filesystem.
- `hou.text.expandString` **runs HScript expressions inside backticks** - `system()` reaches
  shell commands. So the whole string is not passed in; only variable tokens are
  expanded one at a time (_expand_vars). Backticks are left as literal characters.
- `hou.text.expandString` silently turns unknown variables into an empty string. `$SF` too
  is empty outside a DOP cook and so indistinguishable from an unknown variable, so it is
  excluded via CONTEXT_VARS.
- expandString reads backslashes as escapes. Convert os.sep to a
  slash before expanding.
- mkdir on `Path("$HIP/sim")` as is creates a `$HIP` folder in the current directory.
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import codeguard

MAX_SEQUENCE_FILES = 5000
"""Upper limit on cell files counted in one sequence. So the cache directory is not swept whole."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value differs every frame. If characters follow, it is a different variable ($FPS)."""

PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(f"(?:{FRAME_TOKENS.pattern})|(?:{PRINTF_TOKENS.pattern})")

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside the cook context. Outside, they are an empty string."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Separator to slash. Because expandString reads backslashes as escapes."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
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


def expand(raw: str | Path) -> str:
    """Expand Houdini variables. Unknown variables become an empty string (Houdini's behavior as is)."""
    text = _normalize(raw)
    return _expand_vars(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """Expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw))


def to_parm(raw: str | Path) -> str:
    """Raw text to put on a node parameter. Variables stay, separators become slashes."""
    text = _normalize(raw)
    # In a session with code execution off, a path containing backticks (HScript expressions) is not put on a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that resolve to an empty string. If empty, everything resolves."""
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
    """Whether every variable resolves. Call before writing - if not, it writes somewhere wrong."""
    names = unresolved_vars(raw)
    if names:
        listed = ", ".join(f"${name}" for name in names)
        raise ValueError(
            f"Cannot resolve path: {to_parm(raw)}. {listed} expands to an empty string "
            f"and vanishes from the path. Check the variable name or pass an absolute path."
        )


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """Expanded pattern with sequence tokens replaced by `*`. Only the pieces between tokens are expanded."""
    text = _normalize(raw)
    parts: list[str] = []
    last = 0
    for match in SEQUENCE_TOKENS.finditer(text):
        parts.append(globmod.escape(expand(text[last : match.start()])))
        parts.append("*")
        last = match.end()
    parts.append(globmod.escape(expand(text[last:])))
    return "".join(parts)


def resolve_files(raw: str | Path, limit: int = MAX_SEQUENCE_FILES) -> list[Path]:
    """Files a reference actually points to. For a sequence, counts only those that exist."""
    if not has_sequence_token(raw):
        target = to_path(raw)
        return [target] if target.is_file() else []
    found: list[Path] = []
    for hit in globmod.iglob(sequence_glob(raw)):
        path = Path(hit)
        if path.is_file():
            found.append(path)
            if len(found) >= limit:
                break
    return sorted(found)


def describe(raw: str | Path) -> dict[str, Any]:
    """Path bundle to put in a tool response. `path` is the canonical (raw) one."""
    entry: dict[str, Any] = {"path": to_parm(raw)}
    if has_sequence_token(raw):
        files = resolve_files(raw)
        entry["sequence"] = True
        entry["pattern"] = Path(sequence_glob(raw)).as_posix()
        entry["file_count"] = len(files)
        entry["exists"] = bool(files)
    else:
        resolved = to_path(raw)
        entry["resolved"] = resolved.as_posix()
        entry["exists"] = resolved.exists()
    missing = unresolved_vars(raw)
    if missing:
        entry["unresolved"] = missing
    return entry


def require_hfs_bin(name: str) -> Path:
    """Executable in `$HFS/bin`. shutil.which handles Windows' PATHEXT for us."""
    hfs = expand("$HFS")
    found = shutil.which(name, path=str(Path(hfs) / "bin")) if hfs else None
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({hfs or '$HFS is unset'}). "
            f"Check that the Houdini installation is intact."
        )
    return Path(found)
