'''Extracts function summaries and argument names from the installed help zips. No tools.

vcc's `--list-context-json` gives function signatures but **neither names nor summaries**
(measured: `args` is only a type string like `"const float"` - reference.py's `_signature`
shows it as is). To find a function by its purpose, other material is needed.

Houdini keeps its help as wiki text in `$HFS/houdini/help/vex.zip` (VEX functions,
`functions/<name>.txt`) and `$HFS/houdini/help/expressions.zip` (HScript expression
functions, `<name>.txt`). The shape of one file (measured, Houdini
22.0.368):

    = noise =
    #type: vex
    #context: all
    #tags: noise
    #group: noise

    """One-line summary."""

    :usage: `float noise(float pos)`
    :usage: `vector noise(vector pos)`

    Body...

The `#type:` / `#context:` / `#tags:` / `#group:` lines and the `= name =` title line vary in
order from file to file (measured). The text inside `"""..."""` is the one-line summary, and the
`:usage:` lines are signatures with argument names - exactly the information vcc does not give.

**The file name is the source of truth.** The `= name =` title line sometimes points at a
different name (measured: the title of `functions/pxnoise.txt` is `xnoise`, and
`fnv1a_hash.txt` is `random_shash` - they look like alias/redirect stubs). It must match
vcc's function name to be found, so the file name is used.

Files starting with an underscore (`_bias_variadic.txt` etc.) are option description
fragments shared by several functions, and `functions/index.txt` is a listing page - neither is
a function, so both are left out of the index.
'''

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable

from . import _common

_NAME_LINE = re.compile(r"^=\s*(.+?)\s*=\s*$", re.M)
_TAG_LINE = re.compile(r"^#(\w+):\s*(.*)$", re.M)
_SUMMARY = re.compile(r'"""(.*?)"""', re.S)
_USAGE = re.compile(r"^:usage:\s*`?(.*?)`?\s*$", re.M)

_SKIP_STEMS = {"index"}


@dataclass(frozen=True)
class FunctionDoc:
    """What was extracted from one function help page."""

    name: str
    summary: str
    tags: tuple[str, ...]
    group: str | None
    context: str | None
    """vex.zip only (the `#context:` value). None for expressions.zip entries."""
    usages: tuple[str, ...]
    """Usage examples with argument names. Unlike the vcc signature, e.g. `float noise(float pos)`,
    the names are kept."""


def _parse_entry(name: str, text: str) -> FunctionDoc:
    tags_map = dict(_TAG_LINE.findall(text))
    summary_match = _SUMMARY.search(text)
    summary = " ".join(summary_match.group(1).split()) if summary_match else ""
    raw_tags = tags_map.get("tags", "")
    tags = tuple(t.strip() for t in raw_tags.split(",") if t.strip())
    return FunctionDoc(
        name=name,
        summary=summary,
        tags=tags,
        group=tags_map.get("group") or None,
        context=tags_map.get("context") or None,
        usages=tuple(dict.fromkeys(_USAGE.findall(text))),
    )


def _build_index(zip_name: str, *, prefix: str = "") -> dict[str, FunctionDoc]:
    """Read a whole help zip and build function name -> FunctionDoc."""
    archive_path = _common.help_zip(zip_name)
    if archive_path is None:
        return {}

    index: dict[str, FunctionDoc] = {}
    with zipfile.ZipFile(archive_path) as archive:
        for entry in archive.namelist():
            if not entry.endswith(".txt") or not entry.startswith(prefix):
                continue
            stem = PurePosixPath(entry).stem
            if stem in _SKIP_STEMS or stem.startswith("_"):
                continue
            text = archive.read(entry).decode("utf-8", "replace")
            index[stem] = _parse_entry(stem, text)
    return index


_vex_index: dict[str, FunctionDoc] | None = None
_expression_index: dict[str, FunctionDoc] | None = None


def vex_docs() -> dict[str, FunctionDoc]:
    """Index of the VEX function help. Reads the zip only once per process lifetime.

    An empty dict if the zip is not found - no exception is raised. The caller reports
    the reason when it is empty (the installation is odd, not the code wrong).
    """
    global _vex_index
    if _vex_index is None:
        _vex_index = _build_index("vex.zip", prefix="functions/")
    return _vex_index


def expression_docs() -> dict[str, FunctionDoc]:
    """Index of the HScript expression function help. Cached the same way as vex_docs."""
    global _expression_index
    if _expression_index is None:
        _expression_index = _build_index("expressions.zip")
    return _expression_index


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _matches(words: list[str], doc: FunctionDoc) -> int:
    """Relevance grade. 0 is the most relevant, and negative means no match.

    Documents where all the words match (AND) rank top. `usages` with argument names
    (`vector noise(vector pos)`) are also searched - sometimes the purpose matches the
    argument names rather than the function summary (e.g. a function where
    "point cloud" appears only in argument names).

    Partial matches are included at a lower rank even if not all words match - summaries are
    short, so documents that contain every query word are rare, and AND alone would miss
    relevant functions wholesale (e.g. "random point" missing `random`, whose argument is
    named "position"). Only when no word matches at all is it filtered out.
    """
    name = doc.name.lower()
    haystack = " ".join(
        (doc.name, doc.summary, " ".join(doc.tags), doc.group or "", " ".join(doc.usages))
    ).lower()
    joined = "".join(words)
    if name == joined or name.replace("_", "") == joined:
        return 0
    if all(word in haystack for word in words):
        if any(word in name for word in words):
            return 1
        return 2
    matched = sum(1 for word in words if word in haystack)
    if matched == 0:
        return -1
    # Partial match: the more words matched the earlier, but still after the full matches (0-2).
    return 10 - matched


def search(index: dict[str, FunctionDoc], query: str) -> list[FunctionDoc]:
    """Find matches in the order name -> summary/tags/group/usages.

    Documents where all the words match come first, and partially matching documents are
    included after them (only those matching nothing at all are dropped). Name matches
    always come first - it is common to know the exact name. Within that, alphabetical
    by name.
    """
    words = _words(query)
    if not words:
        return []
    scored: list[tuple[int, FunctionDoc]] = []
    for doc in index.values():
        rank = _matches(words, doc)
        if rank >= 0:
            scored.append((rank, doc))
    scored.sort(key=lambda pair: (pair[0], pair[1].name))
    return [doc for _rank, doc in scored]


def by_names(index: dict[str, FunctionDoc], names: Iterable[str]) -> list[FunctionDoc]:
    """In the order of the name list, only those that have help."""
    return [index[name] for name in names if name in index]
