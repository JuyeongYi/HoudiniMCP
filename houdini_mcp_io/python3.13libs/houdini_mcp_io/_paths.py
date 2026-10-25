r"""Path helpers (no tools; not listed in TOOL_MODULES).

Only the parts this pack uses were copied from `houdini_mcp_base.paths`. Packs are independent of each other,
so it does not import other tool packs (code duplication is allowed, tool duplication is not). The rules and measurements are
the same as in the base module docstring - only the gist is kept.

- The original text (`$HIP/geo/wall.$F4.bgeo.sc`) is canonical. Node parameters get the original text
  (`to_parm`), and the filesystem and HOM get the expanded form (`to_path`).
- `hou.text.expandString` does not raise exceptions. **An unknown variable quietly becomes an empty
  string.** It is blocked with `require_resolved` before writing.
- `expandString` reads backslashes as escapes. So before expanding, os.sep is
  turned into slashes (`_normalize`).
- `$FPS` `$FSTART` `$FEND` are not frame tokens. Starting with `$F` does not
  make something a sequence.
- `Path("$HIP/geo")` does not know variables. Do not make the original text into a Path and mkdir it.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import hou

from houdini_mcp import codeguard

MAX_SEQUENCE_FILES = 5000
"""Upper limit of files to count in one sequence. So as not to sweep a whole cache directory."""

# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes every frame. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)
"""All tokens whose value changes per frame/tile. Turned into a glob to count actual files."""

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are empty strings and cannot be told apart from unknown variables."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


# --------------------------------------------------------------------------
# Original text / expanded form
# --------------------------------------------------------------------------


def _normalize(raw: str | Path) -> str:
    """Separators to slashes, strip surrounding whitespace. Always goes through this before expanding."""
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
    """The original text to put in a node parameter. Variables kept, separators as slashes.

    Putting a path containing backslashes into a ROP parameter makes the write fail (measured).
    """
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


# --------------------------------------------------------------------------
# Sequences
# --------------------------------------------------------------------------


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """The expanded pattern with sequence tokens turned into glob wildcards.

    Token substitution comes before expansion. If expansion came first, `$F4` would be
    frozen into the current frame number.
    """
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
    """The files one reference actually points to, and whether it is a sequence."""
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


# --------------------------------------------------------------------------
# Responses and checks
# --------------------------------------------------------------------------


def file_stat(path: Path) -> dict[str, Any]:
    """Existence, size, modification time. Only exists=False if it does not exist."""
    try:
        info = path.stat()
    except OSError:
        return {"exists": False}
    return {
        "exists": True,
        "bytes": info.st_size,
        "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
    }


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} expanded to an empty string and vanished from the path. Check the variable names."


def require_resolved(raw: str | Path) -> None:
    """Whether all variables resolve. Called before writing - if they do not resolve, it writes to a wrong place."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def require_absent(target: Path, overwrite: bool, what: str = "file") -> None:
    """Do not silently overwrite what already exists."""
    if target.exists() and not overwrite:
        raise ValueError(
            f"The {what} already exists: {target.as_posix()}. Pass overwrite=True to "
            f"replace it (existing work is never overwritten silently)."
        )


def ensure_parent(target: Path) -> None:
    """Create the parent directory of the expanded form. Do not make the original text into a Path and mkdir it."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}). "
            f"Check that the path is writable."
        ) from exc


def prepare_output(
    raw: str | Path, overwrite: bool, frame: float | None = None
) -> Path:
    """Fix the output path and create the parent directory. Returns the expanded form."""
    require_resolved(raw)
    target = to_path(raw, frame)
    if not target.name:
        raise ValueError(
            f"No file name in {to_parm(raw)!r}. Pass a file path, not a directory."
        )
    require_absent(target, overwrite)
    ensure_parent(target)
    return target


# --------------------------------------------------------------------------
# $HFS
# --------------------------------------------------------------------------


def hfs_bin(name: str) -> Path | None:
    """The executable in `$HFS/bin`. None if absent. PATHEXT is handled by shutil.which."""
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def require_hfs_bin(name: str) -> Path:
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS not set'}). "
            f"Check that the Houdini installation is intact."
        )
    return found


def run_hfs_tool(
    name: str, args: Sequence[str], timeout: float = 60.0
) -> dict[str, Any]:
    """Run a CLI in `$HFS/bin` and return the result. Never raises.

    Output is read as UTF-8. Reading with the locale default codec (cp949 on Korean Windows)
    breaks in decoding.
    """
    exe = hfs_bin(name)
    if exe is None:
        return {"available": False, "reason": f"{name} is not in $HFS/bin."}
    try:
        proc = subprocess.run(
            [str(exe), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": True, "ok": False, "error": str(exc)}
    return {
        "available": True,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr.strip()[:2000],
    }
