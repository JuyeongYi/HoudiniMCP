"""Expand an HDA into a Git-friendly directory and collapse it back.

A single binary `.hda` blob cannot be diffed, and if two people fix the same asset a merge is
impossible. `hou.hda.expandToDirectory` makes a directory per definition and a file per section.
Up to here is a concept the existing implementations lack.

**But expanding alone is not enough.** Confirmed by measurement:

- The default save compresses the contents and puts them in `Contents.gz`. Even when expanded this file is a gzip
  blob and nothing can be read — and that is exactly the file that holds the node graph.
- If saved with `HDAOptions.setCompressContents(False)`, the section becomes `Contents` and
  **the content can be read as ASCII**. So `expand_hda` does this first by default.
  However, this file has NUL bytes mixed in as block separators, so Git still classifies it as binary
  (it can be read if treated as text with `git diff --text` or `.gitattributes`).
- What actually needs to be seen in review — the parameter interface (`DialogScript`), the callback
  scripts (`PythonModule` etc.), the creation script — is **fully text** once expanded.
  Most changes are visible there.
- `$HFS/bin/hotl -t` and `-X` split `Contents` further, but under a non-commercial
  license they **create empty files** with "Cannot convert non-commercial HDAs" / "ERROR?? 0 blocks".
  Since they quietly lose data, no external process is called and everything is handled
  inside HOM.
- Calling `save()` on a definition that is not installed removes sections like CreateScript.
  So decompression is done **only for installed definitions**.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/hda.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import paths
from ._common import require_directory, require_hda_file

BINARY_SUFFIXES = (".gz", ".bgeo", ".pic", ".bhclassic")
"""Names known to be binary by name alone. For the rest, the content is read and judged."""


def _classify(path: Path) -> str:
    """How a file looks in version control.

    - `text`   Git simply diffs it.
    - `framed` ASCII is visible but blocks are split by NUL. Git sees it as binary, so
               `git diff --text` or .gitattributes is needed.
    - `binary` cannot be read.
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
    """Sweep the expanded directory and count what can be read."""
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
                # Saving a definition that is not installed makes sections disappear (measured).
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
