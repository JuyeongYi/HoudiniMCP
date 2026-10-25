"""Scene file dependencies: list (with portability check), collect into one directory, remap paths.

**It does not scan parameter strings.** It uses `hou.fileReferences()`. Houdini
already knows which files it references, and references carrying expressions are in there
too. The five earlier implementations all iterated over parameters looking for values
ending in `.exr`, so they missed anything mixed with expressions, variables or UDIM.

The structure measured in 22.0.368 is a `(hou.Parm, unexpanded string)` pair.
`parm.eval()` gives the expanded path. But `$F4` is expanded **with the current frame**
and `<UDIM>` is not expanded. So "how many actually exist" requires turning the tokens
into a glob and counting (`_common.resolve_files`).

One thing is missing. `hou.fileReferences()` **leaves out files inside the Houdini
install ($HFS) entirely** - whether written as `$HFS/...` or as an absolute path
(confirmed by measurement). References to sample assets that ship with the install do
not show up in the dependency list. This is intended Houdini behavior (they come with
the install anyway); it also means such references are not followed when the scene is
delivered, which is worth knowing.

It lives in base because it is context-independent. It was originally in houdini_mcp_io,
and mat's list_textures was doing the same traversal for images only. They were merged -
the texture list is `list_dependencies(kinds=["Image"])`. Image **contents** (resolution,
channels, colorspace) are read by `image_info` in houdini_mcp_render.

The **verdict** on whether a scene can be moved to another machine (missing files,
baked-in absolute paths, references outside $HIP, empty sequences) is
`list_dependencies(check="portability")`. It absorbed the former validate_scene
tool - two tools were doing the same traversal separately.
"""

from __future__ import annotations

import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from . import paths, rop

def truncate(items: Iterable[Any], limit: int) -> tuple[list[Any], int]:
    """Cut the list to (items to show, total count). To avoid burning model context."""
    collected = list(items)
    return collected[:limit], len(collected)


OUTPUT_PARMS = frozenset(rop.OUTPUT_PARMS) | {"rendergallerysource"}
"""Parameters where the scene **writes**, not **reads**. The list lives in the rop module only.

`hou.fileReferences()` returns these too. Reporting an output path that has not been
rendered yet as a "missing file" would be a false alarm, so they are separated by role.
"""

ROP_ONLY_OUTPUT_PARMS = frozenset({"filename"})
"""Parameters that cannot be called outputs by name alone. They are outputs only when attached to a ROP node.

Measured in 22.0.368: `filename` is an output in Driver/alembic, Sop/rop_alembic and
Top/ropalembic, but in some 60 types including Cop/file, Cop2/file, Sop/heightfield_file,
Sop/gltf, Sop/lidarimport, Sop/attribfrommap and Vop/agent* it is a file that is **read**.
Treating it as an output by name alone would quietly drop these nodes' missing
input files from the audit.
"""


def is_output_parm(parm: hou.Parm | None) -> bool:
    """Is it a path parameter the scene writes. An ambiguous name counts as output only when the node is a ROP."""
    if parm is None or parm.name() not in OUTPUT_PARMS:
        return False
    if parm.name() not in ROP_ONLY_OUTPUT_PARMS:
        return True
    return is_rop_node(parm.node())


def is_rop_node(node: hou.Node) -> bool:
    """A ROP in a Driver network, or a ROP node placed in another context (rop_alembic, ropalembic)."""
    if isinstance(node, hou.RopNode) or node.type().category().name() == "Driver":
        return True
    # Strip the namespace and version: labs::rop_zibravdb_compress::1.0 -> rop_zibravdb_compress
    base = node.type().nameComponents()[2]
    return base.startswith("rop")

MAX_LISTED = 200
"""Upper limit on references in the response. For a large scene the list alone eats the context."""


# --------------------------------------------------------------------------
# Collecting references
# --------------------------------------------------------------------------


def parm_file_kind(parm: hou.Parm | None) -> str:
    """File kind declared by the parameter template. Image / Geometry / Otl / Usd ...

    It is the criterion for filtering with the kinds argument. To see only images, kinds=["Image"].
    """
    if parm is None:
        return "Unknown"
    template = parm.parmTemplate()
    if not isinstance(template, hou.StringParmTemplate):
        return "Unknown"
    try:
        return str(template.fileType()).rsplit(".", 1)[-1]
    except hou.Error:
        return "Unknown"


def reference_entry(parm: hou.Parm | None, raw: str) -> dict[str, Any]:
    """Turn one reference into a JSON-serializable shape. Also decides whether it exists."""
    node = parm.node() if parm is not None else None
    try:
        resolved = parm.eval() if parm is not None else paths.expand(raw)
    except hou.Error:
        # A reference with a broken expression. The fact that the value cannot be obtained is itself what to report.
        resolved = None

    files, is_sequence = paths.resolve_files(raw)
    entry: dict[str, Any] = {
        "node": node.path() if node is not None else None,
        "node_type": node.type().name() if node is not None else None,
        "comment": node.comment() if node is not None else None,
        "parm": parm.name() if parm is not None else None,
        "raw": raw,
        "resolved": resolved,
        "kind": parm_file_kind(parm),
        "role": "output" if is_output_parm(parm) else "input",
        "sequence": is_sequence,
    }
    if is_sequence:
        entry["pattern"] = paths.sequence_glob(raw)
        entry["file_count"] = len(files)
        entry["exists"] = bool(files)
        if files:
            entry.update(paths.file_stat(files[0]))
            entry["total_bytes"] = sum(
                (f.stat().st_size if f.is_file() else 0) for f in files
            )
    elif files:
        entry.update(paths.file_stat(files[0]))
    else:
        entry["exists"] = False
    return entry


FILECACHE_FRAGMENT_PARMS = frozenset({"basedir", "descriptivelabel", "cachedir", "cachename"})
"""Fragment parameters filecache uses to assemble the output path. They are directory or
file-name pieces, not files that are read. `hou.fileReferences()` returns basedir and
descriptivelabel (measured in 22.0.368), so every File Cache that has not been baked would
raise a "missing input file" false alarm. The real output, sopoutput, is an expression and does not appear in fileReferences."""


def _is_cache_fragment(parm: hou.Parm | None) -> bool:
    if parm is None or parm.name() not in FILECACHE_FRAGMENT_PARMS:
        return False
    return parm.node().type().nameComponents()[2] == "filecache"


def iter_references(kinds: Sequence[str] | None = None) -> Iterator[dict[str, Any]]:
    """All file references of the scene. Use kinds to filter by hou.fileType name."""
    wanted = {k.lower() for k in kinds} if kinds else None
    for parm, raw in hou.fileReferences():
        if not raw or _is_cache_fragment(parm):
            continue
        entry = reference_entry(parm, raw)
        if wanted is not None and entry["kind"].lower() not in wanted:
            continue
        yield entry


def resolved_files(entry: dict[str, Any]) -> list[Path]:
    """The files one reference actually points to."""
    files, _ = paths.resolve_files(entry["raw"])
    return files


# --------------------------------------------------------------------------
# list_dependencies
# --------------------------------------------------------------------------


FIX_HINTS = {
    "missing": (
        "The file does not exist. Check with probe_file that the path resolves correctly; "
        "if it was moved, fix all references at once with remap_paths."
    ),
    "absolute_path": (
        "A hard-coded absolute path. Replace it with remap_paths(find='<project dir>', "
        "replace='$HIP') so it also resolves on other machines."
    ),
    "outside_hip": (
        "References a file outside $HIP; moving only the scene file breaks it. Gather the "
        "files into the project with collect_dependencies and pass relink=True."
    ),
    "inside_houdini_install": (
        "A file inside the Houdini install ($HFS). It resolves wherever the same version is "
        "installed, but it is not included in a delivery."
    ),
    "empty_sequence": (
        "A sequence reference with no matching files. The cache may not be baked yet, or the "
        "frame padding ($F4 vs $F) may differ from the actual files."
    ),
}

SEVERITY = {
    "missing": 0,
    "empty_sequence": 1,
    "absolute_path": 2,
    "outside_hip": 3,
    "inside_houdini_install": 4,
}
"""Most painful on top. Missing file > empty sequence > absolute path > outside reference."""


def _portability(entries: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    """Portability verdict. Each problem comes with what to do about it (fixes)."""
    hip_path = Path(hou.hipFile.path())
    saved = hip_path.exists()
    issues: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for entry in entries:
        flags = portability_flags(entry)
        if not flags:
            continue
        for flag in flags:
            counts[flag] = counts.get(flag, 0) + 1
        issues.append({key: entry.get(key) for key in (
            "node", "node_type", "comment", "parm", "raw", "resolved", "kind")} | {"flags": flags})
    issues.sort(key=lambda i: min(SEVERITY.get(f, 9) for f in i["flags"]))
    shown, total = truncate(issues, max(1, limit))
    result: dict[str, Any] = {
        "saved": saved,
        "hip_dir": paths.expand("$HIP"),
        "issue_count": total,
        "blocking_count": counts.get("missing", 0) + counts.get("empty_sequence", 0),
        "portable": total == 0,
        "by_flag": dict(sorted(counts.items())),
        "fixes": {flag: FIX_HINTS[flag] for flag in sorted(counts) if flag in FIX_HINTS},
        "issues": shown,
        "issues_truncated": max(0, total - len(shown)),
    }
    if not saved:
        result["saved_note"] = (
            "The scene has not been saved yet, so $HIP is a temporary location. Re-check the "
            "outside_hip verdict after saving (save_scene)."
        )
    return result


@tool()
def list_dependencies(
    kinds: Sequence[str] | None = None,
    missing_only: bool = False,
    include_outputs: bool = False,
    limit: int = MAX_LISTED,
    check: Literal["none", "portability"] = "none",
) -> dict[str, Any]:
    """List every external file the scene references and check that it exists. Can also judge portability.

    Uses `hou.fileReferences()`, so references built by expressions are not missed.

    References containing $F4 or <UDIM> are expanded to a glob and **the actual number of
    files** is counted, not just the current frame.

    Output paths (a ROP's sopoutput, picture, ...) are left out by default: reporting a
    not-yet-rendered path as a missing file would be a false alarm.

    With `check="portability"` it judges whether the scene can move to another machine:
    missing files, hard-coded absolute paths without `$HIP`, references outside $HIP, empty
    sequences. Each problem comes with what to do about it (fixes). If the scene is unsaved,
    $HIP is a temporary location and the result says so first.

    Args:
        kinds: Filter by hou.fileType name: Geometry / Image / Otl / Usd / Alembic / Fbx /
            Hip / Directory / Any etc. Default: all. For textures only use ["Image"].
        missing_only: True to list only missing files.
        include_outputs: True to include output-path parameters as well.
        limit: Max number of entries in the list. Counts cover everything.
        check: none (list only) / portability (portability verdict with fixes).
    """
    entries = [
        e
        for e in iter_references(kinds)
        if include_outputs or e["role"] == "input"
    ]
    missing = [e for e in entries if not e.get("exists")]
    listed = missing if missing_only else entries

    by_kind: dict[str, int] = {}
    total_bytes = 0
    for entry in listed:
        by_kind[entry["kind"]] = by_kind.get(entry["kind"], 0) + 1
        total_bytes += entry.get("total_bytes", entry.get("bytes", 0) or 0)

    shown, total = truncate(listed, max(1, limit))
    result: dict[str, Any] = {
        "hip": hou.hipFile.path(),
        "count": total,
        "missing_count": len(missing),
        "by_kind": dict(sorted(by_kind.items())),
        "total_bytes": total_bytes,
        "references": shown,
        "truncated": max(0, total - len(shown)),
    }
    if check == "portability":
        result["portability"] = _portability(entries, limit)
    else:
        result["note"] = "For a portability verdict use check='portability'; for image contents use image_info (render package)."
    return result


# --------------------------------------------------------------------------
# collect_dependencies
# --------------------------------------------------------------------------


@tool()
@undoable("Collect scene dependencies")
def collect_dependencies(
    target_dir: str,
    kinds: Sequence[str] | None = None,
    overwrite: bool = False,
    relink: bool = False,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Gather the files the scene uses into one directory, optionally repointing the scene at it.

    Use it to move or deliver a scene. Sequences and UDIMs are gathered with **all their files**.

    Hard to undo, so dry_run is the default: review what would be copied, then call again
    with dry_run=False.

    Files with clashing names (same name in different directories) are refused rather than
    silently overwritten, since the gathered scene would quietly use the wrong texture.

    Args:
        target_dir: Directory to gather into. Created if missing.
        kinds: Filter by hou.fileType name. Default: all input references (images,
            geometry, HDAs, ...).
        overwrite: Overwrite when the target directory already has a file of the same name.
        relink: If True, after copying, repoint the scene's parameters at the new paths.
            Sequence tokens ($F4, <UDIM>) are preserved.
        dry_run: True (default) copies nothing and only returns the plan.
    """
    paths.require_resolved(target_dir)
    destination = paths.to_path(target_dir)
    entries = [e for e in iter_references(kinds) if e["role"] == "input"]

    plan: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    collisions: list[dict[str, Any]] = []
    claimed: dict[str, str] = {}
    total_bytes = 0

    for entry in entries:
        files = resolved_files(entry)
        if not files:
            missing.append({"node": entry["node"], "parm": entry["parm"], "raw": entry["raw"]})
            continue
        for source in files:
            name = source.name
            previous = claimed.get(name)
            if previous is not None and previous != source.as_posix():
                collisions.append({"name": name, "first": previous, "second": source.as_posix()})
                continue
            claimed[name] = source.as_posix()
            total_bytes += source.stat().st_size
            plan.append(
                {
                    "source": source.as_posix(),
                    "target": (destination / name).as_posix(),
                    "node": entry["node"],
                    "parm": entry["parm"],
                    "raw": entry["raw"],
                }
            )

    if collisions:
        names = ", ".join(sorted({c["name"] for c in collisions})[:5])
        raise ValueError(
            f"{len(collisions)} files have clashing names ({names}). Gathering them into one "
            f"directory would overwrite each other. Rename one side first, or split the "
            f"work into several calls by kinds."
        )

    result: dict[str, Any] = {
        "target_dir": destination.as_posix(),
        "dry_run": dry_run,
        "planned": len(plan),
        "missing": missing,
        "total_bytes": total_bytes,
        "files": plan[:MAX_LISTED],
        "truncated": max(0, len(plan) - MAX_LISTED),
    }
    if dry_run:
        result["note"] = (
            "Only the plan was returned. To actually copy, call again with dry_run=False."
        )
        return result

    destination.mkdir(parents=True, exist_ok=True)
    copied = 0
    skipped: list[str] = []
    for item in plan:
        source, target = Path(item["source"]), Path(item["target"])
        if target.exists() and not overwrite:
            skipped.append(target.as_posix())
            continue
        try:
            shutil.copy2(source, target)
        except OSError as exc:
            raise ValueError(
                f"Could not copy {source} to {target}: {exc} "
                f"Check disk space and permissions. {copied} files were copied so far."
            ) from exc
        copied += 1

    result["copied"] = copied
    result["skipped_existing"] = skipped[:MAX_LISTED]
    if skipped:
        result["skipped_count"] = len(skipped)
        result["skipped_note"] = (
            "Skipped because the target already has a file of the same name. Pass overwrite=True to overwrite."
        )

    if relink:
        result["relinked"] = _relink(entries, paths.portable(target_dir))
    return result


def _relink(entries: Sequence[dict[str, Any]], destination: str) -> list[dict[str, Any]]:
    """Redirect parameters to a directory where they were collected. Sequence tokens are preserved.

    Use the **file name of the raw text**, not the expanded path. That way `$F4` or
    `<UDIM>` survives and a sequence is still read as a sequence.

    The directory is raw text too (paths.portable). If an expanded absolute path were set,
    `$HIP` would be lost and the collected scene would break again the moment it is moved
    to another machine - defeating the purpose of collecting.
    """
    changes: list[dict[str, Any]] = []
    for entry in entries:
        if entry["parm"] is None or not entry.get("exists"):
            continue
        node = hou.node(entry["node"] or "")
        if node is None:
            continue
        parm = node.parm(entry["parm"])
        if parm is None:
            continue
        # Houdini file parameters are written with slashes regardless of platform, so that
        # a scene file opened on another OS resolves unchanged (same reason as hpath in
        # the package JSON). Path assembly itself is done by pathlib.
        new_raw = str(PurePosixPath(destination) / PurePosixPath(paths.to_parm(entry["raw"])).name)
        if new_raw == entry["raw"]:
            continue
        try:
            parm.set(new_raw)
        except hou.Error:
            # Skip locked parameters and parameters carrying expressions. Report what could not be fixed.
            changes.append({"node": entry["node"], "parm": entry["parm"], "failed": True})
            continue
        changes.append(
            {"node": entry["node"], "parm": entry["parm"], "from": entry["raw"], "to": new_raw}
        )
    return changes


# --------------------------------------------------------------------------
# remap_paths
# --------------------------------------------------------------------------


def _matching_form(find: str, raw: str) -> str | None:
    """The form in which find actually appears in raw. Found even if the separator direction differs.

    On Windows the same path is written as `C:\\proj\\tex` and also as `C:/proj/tex`.
    Comparing only the user-supplied form as a string misses the other entirely. So both
    forms are tried, and the **form that actually matched** is returned - that way the
    substitution does not touch the rest of the raw text.
    """
    for candidate in (find, find.replace("\\", "/"), find.replace("/", "\\")):
        if candidate and candidate in raw:
            return candidate
    return None


@tool()
@undoable("Remap file paths")
def remap_paths(
    find: str,
    replace: str,
    kinds: Sequence[str] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Replace part of file reference paths. Use it when moving a scene to another machine.

    It edits the **unexpanded raw value**. Editing the expanded path would freeze `$HIP`
    into an absolute path and make the scene non-portable. It also works the other way,
    turning an absolute path back into `$HIP`: find="C:/proj/castle", replace="$HIP".

    Path separator direction does not matter. Whether you pass `C:\\proj\\tex` or
    `C:/proj/tex`, both forms are searched, because on Windows the same path can appear in
    both forms in one scene.

    dry_run is the default: review what would change, then call again with dry_run=False.
    The real change is one undo step, so Ctrl+Z reverts it.

    Args:
        find: String to find. Part of a path is enough.
        replace: Replacement string. Houdini variables such as $HIP may be used as is.
        kinds: Filter by hou.fileType name. Default: all.
        dry_run: True (default) changes nothing and only returns the plan.
    """
    if not find:
        raise ValueError("find is empty. Pass the path fragment to replace.")

    changes: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for entry in iter_references(kinds):
        raw = entry["raw"]
        needle = _matching_form(find, raw)
        if needle is None:
            continue
        new_raw = raw.replace(needle, replace)
        if new_raw == raw:
            continue
        record = {
            "node": entry["node"],
            "parm": entry["parm"],
            "from": raw,
            "to": new_raw,
            "kind": entry["kind"],
            "new_exists": bool(paths.resolve_files(new_raw)[0]),
        }
        if not dry_run:
            node = hou.node(entry["node"] or "")
            parm = node.parm(entry["parm"]) if node is not None and entry["parm"] else None
            if parm is None:
                failures.append({**record, "reason": "Parameter not found."})
                continue
            try:
                parm.set(paths.to_parm(new_raw))
            except hou.Error as exc:
                failures.append({**record, "reason": str(exc)[:200]})
                continue
        changes.append(record)

    shown, total = truncate(changes, MAX_LISTED)
    result = {
        "find": find,
        "replace": replace,
        "dry_run": dry_run,
        "matched": total,
        "changed": 0 if dry_run else total,
        "still_missing": sum(1 for c in changes if not c["new_exists"]),
        "changes": shown,
        "truncated": max(0, total - len(shown)),
        "failures": failures,
    }
    if dry_run:
        result["note"] = (
            "Nothing was changed. To apply, call again with dry_run=False. "
            "If still_missing is not 0, the file does not exist at the new path either."
        )
    return result


# --------------------------------------------------------------------------
# Common judgments used by the portability verdict (used by list_dependencies(check="portability"))
# --------------------------------------------------------------------------


def portability_flags(entry: dict[str, Any]) -> list[str]:
    """Portability problems of one reference. An empty list means fine."""
    flags: list[str] = []
    raw = entry["raw"]
    resolved = entry.get("resolved")

    if not raw.startswith("$") and not raw.startswith("op:"):
        candidate = Path(raw)
        if candidate.is_absolute():
            flags.append("absolute_path")

    if resolved:
        target = Path(resolved)
        hip_dir = paths.to_path("$HIP")
        hfs_dir = paths.to_path("$HFS")
        if paths.is_inside(target, hfs_dir):
            flags.append("inside_houdini_install")
        elif not paths.is_inside(target, hip_dir):
            flags.append("outside_hip")

    if not entry.get("exists") and entry["role"] == "input":
        flags.append("missing")

    if paths.has_sequence_token(raw) and entry.get("file_count") == 0:
        flags.append("empty_sequence")

    return flags
