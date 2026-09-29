"""Reads node help from the Houdini installation. Has no tools, so it is not listed in TOOL_MODULES.

컴파일된 빌트인 노드는 `embeddedHelp()` 가 비어 있다(실측). 그래서 모델은 노드가
무엇을 하는지, 파라미터가 무슨 뜻인지를 기억에 기대거나 run_python 으로 뒤졌다.
그런데 설치본에는 `$HFS/houdini/help/nodes.zip` 이 있고, 그 안에 노드마다 위키
텍스트(`sop/box.txt`)가 들어 있다(22.0.368 에서 5,034개). 이것을 읽는다.

zip 안의 구조(실측):

    <context>/<type>.txt          최신 버전. 예: sop/copytopoints.txt (#version: 2.0)
    <context>/<type>-<ver>.txt    옛 버전. 예: sop/voronoifracture-2.0.txt
    "\"\"\"한 줄 요약\"\"\""          요약
    #tags: a, b                   태그
    @parameters / @inputs / @outputs   절. 항목은 "Label:" 한 줄 + 들여쓴 본문,
                                  본문 첫머리의 "#id: name" 이 내부 이름이다.

카테고리 -> context 디렉토리는 Sop->sop, Object->obj, Driver->out 처럼 다르므로
표로 둔다. Tab 메뉴 위치(서브메뉴)는 `hou.shelves.tools()` 에서 읽는다 - 도구 이름이
`<카테고리 소문자>_<타입>` 규칙이다(예: sop_scatter::2.0).

경로는 `hou.text.expandString("$HFS")` 와 pathlib 으로 유도한다.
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
"""hou 카테고리 이름 -> nodes.zip 안의 디렉토리."""

TOOL_PREFIXES = {
    "Object": ("object",),
    "Dop": ("dop", "dynamics"),
    "Driver": ("driver",),
}
"""카테고리 -> 셸프 도구 이름 접두사. 나머지는 카테고리 이름 소문자다."""

MAX_SECTION_TEXT = 400
"""파라미터 설명 하나를 몇 자까지 실을지."""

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
    """노드 타입의 도움말 파일 이름. 버전이 붙은 옛 타입은 `-<ver>` 파일을 먼저 본다."""
    directory = CONTEXT_DIRS.get(node_type.category().name())
    if directory is None:
        return None
    _scope, namespace, base, version = node_type.nameComponents()
    if namespace:
        return None  # labs:: 같은 네임스페이스 HDA 는 nodes.zip 에 없다.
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
    """위키 마크업을 걷어 읽을 수 있는 한 문단으로."""
    text = _MARKUP.sub(r"\1", text)
    text = text.replace("__", "").replace("((", "").replace("))", "")
    return re.sub(r"\s+", " ", text).strip()


def _sections(text: str) -> dict[str, list[str]]:
    """@parameters 같은 절을 줄 목록으로 가른다."""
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
    """절 안의 "Label:" 항목과 본문. 가장 얕은 들여쓰기의 항목만 본다."""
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
    """노드 타입의 도움말 요약. 없으면 None.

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
    """파라미터 이름 -> 도움말 설명. #id 가 없으면 라벨로 이름을 맞춘다."""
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
# 의도 검색 색인
# --------------------------------------------------------------------------


@lru_cache(maxsize=32)
def _tab_menu(category: str) -> dict[str, tuple[str, ...]]:
    """타입 이름 -> Tab 메뉴 위치(예: ('Geometry/Copying',))."""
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
    """도움말 첫 줄과 태그. 전체를 파싱하지 않고 머리만 본다(검색 색인용)."""
    entry = _entry_for(node_type)
    if entry is None:
        return "", []
    summary, tags = _head(entry)
    return summary, list(tags)


@lru_cache(maxsize=8192)
def _head(entry: str) -> tuple[str, tuple[str, ...]]:
    """요약과 태그만. 카테고리 하나를 통째로 훑을 때 쓰므로 따로 캐시한다."""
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
