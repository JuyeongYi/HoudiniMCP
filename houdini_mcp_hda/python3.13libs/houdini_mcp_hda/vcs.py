"""Expand an HDA into a Git-friendly directory and collapse it back.

바이너리 `.hda` 한 덩어리는 diff 가 안 되고, 두 사람이 같은 에셋을 고치면 머지가
불가능하다. `hou.hda.expandToDirectory` 는 정의마다 디렉토리를, 섹션마다 파일을
만든다. 여기까지는 기존 구현에 없는 개념이다.

**그런데 펼치기만 해서는 부족하다.** 실측으로 확인한 것:

- 기본 저장은 내용물을 압축해 `Contents.gz` 로 넣는다. 펼쳐도 이 파일은 gzip
  덩어리라 아무것도 읽히지 않는다 — 정작 노드 그래프가 들어 있는 파일이 그것이다.
- `HDAOptions.setCompressContents(False)` 로 저장하면 섹션이 `Contents` 가 되어
  **내용이 아스키로 읽힌다**. 그래서 `expand_hda` 는 기본으로 이것을 먼저 한다.
  다만 이 파일에는 블록 구분용 NUL 바이트가 섞여 있어 Git 은 여전히 바이너리로
  분류한다(`git diff --text` 나 `.gitattributes` 로 텍스트 취급하면 읽힌다).
- 정작 리뷰에서 봐야 하는 것 — 파라미터 인터페이스(`DialogScript`), 콜백
  스크립트(`PythonModule` 등), 생성 스크립트 — 는 펼치면 **완전한 텍스트**다.
  거기서 대부분의 변경이 보인다.
- `$HFS/bin/hotl -t` 와 `-X` 는 `Contents` 를 더 쪼개 주지만 비상업용
  라이선스에서 "Cannot convert non-commercial HDAs" / "ERROR?? 0 blocks" 로
  **빈 파일을 만든다**. 조용히 데이터를 잃으므로 외부 프로세스를 부르지 않고
  HOM 안에서만 처리한다.
- 설치되지 않은 정의에 `save()` 를 하면 CreateScript 같은 섹션이 사라진다.
  그래서 압축 해제는 **설치된 정의에만** 한다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/hda.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import paths
from ._common import require_directory, require_hda_file

BINARY_SUFFIXES = (".gz", ".bgeo", ".pic", ".bhclassic")
"""이름만으로 바이너리인 줄 아는 것들. 나머지는 내용을 읽어 판단한다."""


def _classify(path: Path) -> str:
    """파일이 버전 관리에서 어떻게 보이는지.

    - `text`   Git 이 그냥 diff 한다.
    - `framed` 아스키가 보이지만 NUL 로 블록을 나눈다. Git 은 바이너리로 보므로
               `git diff --text` 나 .gitattributes 가 필요하다.
    - `binary` 읽히지 않는다.
    """
    if path.suffix in BINARY_SUFFIXES:
        return "binary"
    try:
        data = path.read_bytes()
    except OSError:
        return "binary"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "binary"
    return "framed" if b"\x00" in data[:8192] else "text"


def _tree(root: Path) -> dict[str, Any]:
    """펼쳐진 디렉토리를 훑어 무엇이 읽히는지 센다."""
    files: list[dict[str, Any]] = []
    sizes = {"text": 0, "framed": 0, "binary": 0}
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        size = path.stat().st_size
        kind = _classify(path)
        sizes[kind] += size
        files.append(
            {
                "path": path.relative_to(root).as_posix(),
                "size": size,
                "kind": kind,
                "diffable": kind == "text",
            }
        )
    total = sum(sizes.values())
    return {
        "file_count": len(files),
        "files": files,
        "bytes_by_kind": sizes,
        "diffable_bytes": sizes["text"],
        "diffable_ratio": round(sizes["text"] / total, 3) if total else 0.0,
        "opaque": [f["path"] for f in files if f["kind"] == "binary"],
    }


@tool()
@undoable("Expand HDA to directory")
def expand_hda(
    file_path: str, directory: str, uncompress_contents: bool = True
) -> dict[str, Any]:
    """Expand an .hda file into a directory in a Git-friendly shape.

    Each definition becomes a directory and each section a file; `Sections.list`
    maps file names to section names. Committing the directory makes parameter
    changes visible in review.

    With `uncompress_contents` on, the definition is re-saved uncompressed before
    expanding so that `Contents` (the node graph) becomes readable ASCII instead
    of a gzip blob. This changes the .hda options and grows the file, the price
    of version control.

    Each file in the result has a `kind`: `text` is diffed by Git as is (the
    DialogScript interface and callback scripts), `framed` is ASCII with NUL
    bytes so Git treats it as binary (the node graph), `binary` is unreadable.
    An empty `opaque` means everything can be read.

    Args:
        file_path: .hda file to expand.
        directory: Directory to expand into; created if missing.
        uncompress_contents: If True, save uncompressed first.

    Returns:
        File, directory, uncompressed types, per-file list with kinds, diffable
        ratio, opaque files and an optional note.
    """
    source = require_hda_file(file_path)
    paths.require_resolved(directory)
    target = paths.to_path(directory)
    if target.exists() and not target.is_dir():
        raise ValueError(
            f"{target} is a file, not a directory. Pass another path."
        )

    uncompressed: list[str] = []
    skipped: list[dict[str, str]] = []
    if uncompress_contents:
        for definition in hou.hda.definitionsInFile(str(source)):
            if not definition.isInstalled():
                # 설치되지 않은 정의를 저장하면 섹션이 사라진다(실측).
                skipped.append(
                    {
                        "type_name": definition.nodeTypeName(),
                        "why": (
                            "Not installed. Install it first with install_hda "
                            "to allow uncompressing."
                        ),
                    }
                )
                continue
            options = definition.options()
            if not options.compressContents():
                continue
            options.setCompressContents(False)
            definition.setOptions(options)
            definition.save(definition.libraryFilePath(), create_backup=False)
            uncompressed.append(definition.nodeTypeName())

    try:
        hou.hda.expandToDirectory(str(source), str(target))
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not expand {source} into {target}: {exc} "
            f"Check that the directory is writable."
        ) from exc

    tree = _tree(target)
    result: dict[str, Any] = {
        "file": source.as_posix(),
        "directory": target.as_posix(),
        "uncompressed": uncompressed,
        **tree,
    }
    if skipped:
        result["not_uncompressed"] = skipped
    if tree["opaque"]:
        result["note"] = (
            f"Unreadable files remain: {', '.join(tree['opaque'])}. "
            f"Call again with uncompress_contents on, or install that definition "
            f"with install_hda first and call again."
        )
    elif tree["bytes_by_kind"]["framed"]:
        result["note"] = (
            "The node graph (Contents) is ASCII but split into blocks by NUL, so Git "
            "treats it as binary. Set `* -text diff` in .gitattributes or use "
            "`git diff --text` to read it. The parameter interface and callback "
            "scripts diff normally."
        )
    return result


@tool()
@undoable("Collapse HDA from directory")
def collapse_hda(
    directory: str, file_path: str, install: bool = True
) -> dict[str, Any]:
    """Collapse an expanded directory back into an .hda file.

    The inverse of `expand_hda`: turns a directory from Git back into a file
    Houdini can read. With `install=True` the result is installed into this
    session and usable at once. The definitions found in the result are
    returned, so anything lost in the round trip is visible.

    Args:
        directory: Directory created by `expand_hda`.
        file_path: .hda file to create; overwritten if it exists.
        install: If True, install into this session after collapsing.

    Returns:
        Directory, file, size, installed flag and the definitions with their sections.
    """
    source = require_directory(directory)
    target = require_hda_file(file_path, must_exist=False)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        hou.hda.collapseFromDirectory(str(target), str(source))
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not collapse {source} into {target}: {exc} "
            f"Check that it is a directory made by expand_hda (it needs a Sections.list)."
        ) from exc

    definitions = hou.hda.definitionsInFile(str(target))
    if install:
        hou.hda.installFile(str(target))
        definitions = hou.hda.definitionsInFile(str(target))

    return {
        "directory": source.as_posix(),
        "file": target.as_posix(),
        "size": target.stat().st_size,
        "installed": install,
        "count": len(definitions),
        "definitions": [
            {
                "type_name": definition.nodeTypeName(),
                "category": definition.nodeTypeCategory().name(),
                "sections": sorted(definition.sections()),
                "installed": definition.isInstalled(),
            }
            for definition in definitions
        ],
        "next": "Place a real instance with validate_hda to check the round trip is intact.",
    }
