"""Scene file dependencies: list (with portability check), collect into one directory, remap paths.

**파라미터 문자열을 훑지 않는다.** `hou.fileReferences()` 를 쓴다. Houdini 는
자기가 참조하는 파일을 이미 알고 있고, 식이 걸린 참조도 거기 들어 있다. 기존
구현 다섯은 전부 파라미터를 순회하며 `.exr` 로 끝나는 값을 찾는 식이라, 표현식·
변수·UDIM 이 섞이면 놓친다.

실측(22.0.368)으로 확인한 반환 구조는 `(hou.Parm, 미전개 문자열)` 쌍이다.
`parm.eval()` 이 전개된 경로를 준다. 다만 `$F4` 는 **현재 프레임으로** 전개되고
`<UDIM>` 은 전개되지 않는다. 그래서 "실제로 몇 장 있나"는 토큰을 글롭으로 바꿔
세야 한다(`_common.resolve_files`).

한 가지 빠지는 것이 있다. `hou.fileReferences()` 는 **Houdini 설치($HFS) 안의
파일을 아예 빼고 준다** — `$HFS/...` 로 쓰든 절대 경로로 쓰든 마찬가지다(실측
확인). 설치본에 딸린 샘플 에셋을 참조하면 의존성 목록에 나오지 않는다. 이는
Houdini 의 의도된 동작이고(어차피 설치본과 함께 온다), 대신 그런 참조는 씬을
납품할 때 따라가지 않는다는 뜻이므로 알고 있어야 한다.

컨텍스트를 가리지 않으므로 base 에 있다. 처음에는 houdini_mcp_io 에 있었고,
mat 의 list_textures 가 같은 순회를 이미지만 따로 하고 있었다. 합쳤다 - 텍스처
목록은 `list_dependencies(kinds=["Image"])` 다. 이미지 **내용**(해상도·채널·
컬러스페이스)은 houdini_mcp_render 의 `image_info` 가 읽는다.

씬을 다른 기계로 옮길 수 있는지의 **판정**(없는 파일, 박힌 절대 경로, $HIP 밖
참조, 빈 시퀀스)은 `list_dependencies(check="portability")` 다. 예전 validate_scene
툴을 흡수했다 - 같은 순회를 두 툴이 따로 하고 있었다.
"""

from __future__ import annotations

import shutil
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from . import paths, rop

def truncate(items: Iterable[Any], limit: int) -> tuple[list[Any], int]:
    """목록을 잘라 (보여줄 것, 전체 수) 로. 모델 컨텍스트를 태우지 않기 위해서."""
    collected = list(items)
    return collected[:limit], len(collected)


OUTPUT_PARMS = frozenset(rop.OUTPUT_PARMS) | {"rendergallerysource"}
"""씬이 **쓰는** 곳이지 **읽는** 곳이 아닌 파라미터. 목록은 rop 모듈 하나에 둔다.

`hou.fileReferences()` 는 이것도 함께 준다. 아직 렌더하지 않은 출력 경로를
"없는 파일"이라고 보고하면 거짓 경보가 되므로 role 로 갈라 둔다.
"""

ROP_ONLY_OUTPUT_PARMS = frozenset({"filename"})
"""이름만으로는 출력이라고 못 하는 파라미터. ROP 노드에 달렸을 때만 출력이다.

22.0.368 실측: `filename` 은 Driver/alembic, Sop/rop_alembic, Top/ropalembic 에서는
출력이지만 Cop/file, Cop2/file, Sop/heightfield_file, Sop/gltf, Sop/lidarimport,
Sop/attribfrommap, Vop/agent* 등 60여 타입에서는 **읽는** 파일이다. 이름만 보고
출력으로 치면 이 노드들의 없는 입력 파일이 감사에서 조용히 빠진다.
"""


def is_output_parm(parm: hou.Parm | None) -> bool:
    """씬이 쓰는 경로 파라미터인가. 애매한 이름은 노드가 ROP 일 때만 출력으로 본다."""
    if parm is None or parm.name() not in OUTPUT_PARMS:
        return False
    if parm.name() not in ROP_ONLY_OUTPUT_PARMS:
        return True
    return is_rop_node(parm.node())


def is_rop_node(node: hou.Node) -> bool:
    """Driver 네트워크의 ROP, 또는 다른 컨텍스트에 놓인 ROP 노드(rop_alembic, ropalembic)."""
    if isinstance(node, hou.RopNode) or node.type().category().name() == "Driver":
        return True
    # 네임스페이스와 버전을 떼고 본다: labs::rop_zibravdb_compress::1.0 -> rop_zibravdb_compress
    base = node.type().nameComponents()[2]
    return base.startswith("rop")

MAX_LISTED = 200
"""응답에 담을 참조 수 상한. 씬이 크면 목록만으로 컨텍스트가 탄다."""


# --------------------------------------------------------------------------
# 참조 수집
# --------------------------------------------------------------------------


def parm_file_kind(parm: hou.Parm | None) -> str:
    """파라미터 템플릿이 선언한 파일 종류. Image / Geometry / Otl / Usd ...

    kinds 인자로 거르는 기준이다. 이미지만 보려면 kinds=["Image"].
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
    """참조 하나를 JSON 으로 낼 수 있는 모양으로. 존재 여부까지 판정한다."""
    node = parm.node() if parm is not None else None
    try:
        resolved = parm.eval() if parm is not None else paths.expand(raw)
    except hou.Error:
        # 식이 깨진 참조. 값을 못 구한다는 사실 자체가 보고할 내용이다.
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
"""filecache 가 출력 경로를 조립하는 조각 파라미터. 디렉토리나 파일 이름 조각이지
읽는 파일이 아니다. `hou.fileReferences()` 가 basedir·descriptivelabel 을 주므로
(22.0.368 실측) 굽지 않은 File Cache 마다 '없는 입력 파일' 거짓 경보가 난다.
실제 출력인 sopoutput 은 식이라 fileReferences 에 나오지 않는다."""


def _is_cache_fragment(parm: hou.Parm | None) -> bool:
    if parm is None or parm.name() not in FILECACHE_FRAGMENT_PARMS:
        return False
    return parm.node().type().nameComponents()[2] == "filecache"


def iter_references(kinds: Sequence[str] | None = None) -> Iterator[dict[str, Any]]:
    """씬의 모든 파일 참조. kinds 로 hou.fileType 이름을 걸러낼 수 있다."""
    wanted = {k.lower() for k in kinds} if kinds else None
    for parm, raw in hou.fileReferences():
        if not raw or _is_cache_fragment(parm):
            continue
        entry = reference_entry(parm, raw)
        if wanted is not None and entry["kind"].lower() not in wanted:
            continue
        yield entry


def resolved_files(entry: dict[str, Any]) -> list[Path]:
    """참조 하나가 실제로 가리키는 파일들."""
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
"""가장 아픈 것이 위로 오게. 없는 파일 > 빈 시퀀스 > 절대 경로 > 밖 참조."""


def _portability(entries: list[dict[str, Any]], limit: int) -> dict[str, Any]:
    """이식성 판정. 문제마다 무엇을 하면 되는지(fixes)를 함께 준다."""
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
    """파라미터를 모아 둔 디렉토리로 돌린다. 시퀀스 토큰은 보존한다.

    전개된 경로가 아니라 **원문의 파일 이름**을 쓴다. 그래야 `$F4` 나 `<UDIM>` 이
    살아남아 시퀀스가 계속 시퀀스로 읽힌다.

    디렉토리도 원문이다(paths.portable). 전개된 절대 경로를 걸면 `$HIP` 을 잃어
    모아 놓은 씬을 다른 기계로 옮기는 순간 다시 깨진다 - 모으는 목적이 사라진다.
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
        # Houdini 파일 파라미터는 플랫폼을 가리지 않고 슬래시로 쓴다. 씬 파일이
        # 다른 OS 에서 열려도 그대로 풀리게 하기 위해서다(패키지 JSON 의 hpath 와
        # 같은 이유). 경로 조립 자체는 pathlib 이 한다.
        new_raw = str(PurePosixPath(destination) / PurePosixPath(paths.to_parm(entry["raw"])).name)
        if new_raw == entry["raw"]:
            continue
        try:
            parm.set(new_raw)
        except hou.Error:
            # 잠긴 파라미터나 식이 걸린 파라미터는 건너뛴다. 무엇을 못 고쳤는지 알린다.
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
    """raw 안에서 find 가 실제로 나타나는 형태. 구분자 방향이 달라도 찾는다.

    Windows 에서는 같은 경로가 `C:\\proj\\tex` 로도 `C:/proj/tex` 로도 쓰인다.
    사용자가 준 한쪽만 문자열 비교하면 나머지를 통째로 놓친다. 그래서 두 형태를
    모두 시도하고, **실제로 맞은 형태**를 돌려준다 — 그래야 치환이 원문의 나머지
    부분을 건드리지 않는다.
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
# 이식성 판정에 쓰는 공통 판단 (list_dependencies(check="portability") 가 쓴다)
# --------------------------------------------------------------------------


def portability_flags(entry: dict[str, Any]) -> list[str]:
    """참조 하나의 이식성 문제. 빈 목록이면 괜찮다."""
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
