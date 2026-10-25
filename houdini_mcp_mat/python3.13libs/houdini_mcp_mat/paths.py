r"""Path helpers. No tools - not listed in TOOL_MODULES.

Copied from `houdini_mcp_base.paths` only the parts this pack uses. Packs are independent, so they
do not import other tool packs (code duplication is allowed). The measured rules are the same as the original docstring.
Only the gist is carried over.

    node parameters, hscript args       to_parm(raw)    variables kept, slashes
    Python file ops, HOM calls          to_path(raw)    expanded Path

- hou.text.expandString turns **unknown variables silently into empty strings**.
    Guard against it with require_resolved before writing.
- **It reads backslashes as escapes.** So os.sep is converted to a slash before expanding.
- `<UDIM>` is left unexpanded. It is turned into a glob to count the actual tiles.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
from pathlib import Path

import hou

from houdini_mcp import codeguard

MAX_SEQUENCE_FILES = 5000
"""Upper limit on the number of files to count in one sequence."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes per frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
"""Placeholder that expands to a four-digit tile number (1001~)."""

TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
"""Placeholder that expands to the `_u1_v1` shape."""

PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)
"""All tokens whose value changes per frame / tile."""

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are empty strings and
indistinguishable from unknown variables."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Separators to slash. Nothing happens on platforms where os.sep is a slash."""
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
    """Expand Houdini variables and `~`. Unknown variables become empty strings."""
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text)


def to_path(raw: str | Path) -> Path:
    """Expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw))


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


def require_resolved(raw: str | Path) -> None:
    """Whether all variables expand. Call before writing - if they do not, it writes to the wrong place."""
    names = unresolved_vars(raw)
    if names:
        listed = ", ".join(f"${name}" for name in names)
        raise ValueError(
            f"Cannot resolve path: {to_parm(raw)}. {listed} is empty and vanished "
            f"from the path. Check the variable names."
        )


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
