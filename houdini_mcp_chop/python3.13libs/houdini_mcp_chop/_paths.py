r"""Path helpers (no tools; not in TOOL_MODULES). Errors here reach the model.

A partial copy of `houdini_mcp_base.paths`. **Packs are fully independent of each other**
(the pack separation rules in CLAUDE.md) - base is not imported; only the functions this
pack actually uses were moved over as they are. The measured evidence and explanations of
the original are in its docstrings, so only brief notes are kept here. If the original
changes, this file has to be matched by hand - code duplication is allowed, but take care
that behavior does not diverge.

Only what this pack uses was moved: `expand`/`to_path`/`to_parm` (original vs expanded),
`ensure_parent`/`require_resolved` (preparation before writing), `require_file`/`describe`
(reading and responses), and sequence detection (`has_sequence_token`/`sequence_glob`/
`resolve_files`) - used when describe reports a clip sequence. `$HFS` tool execution,
`portable`/`collapse`, and `require_dir`/`require_absent`/`prepare_output` are not used by
this pack and were not moved.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import codeguard

MAX_SEQUENCE_FILES = 5000
"""Upper limit on the number of files counted for one sequence."""

MAX_SIBLINGS = 8
"""Number of other names in the same directory to show when reporting a missing file."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes per frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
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
"""Variables that have a value only inside a cook context. Outside they are empty strings, so they
cannot be told apart from unknown variables."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """Normalize separators to slashes. expandString reads backslashes as escapes (measured)."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str, frame: float | None = None) -> str:
    """Expand only variable tokens (`$HIP`, `${F4}`), one at a time.

    Passing the whole string to expandString really runs the HScript expressions inside backticks -
    it can reach the shell through `system()` (measured). A path passed by the model must not become an
    execution channel (tools that are visible even in a read-only session go through this function),
    so backticks are left literally. A leading `~` is `$HOME`, as in Houdini
    (measured: only `~/x` and `~` are expanded; `a/~/b` and `~user` are left alone).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]

    def one(match: re.Match[str]) -> str:
        if frame is None:
            return hou.text.expandString(match.group(0))
        return hou.text.expandStringAtFrame(match.group(0), float(frame))

    return _VAR.sub(one, text)


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Expand Houdini variables and a leading `~`. Backtick expressions are not expanded. Does not raise.

    Unknown variables become an empty string (Houdini behavior as is).

    Args:
        raw: The original path.
        frame: If given, expand at that frame.
    """
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text, frame)


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form to pass to the filesystem and HOM."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """The original to put into node parameters and hscript arguments. Variables kept, separators are slashes."""
    text = _normalize(raw)
    # In a session with code execution off, do not put a path containing backticks (an HScript expression) into a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """The expanded pattern with sequence tokens replaced by glob wildcards."""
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
    """The files a reference actually points to, and whether it is a sequence."""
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


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that expand to an empty string. If empty, all of them expand."""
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
    """The path bundle to put into a tool response. `path` is canonical, `resolved` is the actual location on this machine."""
    entry: dict[str, Any] = {"path": to_parm(raw)}
    if frame is None and has_sequence_token(raw):
        files, _ = resolve_files(raw)
        entry["sequence"] = True
        entry["pattern"] = Path(sequence_glob(raw)).as_posix()
        entry["file_count"] = len(files)
        entry["exists"] = bool(files)
    else:
        resolved = to_path(raw, frame)
        entry["resolved"] = resolved.as_posix()
        entry["exists"] = resolved.exists()
    missing_vars = unresolved_vars(raw)
    if missing_vars:
        entry["unresolved"] = missing_vars
    return entry


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} is empty and vanished from the path. Check the variable names."


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject is a noun such as "file" / "directory"."""
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Other entries in that directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    return ValueError(f"No such {subject}: {resolved.as_posix()}.{hint}")


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form of an existing file. If missing, say what the problem is."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    raise _not_found(raw, resolved, "file")


def require_resolved(raw: str | Path) -> None:
    """Whether all variables expand. Call before writing - if they do not, it writes to the wrong place."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def ensure_parent(target: Path) -> None:
    """Create the parent directory of the expanded form."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the location is writable."
        ) from exc
