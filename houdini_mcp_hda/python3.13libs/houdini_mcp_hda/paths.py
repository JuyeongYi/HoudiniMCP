r"""Path helpers; no tools here, so not listed in TOOL_MODULES.

This is `houdini_mcp_base.paths` copied into this pack. Packs must be fully
independent of each other (they do not import other packs), so it does not reference base and
carries it as is. If the content diverges from the original, each diverged to suit itself - they are not
merged back. There are rules measured in Houdini 22.0.368. Violating them is silently wrong -
no exception is raised.

## Distinguish the raw text from the expanded form

The raw text (`$HIP/geo/wall.$F4.bgeo.sc`) is the source of truth. It is what the user gave, what will be
set on a node parameter, and it resolves even if the scene is moved to another machine. The expanded form
(`C:/Users/.../geo/wall.0012.bgeo.sc`) is made only at the moment of actually touching the filesystem.

    node parameter, hscript argument      to_parm(raw)    keep variables, slashes
    re-attaching collected files          portable(raw)   if absolute, fold into $HIP/$JOB
    Python file operations, HOM calls     to_path(raw)    the expanded Path
    tool response                         describe(raw)   both

## hou.text.expandString (measured)

- `~` is expanded to Houdini's `$HOME`. **It can differ from Python's Path.home()** -
  on Windows, if the HOME environment variable is absent (the usual case when launched from the Start menu), Houdini
  takes HOME as `Documents`. So if `.expanduser()` is mixed in, the same `~`
  splits into two folders. expanduser is not called outside this module.
- **It runs HScript expressions inside backticks.** `system()` reaches shell commands. So the string is not
  put in whole; only variable tokens are expanded one at a time (_expand_vars). Backticks are left literally.
- It does not raise exceptions. **An unknown variable quietly becomes an empty string.**
  `$NOPE/x` becomes `/x`, and `$HIP/a_$F_b.exr` reads `$F_b` as one variable and
  becomes `a_.exr`. unresolved_vars catches this.
- `$SF` is also an empty string. It has meaning only inside a DOP cook and cannot be told apart from an unknown variable,
  so it is excluded via CONTEXT_VARS.
- `$F4` solidifies to the current frame. `<UDIM>` is left unexpanded.
- **It reads backslashes as escapes.** `C:\tmp\$F4.exr` has `\$` become a literal `$` and
  breaks into `C:\tmp$F4.exr`, and the UNC `\\server\share` breaks into `\server\share`.
  So os.sep is converted to a slash before expanding.
- There are `$FPS` `$FSTART` `$FEND`. If anything starting with `$F` were treated as a frame token,
  `x.$FPS.txt` would be mistaken for a sequence.

## Does it accept the raw `$HIP` as is (measured)

    ROP parameter, slashes             accepts. mkpath=1 also makes the directory
    ROP parameter, backslashes         fails
    hou.hipFile.save / load            fails
    hou.ChopNode.saveClip              writes nothing without an exception
    hscript chwrite, createDigitalAsset, hda.definitionsInFile   accepts

Some accept it, but you cannot memorize which do not. HOM is always given the expanded form.

`Path("$HIP/geo")` does not know variables. If mkdir is called on it as is, **a folder named
`$HIP` is created in the current directory.** write_cache and write_sim_cache actually did this.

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
"""Upper limit on files counted in one sequence. So the whole cache directory is not swept."""

MAX_SIBLINGS = 8
"""Number of other names in the same directory to show when reporting a missing file."""

# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value changes per frame. `$F` `$F4` `$FF` `$SF` `${F4}`.

If letters, digits or underscores follow, it is a different variable. Houdini reads the variable name to
the end (measured: `$F_b` is one variable, `$FPS` is 24).
"""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
"""A placeholder that resolves to a four-digit tile number (1001~)."""

TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
"""A placeholder that resolves to the shape `_u1_v1`. The number of digits is not fixed."""

PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)
"""All tokens whose value changes per frame/tile. Turned into globs to count the actual files."""

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are an empty string and cannot be
told apart from unknown variables. `$SF` was measured and the others follow the DOP local variable docs."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


# --------------------------------------------------------------------------
# Raw text / expanded form
# --------------------------------------------------------------------------


def _normalize(raw: str | Path) -> str:
    """Convert separators to slashes. Strip surrounding whitespace.

    expandString reads backslashes as escapes and mangles the path (measured), so this must
    always run before expansion. On platforms where os.sep is a slash nothing happens -
    there a backslash is a character that can be in a file name.
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str, frame: float | None = None) -> str:
    """Expand only the variable tokens (`$HIP`, `${F4}`), one at a time.

    If the whole string goes into expandString, HScript expressions inside backticks actually run - `system()` reaches the
    shell (measured). A path supplied by the model must not become an execution channel (tools visible even in
    a read-only session go through this function), so backticks are left literally. A leading `~` means `$HOME`, as in Houdini
    (measured: only `~/x` and `~` expand; `a/~/b` and `~user` are left alone).
    """
    if text == "~" or text.startswith("~/"):
        text = "$HOME" + text[1:]

    def one(match: re.Match[str]) -> str:
        if frame is None:
            return hou.text.expandString(match.group(0))
        return hou.text.expandStringAtFrame(match.group(0), float(frame))

    return _VAR.sub(one, text)


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Expand Houdini variables and a leading `~`. Backtick expressions are not expanded. Never raises.

    An unknown variable becomes an empty string (exactly Houdini's behavior). Where that fact
    must be known, also look at unresolved_vars.

    Args:
        raw: The raw path.
        frame: If given, expand at that frame. A token like `$F4` becomes that frame number.
    """
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text, frame)


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form to hand to the filesystem and HOM."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """Raw text to put into a node parameter and hscript argument. Variables as they are, separators slashes.

    Putting a path containing backslashes into a ROP parameter makes the write fail (measured).
    """
    text = _normalize(raw)
    # In a session with code execution off, a path containing backticks (an HScript expression) is not put into a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def collapse(path: str | Path) -> str:
    """Turn an expanded path back into raw `$HIP` / `$JOB` text. If it does not apply, the slash form.

    hou.text.collapseCommonVars recognizes only slash paths (measured - it returns the backslash form
    as is). So it is normalized before being passed.
    """
    return hou.text.collapseCommonVars(_normalize(path))


def portable(raw: str | Path) -> str:
    """Raw text to set on a parameter. Variables as they are; an absolute path is folded into `$HIP`/`$JOB`.

    The aim is that it resolves even if the scene is moved to another machine. A variable the user wrote
    (`$MYPROJ/tex`) is not touched - collapseCommonVars knows only `$HIP`/`$JOB`,
    so expanding and folding again would lose that variable.
    """
    text = to_parm(raw)
    if _VAR.search(text):
        return text
    return collapse(text)


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that expand to an empty string. If empty, all of them resolved.

    `$NOPE/cache/x.bgeo.sc` resolves to `/cache/x.bgeo.sc`. Used as it is, it would write to
    the root. This blocks that before writing.
    """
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

    Token substitution comes before expansion. If expanded first, `$F4` solidifies into the current frame number.
    Only the pieces between tokens are expanded and wrapped with glob.escape - because a `[` in a directory name
    would be read as a glob character. For UDIM only four digits are matched.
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
    """The files one reference actually points at, and whether it is a sequence.

    If not a sequence, one file (an empty list if absent). If a sequence, only those that actually exist
    are counted via glob - even if missing frames are mixed in, only those present come out.
    """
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


def describe(raw: str | Path, frame: float | None = None) -> dict[str, Any]:
    """The bundle of paths to put in a tool response.

    `path` is the source of truth - it is what goes into the next tool and what is set on a node parameter.
    `resolved` is the place actually seen on this machine, and is not a value to plug back into a parameter.
    In a tool response it is put under a key like `"file"` so it is not mixed up with node paths.
    """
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


def file_stat(path: Path) -> dict[str, Any]:
    """Existence, size, modification time. If absent, only exists=False."""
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
    return f" {listed} expanded to empty and vanished from the path. Check the variable names."


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject is "file" or "directory"."""
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Others in the same directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    return ValueError(f"No such {subject}: {resolved.as_posix()}.{hint}")


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """The expanded form of an existing file. If absent, explains what is wrong."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    raise _not_found(raw, resolved, "file")


def require_dir(raw: str | Path) -> Path:
    """The expanded form of an existing directory."""
    resolved = to_path(raw)
    if resolved.is_dir():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a file, not a directory.")
    raise _not_found(raw, resolved, "directory")


def require_resolved(raw: str | Path) -> None:
    """Whether all variables resolve. Call before writing - if they do not, it writes in the wrong place."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def require_absent(target: Path, overwrite: bool, what: str = "file") -> None:
    """Do not silently overwrite something that exists. Same convention as base's save_scene."""
    if target.exists() and not overwrite:
        raise ValueError(
            f"The {what} already exists: {target.as_posix()}. Pass overwrite=True to "
            f"replace it (this guard avoids silently overwriting someone's work)."
        )


def prepare_output(
    raw: str | Path, overwrite: bool, frame: float | None = None
) -> Path:
    """Settle the output path and create the parent directory. Returns the expanded form.

    If there is a variable that does not resolve, it is rejected before anything is created.
    """
    require_resolved(raw)
    target = to_path(raw, frame)
    if not target.name:
        raise ValueError(
            f"No file name in {to_parm(raw)!r}. Pass a file path, not a directory."
        )
    require_absent(target, overwrite)
    ensure_parent(target)
    return target


def ensure_parent(target: Path) -> None:
    """Create the parent directory of the expanded form. Do not make the raw text into a Path and mkdir it."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the path is writable."
        ) from exc


def is_inside(child: Path, parent: Path) -> bool:
    """Whether child is under parent. Windows short names (PROGRA~1) are also resolved before looking."""
    try:
        child.resolve().relative_to(parent.resolve())
    except (ValueError, OSError):
        return False
    return True


# --------------------------------------------------------------------------
# $HFS
# --------------------------------------------------------------------------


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


def require_hfs_bin(name: str) -> Path:
    """An executable in `$HFS/bin`. If absent, says what to check."""
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS unset'}). "
            f"Check that the Houdini installation is intact."
        )
    return found


def run_hfs_tool(
    name: str, args: Sequence[str], timeout: float = 60.0
) -> dict[str, Any]:
    """Run a CLI in `$HFS/bin` and return the result. Never raises.

    The output is read as UTF-8. Reading with the locale default codec (cp949 on a Korean Windows)
    breaks decoding.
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


def env_paths(variable: str) -> list[Path]:
    """Split a variable that holds several paths, like `HOUDINI_PATH`.

    The separator differs per platform, so it is split with os.pathsep. `&` is Houdini's
    "default path slot" marker, not a path.
    """
    raw = hou.text.expandString(f"${variable}")
    return [Path(part) for part in raw.split(os.pathsep) if part and part != "&"]
