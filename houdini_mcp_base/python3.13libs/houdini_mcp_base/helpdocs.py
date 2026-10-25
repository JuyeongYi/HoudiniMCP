"""Reads node help from the Houdini installation. Has no tools, so it is not listed in TOOL_MODULES.

For compiled built-in nodes, `embeddedHelp()` is empty (measured). So the model either relied on memory for
what a node does and what a parameter means, or dug with run_python.
But the install has `$HFS/houdini/help/nodes.zip`, and inside it there is wiki text per node
(`sop/box.txt`) (5,034 of them in 22.0.368). This is what we read.

Structure inside the zip (measured):

    <context>/<type>.txt          Latest version. E.g. sop/copytopoints.txt (#version: 2.0)
    <context>/<type>-<ver>.txt    Old version. E.g. sop/voronoifracture-2.0.txt
    "\"\"\"one-line summary\"\"\""   Summary
    #tags: a, b                   Tags
    @parameters / @inputs / @outputs   Sections. An item is a "Label:" line + indented body,
                                  and the "#id: name" at the start of the body is the internal name.

The category -> context directory differs (Sop->sop, Object->obj, Driver->out), so it is kept
as a table. The Tab menu location (submenu) is read from `hou.shelves.tools()` - the tool name follows the
`<lowercase category>_<type>` rule (e.g. sop_scatter::2.0).

The path is derived with `hou.text.expandString("$HFS")` and pathlib.
"""

from __future__ import annotations

import re
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any

import hou

CONTEXT_DIRS = {
    "Sop": "sop",
    "Object": "obj",
    "Dop": "dop",
    "Driver": "out",
    "Lop": "lop",
    "Vop": "vop",
    "Cop": "cop",
    "Cop2": "cop2",
    "Chop": "chop",
    "Top": "top",
    "Shop": "shop",
}
"""hou category name -> directory inside nodes.zip."""

TOOL_PREFIXES = {
    "Object": ("object",),
    "Dop": ("dop", "dynamics"),
    "Driver": ("driver",),
}
"""Category -> shelf tool name prefix. Otherwise it is the lowercase category name."""

MAX_SECTION_TEXT = 400
"""How many characters of one parameter description to include."""

_SUMMARY = re.compile(r'^"""(.+?)"""\s*$', re.M)
_TAGS = re.compile(r"^#tags:\s*(.+)$", re.M)
_TITLE = re.compile(r"^=\s*(.+?)\s*=\s*$", re.M)
_ID = re.compile(r"^#id:\s*(\S+)")
_MARKUP = re.compile(r"\[(?:Node:|Icon:|Image:)?([^\]|]+)(?:\|[^\]]+)?\]")


@lru_cache(maxsize=1)
def _archive() -> zipfile.ZipFile | None:
    path = Path(hou.text.expandString("$HFS")) / "houdini" / "help" / "nodes.zip"
    if not path.is_file():
        return None
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        return None


def archive_path() -> str | None:
    archive = _archive()
    return Path(archive.filename).as_posix() if archive is not None and archive.filename else None


@lru_cache(maxsize=1)
def _names() -> frozenset[str]:
    archive = _archive()
    return frozenset(archive.namelist()) if archive is not None else frozenset()


def _entry_for(node_type: hou.NodeType) -> str | None:
    """Help file name of a node type. For an old versioned type, the `-<ver>` file is checked first."""
    directory = CONTEXT_DIRS.get(node_type.category().name())
    if directory is None:
        return None
    _scope, namespace, base, version = node_type.nameComponents()
    if namespace:
        return None  # Namespaced HDAs like labs:: are not in nodes.zip.
    names = _names()
    candidates = []
    if version:
        candidates.append(f"{directory}/{base}-{version}.txt")
    candidates.append(f"{directory}/{base}.txt")
    for candidate in candidates:
        if candidate in names:
            return candidate
    return None


@lru_cache(maxsize=512)
def _read(entry: str) -> str:
    archive = _archive()
    if archive is None:
        return ""
    try:
        return archive.read(entry).decode("utf-8", errors="replace")
    except KeyError:
        return ""


def _clean(text: str) -> str:
    """Strip the wiki markup into one readable paragraph."""
    text = _MARKUP.sub(r"\1", text)
    text = text.replace("__", "").replace("((", "").replace("))", "")
    return re.sub(r"\s+", " ", text).strip()


def _sections(text: str) -> dict[str, list[str]]:
    """Split a section such as @parameters into a list of lines."""
    sections: dict[str, list[str]] = {"_head": []}
    current = "_head"
    for line in text.splitlines():
        if line.startswith("@"):
            current = line[1:].strip().split()[0].lower() if line[1:].strip() else "_"
            sections.setdefault(current, [])
            continue
        sections[current].append(line)
    return sections


def _items(lines: list[str]) -> list[dict[str, Any]]:
    """"Label:" items and bodies in a section. Only items at the shallowest indentation are seen."""
    indents = [
        len(line) - len(line.lstrip())
        for line in lines
        if line.strip().endswith(":") and not line.strip().startswith(("#", "=", ":"))
    ]
    if not indents:
        return []
    level = min(indents)
    items: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("=", ":include")):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == level and stripped.endswith(":"):
            current = {"label": stripped[:-1].strip(), "id": None, "body": []}
            items.append(current)
            continue
        if current is None or indent <= level:
            continue
        match = _ID.match(stripped)
        if match and current["id"] is None and not current["body"]:
            current["id"] = match.group(1)
            continue
        if stripped.startswith("#"):
            continue
        current["body"].append(stripped)
    for item in items:
        item["help"] = _clean(" ".join(item.pop("body")))[:MAX_SECTION_TEXT]
    return items


def node_help(node_type: hou.NodeType) -> dict[str, Any] | None:
    """Help summary of a node type. None if there is none.

    {"source", "title", "summary", "tags", "parameters": [{label, id, help}],
     "inputs": [{label, help}], "outputs": [...]}
    """
    entry = _entry_for(node_type)
    if entry is None:
        embedded = ""
        try:
            embedded = node_type.embeddedHelp() or ""
        except hou.OperationFailed:
            pass
        if not embedded.strip():
            return None
        text, source = embedded, "embedded"
    else:
        text, source = _read(entry), f"nodes.zip:{entry}"
    if not text:
        return None
    sections = _sections(text)
    head = "\n".join(sections.get("_head", []))
    summary = _SUMMARY.search(head)
    tags = _TAGS.search(head)
    title = _TITLE.search(head)
    return {
        "source": source,
        "title": title.group(1) if title else node_type.description(),
        "summary": _clean(summary.group(1)) if summary else "",
        "tags": [t.strip() for t in tags.group(1).split(",")] if tags else [],
        "parameters": _items(sections.get("parameters", [])),
        "inputs": _items(sections.get("inputs", [])),
        "outputs": _items(sections.get("outputs", [])),
    }


def parm_help_map(node_type: hou.NodeType, help_doc: dict[str, Any]) -> dict[str, str]:
    """Parameter name -> help description. If there is no #id, match the name by label."""
    by_label: dict[str, list[str]] = {}
    for template in _flat_templates(node_type.parmTemplateGroup().entries()):
        by_label.setdefault(template.label().strip().lower(), []).append(template.name())
    mapped: dict[str, str] = {}
    for item in help_doc.get("parameters", []):
        names = [item["id"]] if item.get("id") else by_label.get(item["label"].lower(), [])
        for name in names:
            mapped.setdefault(name, item["help"])
    return mapped


def _flat_templates(entries: Any):
    for entry in entries:
        if entry.type() == hou.parmTemplateType.Folder:
            yield from _flat_templates(entry.parmTemplates())
        else:
            yield entry


# --------------------------------------------------------------------------
# Intent search index
# --------------------------------------------------------------------------


@lru_cache(maxsize=32)
def _tab_menu(category: str) -> dict[str, tuple[str, ...]]:
    """Type name -> Tab menu location (e.g. ('Geometry/Copying',))."""
    prefixes = TOOL_PREFIXES.get(category, (category.lower(),))
    out: dict[str, tuple[str, ...]] = {}
    try:
        tools = hou.shelves.tools()
    except (hou.Error, AttributeError):
        return out
    for name, tool in tools.items():
        for prefix in prefixes:
            if name.startswith(prefix + "_"):
                type_name = name[len(prefix) + 1:]
                try:
                    out[type_name] = tuple(tool.toolMenuLocations())
                except hou.Error:
                    pass
                break
    return out


def tab_menu(category: str, type_name: str) -> tuple[str, ...]:
    menu = _tab_menu(category)
    return menu.get(type_name) or menu.get(type_name.split("::")[0], ())


def summary_line(node_type: hou.NodeType) -> tuple[str, list[str]]:
    """First help line and tags. Looks only at the head without parsing everything (for the search index)."""
    entry = _entry_for(node_type)
    if entry is None:
        return "", []
    summary, tags = _head(entry)
    return summary, list(tags)


@lru_cache(maxsize=8192)
def _head(entry: str) -> tuple[str, tuple[str, ...]]:
    """Summary and tags only. Cached separately because it is used when sweeping a whole category."""
    archive = _archive()
    if archive is None:
        return "", ()
    try:
        text = archive.read(entry).decode("utf-8", errors="replace")
    except KeyError:
        return "", ()
    head = text.split("\n@", 1)[0]
    summary = _SUMMARY.search(head)
    tags = _TAGS.search(head)
    return (
        _clean(summary.group(1)) if summary else "",
        tuple(t.strip() for t in tags.group(1).split(",")) if tags else (),
    )
