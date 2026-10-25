"""Tools to write, inspect and clear disk caches.

Heavy computation is better run once, frozen to disk and read back. The File Cache
SOP does that, but each time you had to go through four steps: create it, set parameters, press the button and
check that the file was produced.

**Irreversible things are explicitly required.** Deleting disk files is not reverted by Undo,
so it is blocked the same way as `discard_changes` of `scene.load_scene` -
files are deleted only when `delete_files=True` is given directly.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/SopNode.html
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

import hou

from houdini_mcp import tool, undoable

from . import paths, rop

CACHE_BASE = "filecache"
"""Base name for a newly created cache node. The version is chosen from the installation (_cache_type)."""


def _cache_type() -> str:
    """Name of the latest version of the File Cache SOP in this Houdini.

    If the name is hard-coded, an old version is created even when SideFX ships filecache::3.0. It is
    chosen from the installed node types (measured on 22.0.368: filecache, filecache::2.0).
    """
    types = hou.sopNodeTypeCategory().nodeTypes()
    found = [name for name in types if name.split("::")[0] == CACHE_BASE and not types[name].hidden()]
    if not found:
        found = [name for name in types if name.split("::")[0] == CACHE_BASE]
    if not found:
        raise ValueError(
            "This Houdini has no File Cache SOP (filecache). Find a usable cache node with "
            "list_node_types(query='cache'), create it with create_node, then pass it as source."
        )

    def version(name: str) -> tuple[float, ...]:
        parts = name.split("::")
        try:
            return tuple(float(x) for x in parts[-1].split(".")) if len(parts) > 1 else (0.0,)
        except ValueError:
            return (0.0,)

    return max(found, key=version)

# Node types treated as caches. The name carries a version, so match by prefix.
CACHE_PREFIXES = ("filecache", "rop_geometry", "rop_alembic", "labs::filecache")

MAX_LIST = 60


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _stamp(epoch: float | None) -> str | None:
    """epoch seconds as a readable time. A bare number does not say when."""
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _is_cache(node: hou.Node) -> bool:
    """Whether it is a cache node. Strips the version suffix of the type name.

    The File Cache HDA contains rop_geometry, so a plain scan counts one as two.
    The inside of a locked HDA is not something the user handles, so it is excluded.
    """
    if node.isInsideLockedHDA():
        return False
    base = node.type().name().split("::", 1)[0]
    return any(base == p.split("::", 1)[0] for p in CACHE_PREFIXES)


def _walk(root: hou.Node, depth: int) -> Iterator[hou.Node]:
    stack: list[tuple[hou.Node, int]] = [(c, 1) for c in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node
        seen += 1
        if seen >= 2000:
            return
        if level < depth:
            stack.extend((c, level + 1) for c in node.children())


def _find_parm(node: hou.Node, names: tuple[str, ...]) -> hou.Parm:
    for name in names:
        parm = node.parm(name)
        if parm is not None:
            return parm
    raise ValueError(
        f"No output path parameter found on {node.path()} ({node.type().name()}). "
        f"Find its name with list_parms and set it directly with set_parms."
    )


def _output_parm(node: hou.Node) -> hou.Parm:
    """The file path parameter this cache node actually uses (for reading).

    `sopoutput` of filecache::2.0 chooses by expression, following filemethod, `file` (explicit)
    or `cachedir/cachename` (constructed, the default). By default `file` is an unrelated path that
    is not used, so sopoutput is looked at first (measured).
    """
    return _find_parm(node, ("sopoutput", "file", "filename"))


def _explicit_parm(node: hou.Node) -> hou.Parm:
    """The parameter to set a path directly (for writing). For filecache, set `file` and turn filemethod
    to explicit. sopoutput is an expression and must not be overwritten."""
    return _find_parm(node, ("file", "sopoutput", "filename"))


def _output_pattern(node: hou.Node) -> str:
    """The raw output path. If the raw value is an expression (sopoutput of filecache), give the raw
    value of the file it follows; otherwise (constructed) give the expanded value."""
    parm = _output_parm(node)
    try:
        return parm.unexpandedString()
    except hou.OperationFailed:
        # The raw value cannot be extracted from a parameter with keyframes or an expression (measured).
        pass
    method = node.parm("filemethod")
    explicit = node.parm("file")
    if method is not None and explicit is not None and method.evalAsString() == "explicit":
        # sopoutput is following chs('file'). The raw value is in file.
        try:
            return explicit.unexpandedString()
        except hou.OperationFailed:
            pass
    return parm.evalAsString()


def _output_file(node: hou.Node) -> dict[str, Any] | None:
    """The raw output path and the expanded version."""
    try:
        return paths.describe(_output_pattern(node))
    except ValueError:
        return None


def _written_files(node: hou.Node, start: int, end: int) -> list[dict[str, Any]]:
    """The files the cache actually wrote. The path can differ per frame, so resolve per frame."""
    parm = _output_parm(node)
    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    for frame in range(int(start), int(end) + 1):
        try:
            raw = parm.evalAtFrame(frame)
        except hou.OperationFailed:
            continue
        if raw in seen:
            continue
        seen.add(raw)
        target = Path(raw)
        entry: dict[str, Any] = {"frame": frame, "path": target.as_posix(), "exists": target.exists()}
        if entry["exists"]:
            stat = target.stat()
            entry["bytes"] = stat.st_size
            # Give both what a person reads and what is compared. An epoch number alone does not say when,
            # and a string alone cannot be compared with the node modification time.
            entry["modified"] = _stamp(stat.st_mtime)
            entry["modified_epoch"] = stat.st_mtime
        files.append(entry)
        if len(files) >= MAX_LIST:
            break
    return files


@tool()
@undoable("Write cache")
def write_cache(
    source: str,
    comment: str,
    file_path: str | None = None,
    frame_start: float | None = None,
    frame_end: float | None = None,
    name: str | None = None,
    background: bool = False,
) -> dict[str, Any]:
    """Bake geometry to a disk cache (File Cache SOP) and verify that the files were written.

    Choosing a write path: keep a cache node in the scene and read it back = this tool;
    a ROP node already exists, or other outputs such as renders/Alembic/USD = `run_rop`;
    a one-off interchange file export = the export tools (io package); a DOP simulation =
    the cache tools of the dop package.

    If source is already a cache node it is re-baked. Otherwise a new File Cache SOP is
    created and wired below it. Name the node for what it bakes (`wall_geo_cache`, not `cache1`).

    Without a frame range only the current frame is baked. Pass a range for anything that
    varies over time, such as simulations.

    Baking can take long. The result lists the real file paths and sizes; a 0-byte or
    missing file means something went wrong.

    Args:
        source: SOP path to bake, or the path of an existing cache node.
        comment: What this cache is. Required. Stored in the scene, so write it in English.
            Example: "Baked wall geometry, 1.2M points"
        file_path: File path to write. Omit to let Houdini choose one under $HIP/geo.
        frame_start: First frame. Omit to bake only the current frame.
        frame_end: Last frame.
        name: Node name when creating a new one. Descriptive of its role, in English.
        background: True hands a scene snapshot to a separate hython process to bake. Use it
            for long ranges, which would hit the main-thread time limit (120 s by default) in the foreground.
            The scene must have been saved once, and the user's scene file is not overwritten.
            The call does not wait for completion; check with job_status(job) or cache_status.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Describe what this cache is."
        )
    if file_path:
        paths.require_resolved(file_path)

    node = _require(source)
    created = False
    if _is_cache(node):
        cache = node
    else:
        parent = node.parent()
        if parent is None:
            raise ValueError(f"Cannot create a cache: the parent of {source} was not found.")
        cache_type = _cache_type()
        try:
            cache = parent.createNode(cache_type, node_name=name)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not create {cache_type} inside {parent.path()} ({exc}). "
                f"Pass a node inside a SOP network as source."
            ) from exc
        cache.setFirstInput(node)
        created = True

    cache.setComment(comment.strip())
    cache.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    if file_path:
        # To give a path directly, filemethod must be turned to explicit.
        method = cache.parm("filemethod")
        if method is not None:
            method.set("explicit")
        # Set the raw value on the parameter. Building it with Path turns into backslashes on Windows
        # and writing fails, and mkdir on the raw value creates a `$HIP` folder in the current directory
        # (both measured). The directory is made from the expanded version.
        if not paths.has_sequence_token(PurePosixPath(paths.to_parm(file_path)).parent):
            paths.ensure_parent(paths.to_path(file_path))
        _explicit_parm(cache).set(paths.to_parm(file_path))

    trange = cache.parm("trange")
    if frame_start is not None or frame_end is not None:
        start = hou.frame() if frame_start is None else float(frame_start)
        end = start if frame_end is None else float(frame_end)
        if end < start:
            raise ValueError(f"frame_end is less than frame_start: {start} to {end}")
        if trange is not None:
            trange.set("normal")
        for parm_name, value in (("f1", start), ("f2", end)):
            parm = cache.parm(parm_name)
            if parm is not None:
                parm.deleteAllKeyframes()
                parm.set(value)
    else:
        start = end = hou.frame()
        if trange is not None:
            trange.set("off")

    execute = cache.parm("execute")
    if execute is None:
        raise ValueError(
            f"{cache.path()} has no execute button. This type cannot be baked with write_cache. "
            f"If it is a ROP, use run_rop."
        )
    if background:
        # Press the same execute button in our hython process. A job file remains,
        # so progress and result can be seen with job_status (the File Cache's own background
        # button leaves neither a pid nor a log).
        expected = [f["path"] for f in _written_files(cache, start, end)]
        job = rop.launch(
            cache, f"cache {cache.path()}", button="execute", kind="cache", expected=expected
        )
        return {
            "path": cache.path(),
            "created": created,
            "comment": cache.comment(),
            "frame_start": start,
            "frame_end": end,
            "file": _output_file(cache),
            "expected_files": expected[:MAX_LIST],
            "background": True,
            "job": job,
        }
    try:
        execute.pressButton()
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not bake the cache: {cache.path()} ({exc}). Check upstream errors "
            f"with node_errors."
        ) from exc

    files = _written_files(cache, start, end)
    written = [f for f in files if f["exists"]]
    result: dict[str, Any] = {
        "path": cache.path(),
        "created": created,
        "comment": cache.comment(),
        "frame_start": start,
        "frame_end": end,
        "file": _output_file(cache),
        "files": files,
        "written_count": len(written),
        "total_bytes": sum(f.get("bytes", 0) for f in written),
        "background": False,
    }
    errors = [e for e in cache.errors() if e.strip()]
    if errors:
        result["errors"] = [e[:1200] for e in errors[:5]]
    if not written:
        result["warning"] = (
            "No file was created. Check that you have write permission for the path "
            "and that the input geometry is not empty."
        )
    return result


@tool()
def list_caches(root: str = "/", depth: int = 5) -> dict[str, Any]:
    """Find every cache node in the scene.

    Use it to survey what is baked and where it is written. For the state of one cache
    use `cache_status`.

    Args:
        root: Path to start scanning from.
        depth: How many levels of sub-networks to descend into.
    """
    scope = _require(root)
    found = []
    for node in _walk(scope, depth):
        if not _is_cache(node):
            continue
        entry: dict[str, Any] = {
            "path": node.path(),
            "type": node.type().name(),
            "comment": node.comment(),
        }
        try:
            entry["file"] = _output_parm(node).evalAsString()
        except ValueError:
            entry["file"] = None
        load = node.parm("loadfromdisk")
        if load is not None:
            entry["loading_from_disk"] = bool(load.eval())
        found.append(entry)
        if len(found) >= MAX_LIST:
            break
    return {"root": scope.path(), "count": len(found), "caches": found}


@tool()
def cache_status(path: str) -> dict[str, Any]:
    """Check whether a cache exists and whether it is stale.

    Staleness is judged by the **input node's `needsToCook()`**: False right after baking,
    True once upstream changes - Houdini's own dependency tracking, so it is reliable.

    Node `modificationTime()` is not used (it runs ahead of wall-clock time and cannot be
    compared with file mtimes). Instead the result also says whether the scene file was
    saved after the cache - both are file times, so the comparison is valid.

    State values: none / partial / stale / present (no input wired, staleness unknown) / up_to_date.

    Args:
        path: Cache node path.
    """
    node = _require(path)
    if not _is_cache(node):
        raise ValueError(
            f"{path} is not a cache node ({node.type().name()}). "
            f"Find the scene's cache nodes with list_caches."
        )

    trange = node.parm("trange")
    if trange is not None and trange.evalAsString() == "normal":
        start = node.parm("f1").eval() if node.parm("f1") else hou.frame()
        end = node.parm("f2").eval() if node.parm("f2") else start
    else:
        start = end = hou.frame()

    files = _written_files(node, start, end)
    written = [f for f in files if f["exists"]]
    newest = max((f["modified_epoch"] for f in written), default=None)

    # If the input must cook again, it changed after upstream baked the cache.
    # The cache node itself always shows dirty, so look at the input side (confirmed by measurement).
    inputs = node.inputs()
    source = inputs[0] if inputs and inputs[0] is not None else None
    stale = source.needsToCook() if source is not None else None

    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "file_pattern": _output_pattern(node),
        "frame_start": start,
        "frame_end": end,
        "expected_files": len(files),
        "written_count": len(written),
        "missing": [f["path"] for f in files if not f["exists"]][:MAX_LIST],
        "total_bytes": sum(f.get("bytes", 0) for f in written),
        "newest_file_modified": _stamp(newest),
        "input": source.path() if source is not None else None,
        "input_needs_cook": stale,
    }

    # The scene file and the cache file both have file times, so the comparison holds.
    hip = Path(hou.hipFile.path())
    if hip.exists() and newest is not None:
        hip_modified = hip.stat().st_mtime
        result["scene_modified"] = _stamp(hip_modified)
        result["scene_saved_after_cache"] = hip_modified > newest

    if not written:
        result["state"] = "none"
        result["advice"] = "Bake it with write_cache."
    elif len(written) < len(files):
        result["state"] = "partial"
        result["advice"] = "Some frames are missing. Re-bake with write_cache."
    elif stale:
        result["state"] = "stale"
        result["advice"] = (
            f"{result['input']} changed after the cache was baked. "
            f"Re-bake with write_cache."
        )
    elif source is None:
        result["state"] = "present"
        result["advice"] = (
            "No input is connected, so staleness cannot be judged. The files exist."
        )
    else:
        result["state"] = "up_to_date"
    return result


@tool(writes=True)
def clear_cache(
    path: str | None = None, memory: bool = True, delete_files: bool = False
) -> dict[str, Any]:
    """Clear caches. Memory and disk are handled separately.

    The **memory cache** (`memory=True`) holds Houdini's cook results. Clearing it is safe
    because it just re-cooks; use it when memory runs low.

    **Disk files** (`delete_files=True`) cannot be undone: no Undo, no recycle bin. So it
    defaults to False and must be enabled explicitly, together with a path naming the
    cache. There is deliberately no way to delete every cache file in the scene at once.

    Args:
        path: Cache node whose disk files to delete. Used together with delete_files.
        memory: Clear Houdini's memory cache.
        delete_files: **Permanently delete** the disk files of the cache that path points to.
    """
    result: dict[str, Any] = {}

    if memory:
        # sopcache -c clears the SOP cook result cache. hou has no corresponding API.
        out, err = hou.hscript("sopcache -c")
        result["memory_cleared"] = True
        if out and out.strip():
            result["memory_output"] = out.strip()[:500]
        if err and err.strip():
            result["memory_error"] = err.strip()[:500]

    if not delete_files:
        if path:
            result["note"] = (
                f"Disk files of {path} were not deleted. To delete them pass "
                f"delete_files=True - this cannot be undone."
            )
        return result

    if not path:
        raise ValueError(
            "delete_files=True requires path. Name the cache whose files to delete; "
            "there is no way to delete every cache file in the scene at once."
        )

    node = _require(path)
    if not _is_cache(node):
        raise ValueError(f"{path} is not a cache node ({node.type().name()}). Find caches with list_caches.")

    trange = node.parm("trange")
    if trange is not None and trange.evalAsString() == "normal":
        start = node.parm("f1").eval() if node.parm("f1") else hou.frame()
        end = node.parm("f2").eval() if node.parm("f2") else start
    else:
        start = end = hou.frame()

    deleted: list[str] = []
    failed: list[dict[str, str]] = []
    for entry in _written_files(node, start, end):
        if not entry["exists"]:
            continue
        target = Path(entry["path"])
        try:
            target.unlink()
        except OSError as exc:
            failed.append({"path": target.as_posix(), "why": str(exc)})
            continue
        deleted.append(target.as_posix())

    result["path"] = node.path()
    result["deleted"] = deleted
    result["deleted_count"] = len(deleted)
    if failed:
        result["failed"] = failed
    return result
