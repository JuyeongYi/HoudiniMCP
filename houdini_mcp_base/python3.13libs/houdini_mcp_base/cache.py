"""Tools to write, inspect and clear disk caches.

무거운 계산은 한 번 돌려 디스크에 굳혀 두고 다시 읽는 것이 낫다. File Cache
SOP 이 그 일을 하지만, 만들고 파라미터를 걸고 버튼을 누르고 파일이 생겼는지
확인하는 네 단계를 매번 밟아야 했다.

**되돌릴 수 없는 것을 명시적으로 요구한다.** 디스크 파일 삭제는 Undo 로
되돌아가지 않으므로 `scene.load_scene` 의 `discard_changes` 와 같은 방식으로
막는다 - `delete_files=True` 를 직접 줘야만 지운다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/SopNode.html
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Iterator

import hou

from houdini_mcp import tool, undoable

from . import paths, rop

CACHE_BASE = "filecache"
"""새로 만들 캐시 노드의 밑이름. 버전은 설치본에서 고른다(_cache_type)."""


def _cache_type() -> str:
    """이 Houdini 에 있는 File Cache SOP 중 최신 버전 이름.

    이름을 박아 두면 SideFX 가 filecache::3.0 을 내도 옛 버전을 만든다. 설치본의
    노드 타입에서 고른다(22.0.368 실측: filecache, filecache::2.0).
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

# 캐시로 볼 노드 타입들. 이름에 버전이 붙으므로 앞부분으로 본다.
CACHE_PREFIXES = ("filecache", "rop_geometry", "rop_alembic", "labs::filecache")

MAX_LIST = 60


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _stamp(epoch: float | None) -> str | None:
    """epoch 초를 읽을 수 있는 시각으로. 숫자만 주면 언제인지 알 수 없다."""
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _is_cache(node: hou.Node) -> bool:
    """캐시 노드인지. 타입 이름의 버전 접미사를 떼고 본다.

    File Cache HDA 안에는 rop_geometry 가 들어 있어서 그냥 훑으면 하나를 둘로
    센다. 잠긴 HDA 안쪽은 사용자가 다룰 대상이 아니므로 뺀다.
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
    """이 캐시 노드가 실제로 쓰는 파일 경로 파라미터(읽기용).

    filecache::2.0 의 `sopoutput` 은 식으로 filemethod 를 따라 `file`(explicit)
    또는 `cachedir/cachename`(constructed, 기본값)을 고른다. 기본값일 때 `file` 은
    쓰이지 않는 엉뚱한 경로라서 sopoutput 을 먼저 본다(실측).
    """
    return _find_parm(node, ("sopoutput", "file", "filename"))


def _explicit_parm(node: hou.Node) -> hou.Parm:
    """경로를 직접 걸 파라미터(쓰기용). filecache 는 `file` 에 걸고 filemethod 를
    explicit 으로 돌린다. sopoutput 은 식이라 덮어쓰면 안 된다."""
    return _find_parm(node, ("file", "sopoutput", "filename"))


def _output_pattern(node: hou.Node) -> str:
    """출력 경로의 원문. 원문이 식이면(filecache 의 sopoutput) 따라가는 file 의
    원문을, 그것도 아니면(constructed) 전개된 값을 준다."""
    parm = _output_parm(node)
    try:
        return parm.unexpandedString()
    except hou.OperationFailed:
        # 키프레임·식이 걸린 파라미터는 원문을 꺼낼 수 없다(실측).
        pass
    method = node.parm("filemethod")
    explicit = node.parm("file")
    if method is not None and explicit is not None and method.evalAsString() == "explicit":
        # sopoutput 이 chs('file') 을 따르는 중이다. 원문은 file 에 있다.
        try:
            return explicit.unexpandedString()
        except hou.OperationFailed:
            pass
    return parm.evalAsString()


def _output_file(node: hou.Node) -> dict[str, Any] | None:
    """출력 경로의 원문과 전개판."""
    try:
        return paths.describe(_output_pattern(node))
    except ValueError:
        return None


def _written_files(node: hou.Node, start: int, end: int) -> list[dict[str, Any]]:
    """캐시가 실제로 쓴 파일들. 프레임마다 경로가 달라질 수 있어 프레임별로 푼다."""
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
            # 사람이 읽을 것과 비교할 것을 둘 다 준다. epoch 숫자만 주면 언제인지
            # 알 수 없고, 문자열만 주면 노드 수정 시각과 비교할 수 없다.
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
        # 경로를 직접 주려면 filemethod 를 explicit 으로 돌려야 한다.
        method = cache.parm("filemethod")
        if method is not None:
            method.set("explicit")
        # 파라미터에는 원문을 건다. Path 로 만들어 넣으면 Windows 에서 역슬래시가
        # 되어 쓰기가 실패하고, 원문 그대로 mkdir 하면 현재 디렉토리에 `$HIP`
        # 폴더가 생긴다(둘 다 실측). 디렉토리는 전개판으로 만든다.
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
        # 우리 hython 프로세스에서 같은 execute 버튼을 누른다. 잡 파일이 남아
        # job_status 로 진행과 결과를 볼 수 있다(File Cache 의 자체 백그라운드
        # 버튼은 pid 도 로그도 남기지 않는다).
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

    # 입력이 다시 쿡돼야 하면 상류가 캐시를 구운 뒤로 달라졌다는 뜻이다.
    # 캐시 노드 자신은 늘 dirty 로 나오므로 입력 쪽을 본다(실측 확인).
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

    # 씬 파일과 캐시 파일은 둘 다 파일 시각이라 비교가 성립한다.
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
        # sopcache -c 가 SOP 쿡 결과 캐시를 비운다. hou 에는 해당 API 가 없다.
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
