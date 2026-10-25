r"""Path helpers (no tools): expand Houdini variables, sequence tokens, file checks.

Path code that each pack kept separately was gathered in one place (io, mat, render, hda, lop,
dop, chop, sop, vex, base). There are rules measured on Houdini 22.0.368 while merging.
Breaking them goes wrong silently - no exception is raised.

## Distinguish the raw form from the expanded form

The raw form (`$HIP/geo/wall.$F4.bgeo.sc`) is canonical. It is what the user gave, what gets set on a node
parameter, and it still resolves when the scene is moved to another machine. The expanded form
(`C:/Users/.../geo/wall.0012.bgeo.sc`) is made only at the moment the filesystem is actually touched.

    node parameters, hscript args    to_parm(raw)    keep variables, slashes
    re-setting gathered files        portable(raw)   fold an absolute path into $HIP/$JOB
    Python file ops, HOM calls       to_path(raw)    the expanded Path
    tool responses                   describe(raw)   both

## hou.text.expandString (measured)

- `~` is expanded to Houdini's `$HOME`. **It can differ from Python's Path.home()** -
  on Windows without a HOME environment variable (the usual case when launched from the Start menu), Houdini
  sets HOME to `Documents`. So mixing in `.expanduser()` splits the same `~`
  into two folders. Do not call expanduser outside this module.
- **It executes HScript expressions inside backticks.** It reaches shell commands through
  `system()`. So the string is not passed whole; only variable tokens are expanded one by one (_expand_vars). Backticks stay literal.
- It does not raise exceptions. **An unknown variable silently becomes an empty string.**
  `$NOPE/x` becomes `/x`, and `$HIP/a_$F_b.exr` reads `$F_b` as one variable and
  becomes `a_.exr`. unresolved_vars catches this.
- `$SF` is also an empty string. It has meaning only inside a DOP cook and cannot be told apart from an unknown
  variable, so it is excluded via CONTEXT_VARS.
- `$F4` is frozen to the current frame. `<UDIM>` is left unexpanded.
- **It reads backslashes as escapes.** `C:\tmp\$F4.exr` has `\$` become the literal character `$`,
  turning into `C:\tmp$F4.exr`, and the UNC `\\server\share` breaks into `\server\share`.
  So os.sep is converted to slashes before expanding.
- `$FPS` `$FSTART` `$FEND` exist. Treating anything starting with `$F` as a frame token
  would mistake `x.$FPS.txt` for a sequence.

## Does it accept a raw `$HIP` as is (measured)

    ROP parameter, slashes            accepted. mkpath=1 also creates the directory
    ROP parameter, backslashes        fails
    hou.hipFile.save / load           fails
    hou.ChopNode.saveClip             writes nothing, without an exception
    hscript chwrite, createDigitalAsset, hda.definitionsInFile   accepted

Some accept it, but you cannot memorize which do not. Always pass the expanded form to HOM.

`Path("$HIP/geo")` does not know variables. Running mkdir on it as is **creates a folder named
`$HIP` in the current directory.** write_cache and write_sim_cache actually did that.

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
"""Upper limit on files counted from one sequence. To avoid scanning a whole cache directory."""

MAX_SIBLINGS = 8
"""Number of other names in the same directory to show when reporting a missing file."""

# --------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""Variables whose value differs per frame. `$F` `$F4` `$FF` `$SF` `${F4}`.

If letters, digits or underscores follow, it is a different variable. Houdini reads the variable name
to the end (measured: `$F_b` is one variable, `$FPS` is 24).
"""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
"""Placeholder that resolves to a four-digit tile number (1001~)."""

TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
"""Placeholder that resolves to the shape `_u1_v1`. The number of digits is not fixed."""

PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)
"""All tokens whose value differs per frame or tile. Converted to globs to count the actual files."""

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""Variables that have a value only inside a cook context. Outside they are empty strings and cannot be told
apart from unknown variables. `$SF` was measured and the rest follow the DOP local variable docs."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


# --------------------------------------------------------------------------
# Raw / expanded
# --------------------------------------------------------------------------


def _normalize(raw: str | Path) -> str:
    """Make separators slashes. Strip surrounding whitespace.

    expandString reads backslashes as escapes and breaks the path (measured), so this must be
    applied before expanding. On platforms where os.sep is a slash nothing happens -
    there a backslash is a character that can be in a file name.
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def _expand_vars(text: str, frame: float | None = None) -> str:
    """Expand only variable tokens (`$HIP`, `${F4}`) one by one.

    Putting the string whole into expandString actually runs HScript expressions in backticks - it reaches shell
    commands through `system()` (measured). A path the model passed must not become an execution route (tools
    visible even in read-only sessions go through this function), so backticks are left literal. A leading
    `~` is `$HOME` as in Houdini (measured: only `~/x` and `~` are expanded; `a/~/b` and `~user` are left alone).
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

    An unknown variable becomes an empty string (as Houdini does). Where that fact matters,
    also check unresolved_vars.

    Args:
        raw: Raw path.
        frame: If given, expand at that frame. A token like `$F4` becomes that frame number.
    """
    text = _normalize(raw)
    if not text:
        return ""
    return _expand_vars(text, frame)


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """Expanded form to pass to the filesystem and HOM."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """Raw form to put into node parameters and hscript args. Variables kept, separators slashes.

    Putting a path with backslashes into a ROP parameter makes writing fail (measured).
    """
    text = _normalize(raw)
    # In sessions with code execution off, a path containing backticks (an HScript expression) is not
    # put into a parameter (codeguard).
    codeguard.check_text(f"The path {text!r}", text)
    return text


def collapse(path: str | Path) -> str:
    """Turn an expanded path back into a raw `$HIP` / `$JOB` form. A slash version if not applicable.

    hou.text.collapseCommonVars recognizes only slash paths (measured - it returns the backslash
    version unchanged). So pass it after normalizing.
    """
    return hou.text.collapseCommonVars(_normalize(path))


def portable(raw: str | Path) -> str:
    """Raw form to set on a parameter. Variables kept as is; an absolute path is folded into `$HIP`/`$JOB`.

    This is so it still resolves when the scene is moved to another machine. User-written variables
    (`$MYPROJ/tex`) are not touched - collapseCommonVars knows only `$HIP`/`$JOB`,
    so expanding and then folding again would lose that variable.
    """
    text = to_parm(raw)
    if _VAR.search(text):
        return text
    return collapse(text)


def unresolved_vars(raw: str | Path) -> list[str]:
    """Names of variables that resolve to an empty string. If empty, everything resolves.

    `$NOPE/cache/x.bgeo.sc` resolves to `/cache/x.bgeo.sc`. Used as is, it writes to the
    root. Block it with this before writing.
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
    """Expanded-form pattern with sequence tokens replaced by glob wildcards.

    Token replacement comes before expansion. Expanding first freezes `$F4` into the current frame number.
    Only the pieces between tokens are expanded and wrapped with glob.escape - a `[` in a directory name
    would be read as a glob character. UDIM matches only four digits.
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
    """The files one reference actually points to, and whether it is a sequence.

    If not a sequence, one file (an empty list if absent). If a sequence, only what actually exists is counted
    with a glob - even with missing frames mixed in, only the existing ones come out.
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
    """Path bundle to put in a tool response.

    `path` is canonical - it is what goes into the next tool and what gets set on a node parameter.
    `resolved` is the place actually seen on this machine, and is not a value
    to plug back into a parameter. In tool responses it goes under a key like `"file"` so it is not mixed
    with node paths.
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
    """Existence, size, modification time. Only exists=False if absent."""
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


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject is "file" or "directory"."""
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
    """Expanded form of an existing file. If absent, says what the problem is."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    raise _not_found(raw, resolved, "file")


def require_dir(raw: str | Path) -> Path:
    """Expanded form of an existing directory."""
    resolved = to_path(raw)
    if resolved.is_dir():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a file, not a directory.")
    raise _not_found(raw, resolved, "directory")


def require_resolved(raw: str | Path) -> None:
    """Whether all variables resolve. Call before writing - if they do not, it writes to the wrong place."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def require_absent(target: Path, overwrite: bool, what: str = "file") -> None:
    """Do not silently overwrite what already exists. The same convention as save_scene in base."""
    if target.exists() and not overwrite:
        raise ValueError(
            f"The {what} already exists: {target.as_posix()}. Pass overwrite=True to "
            f"overwrite it. This guard keeps other work from being overwritten silently."
        )


def prepare_output(
    raw: str | Path, overwrite: bool, frame: float | None = None
) -> Path:
    """Fix the output path and create the parent directory. Returns the expanded form.

    If any variable does not resolve, it is refused before anything is created.
    """
    require_resolved(raw)
    target = to_path(raw, frame)
    if not target.name:
        raise ValueError(
            f"No file name in: {to_parm(raw)!r}. Pass a file path, not a directory."
        )
    require_absent(target, overwrite)
    ensure_parent(target)
    return target


def ensure_parent(target: Path) -> None:
    """Create the parent directory of the expanded form. Does not run mkdir on the raw form as a Path."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the location is writable."
        ) from exc


def is_inside(child: Path, parent: Path) -> bool:
    """Whether child is under parent. Windows short names (PROGRA~1) are also resolved."""
    try:
        child.resolve().relative_to(parent.resolve())
    except (ValueError, OSError):
        return False
    return True


# --------------------------------------------------------------------------
# $HFS
# --------------------------------------------------------------------------


def hfs_bin(name: str) -> Path | None:
    """Executable in `$HFS/bin`. None if absent.

    shutil.which looks at PATHEXT on Windows and finds `.exe`. The extension is not
    attached by hand.
    """
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def require_hfs_bin(name: str) -> Path:
    """Executable in `$HFS/bin`. If absent, says what to check."""
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS is not set'}). "
            f"Check that the Houdini installation is intact."
        )
    return found


def run_hfs_tool(
    name: str, args: Sequence[str], timeout: float = 60.0
) -> dict[str, Any]:
    """Run a CLI in `$HFS/bin` and return the result. Never raises.

    Output is read as UTF-8. Reading with the locale default codec (cp949 on Korean Windows)
    garbles in decoding.
    """
    exe = hfs_bin(name)
    if exe is None:
        return {"available": False, "reason": f"{name} not found in $HFS/bin."}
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
    """Split a variable holding several paths, like `HOUDINI_PATH`.

    The separator differs per platform, so split with os.pathsep. `&` is Houdini's
    "default path slot" marker, not a path.
    """
    raw = hou.text.expandString(f"${variable}")
    return [Path(part) for part in raw.split(os.pathsep) if part and part != "&"]
