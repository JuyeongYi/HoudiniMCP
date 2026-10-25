r"""Path helpers. No tools.

Copied from houdini_mcp_base.paths only the parts this pack uses. Packs do not import
each other (pack independence principle - code duplication is allowed). The rules and the measurement
basis are the same as in base's paths module docstring. Only the gist:

- The original text (`$HIP/render/beauty.$F4.exr`) is the source of truth. The original text is set on node parameters
    (`to_parm`). The expanded form is made only when touching the filesystem (`to_path`).
- `hou.text.expandString` reads backslashes as escapes. Convert os.sep to a
    slash before expanding.
- Unknown variables silently become empty strings. Guard against it with `require_resolved` before writing.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
from pathlib import Path

import hou

from houdini_mcp import codeguard

MAX_SEQUENCE_FILES = 5000
MAX_SIBLINGS = 8

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes per frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
"""Placeholder that expands to a four-digit tile number (1001~)."""

TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Separators to slash. Because expandString reads backslashes as escapes."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str, frame: float | None = None) -> str:
    """Expand only variable tokens (`$HIP`, `${F4}`), one by one.

    Passing the whole string to expandString actually runs HScript expressions inside backticks - they reach
    shell commands through `system()` (measured). A path handed over by the model must not become an execution route (tools
    visible even to read-only sessions go through this function), so backticks are left as literal characters. A leading `~` is `$HOME`, as in Houdini
    (measured: only `~/x` and `~` are expanded; `a/~/b` and `~user` are left as is).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]

    def one(match: re.Match[str]) -> str:
        if frame is None:
            return hou.text.expandString(match.group(0))
        return hou.text.expandStringAtFrame(match.group(0), float(frame))

    return _VAR.sub(one, text)


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Expand Houdini variables and a leading `~`. Backtick expressions are not expanded. Does not raise exceptions."""
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text, frame)


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """Expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """Original text to put into a node parameter. Variables kept as they are, separators as slashes."""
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


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """Expanded-form pattern with sequence tokens replaced by glob wildcards. UDIM is only four digits."""
    text = _normalize(raw)
    parts: list[str] = []
    last = 0
    for match in SEQUENCE_TOKENS.finditer(text):
        parts.append(globmod.escape(expand(text[last : match.start()])))
        parts.append(_UDIM_GLOB if UDIM_TOKENS.fullmatch(match.group()) else "*")
        last = match.end()
    parts.append(globmod.escape(expand(text[last:])))
    return "".join(parts)


def resolve_files(
    raw: str | Path, limit: int = MAX_SEQUENCE_FILES
) -> tuple[list[Path], bool]:
    """The files one reference actually points at, and whether it is a sequence."""
    if not has_sequence_token(raw):
        target = to_path(raw)
        return ([target] if target.is_file() else []), False
    found: list[Path] = []
    for hit in globmod.iglob(sequence_glob(raw)):
        path = Path(hit)
        if path.is_file():
            found.append(path)
            if len(found) >= limit:
                break
    return sorted(found), True


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} is empty and vanished from the path. Check the variable names."


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """Expanded form of an existing file. If it does not exist, tell what the problem is."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Files in the same directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    raise ValueError(f"No such file: {resolved.as_posix()}.{hint}")


def require_resolved(raw: str | Path) -> None:
    """Whether all variables expand. Call before writing - if they do not, it writes to the wrong place."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve path: {to_parm(raw)}.{hint}")


def hfs_bin(name: str) -> Path | None:
    """Executable in `$HFS/bin`. None if missing. PATHEXT is handled by shutil.which."""
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def require_hfs_bin(name: str) -> Path:
    """Executable in `$HFS/bin`. If missing, tell what to check."""
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS not set'}). "
            f"Check that the Houdini installation is intact."
        )
    return found
