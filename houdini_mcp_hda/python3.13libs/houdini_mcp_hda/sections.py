"""Read and write sections inside an HDA definition: callback scripts and help.

섹션은 .hda 파일 안의 이름 붙은 파일이다. 노드의 동작을 파이썬으로 확장하는
자리이며, 여기 없으면 에셋은 파라미터만 있는 껍데기다.

| 섹션 | 언제 도는가 |
|---|---|
| `PythonModule` | `hou.phm()` 으로 부르는 에셋 전용 함수들 |
| `OnCreated` | 인스턴스를 만들 때 |
| `OnLoaded` | hip 파일에서 읽힐 때 |
| `OnDeleted` | 지울 때 |
| `OnInputChanged` | 입력 연결이 바뀔 때 |
| `OnUpdated` | 정의가 갱신될 때 |
| `PreFirstCreate` | 그 타입의 첫 인스턴스를 만들기 직전 |
| `Help` | 노드 도움말 (wiki 문법) |

스크립트 섹션이 파이썬인지 HScript 인지는 섹션 내용이 아니라 `extraFileOptions`
의 `<섹션>/IsPython` 플래그가 정한다. 이걸 빠뜨리면 파이썬 코드가 HScript 로
실행돼서 알 수 없는 에러가 난다 — `set_hda_section` 이 대신 채운다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/HDASection.html
"""

from __future__ import annotations

import difflib
from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import definition_summary, persist, require_definition

PREVIEW_CHARS = 200
"""목록에서 보여 줄 내용 앞부분 길이. 전체는 get_hda_section 으로 읽는다."""

PYTHON_OPTION = "IsPython"

LANGUAGES = {
    "python": True,
    "hscript": False,
    "text": None,
}
"""언어 이름 -> IsPython 플래그. text 는 스크립트가 아닌 섹션(Help 등)."""

# 정의를 이루는 뼈대라 손으로 건드리면 에셋이 깨진다.
PROTECTED = frozenset(
    {
        "Contents",
        "Contents.gz",
        "Contents.dir",
        "DialogScript",
        "CreateScript",
        "InternalFileOptions",
        "ExtraFileOptions",
        "TypePropertiesOptions",
        "INDEX__SECTION",
        "Sections.list",
        "houdini.hdalibrary",
    }
)


def _is_python(definition: hou.HDADefinition, name: str) -> bool | None:
    return definition.extraFileOptions().get(f"{name}/{PYTHON_OPTION}")


def _decode(section: hou.HDASection) -> tuple[str | None, bool]:
    """섹션 내용을 텍스트로. 바이너리면 (None, True)."""
    try:
        return section.contents(), False
    except (UnicodeDecodeError, hou.OperationFailed):
        return None, True


@tool()
def hda_sections(target: str) -> dict[str, Any]:
    """List the sections of an HDA definition with size, language and a content preview.

    Use it to see which callbacks are attached and whether a PythonModule
    exists. Read a full section with `get_hda_section`.

    Args:
        target: HDA instance node path or node type name
            (Sop/ns::brick_maker::1.0).

    Returns:
        Definition summary, section entries, known event section names and extra file options.
    """
    definition = require_definition(target)
    entries: list[dict[str, Any]] = []
    for name, section in sorted(definition.sections().items()):
        text, binary = _decode(section)
        entry: dict[str, Any] = {
            "name": name,
            "size": section.size(),
            "binary": binary,
            "protected": name in PROTECTED,
        }
        flag = _is_python(definition, name)
        if flag is not None:
            entry["language"] = "python" if flag else "hscript"
        if text is not None:
            entry["preview"] = text[:PREVIEW_CHARS]
            entry["truncated"] = len(text) > PREVIEW_CHARS
        entries.append(entry)

    return {
        "definition": definition_summary(definition),
        "count": len(entries),
        "sections": entries,
        "known_event_sections": EVENT_SECTIONS,
        "extra_file_options": dict(definition.extraFileOptions()),
    }


@tool()
def get_hda_section(target: str, name: str) -> dict[str, Any]:
    """Read the full contents of one section.

    Look at what is there before editing a callback script. Binary sections
    (Contents.gz etc.) return only their size, not contents.

    Args:
        target: HDA instance node path or node type name.
        name: Section name. E.g. PythonModule

    Returns:
        Definition summary, size, language and contents (None for binary sections).
    """
    definition = require_definition(target)
    sections = definition.sections()
    if name not in sections:
        raise ValueError(
            f"{definition.nodeTypeName()} has no section {name!r}. "
            f"Existing sections: {', '.join(sorted(sections))}"
        )

    section = sections[name]
    text, binary = _decode(section)
    flag = _is_python(definition, name)
    return {
        "definition": definition_summary(definition),
        "name": name,
        "size": section.size(),
        "binary": binary,
        "language": None if flag is None else ("python" if flag else "hscript"),
        "contents": text,
        "note": (
            "Binary section, so no contents are returned. Expand it with "
            "expand_hda to inspect the files."
            if binary
            else None
        ),
    }


EVENT_SECTIONS: dict[str, str] = {
    "PythonModule": "asset-specific functions called via hou.phm()",
    "OnCreated": "when an instance is created",
    "OnLoaded": "when loaded from a hip file",
    "OnDeleted": "when deleted",
    "OnInputChanged": "when an input connection changes",
    "OnUpdated": "when the definition is updated",
    "PreFirstCreate": "just before the first instance of the type is created",
    "Help": "node help (wiki syntax, not a script)",
}
"""알려진 이벤트 섹션 이름 -> 언제 도는가. 사용자 정의 섹션도 만들 수 있으므로
이름을 강제하지는 않는다 - 오타를 알아채라고 경고만 한다."""


def _name_hint(name: str) -> str:
    close = difflib.get_close_matches(name, EVENT_SECTIONS, n=3, cutoff=0.6)
    if not close:
        return ""
    return f" Similar names: {', '.join(close)}. If it is a typo, use one of those."


@tool()
@undoable("Set HDA section")
def set_hda_section(
    target: str,
    name: str,
    contents: str,
    language: Literal["python", "hscript", "text"] | None = None,
) -> dict[str, Any]:
    """Write a section's contents and save the .hda file; created if missing.

    Functions in `PythonModule` can be called from an instance as
    `hou.phm().func()`, and parameter callbacks and other sections use them too.
    `OnCreated` runs once when an instance is created.

    Known section names:
        PythonModule    asset-specific functions called via hou.phm()
        OnCreated       when an instance is created
        OnLoaded        when loaded from a hip file
        OnDeleted       when deleted
        OnInputChanged  when an input connection changes
        OnUpdated       when the definition is updated
        PreFirstCreate  just before the first instance of the type is created
        Help            node help (wiki syntax, not a script)
    Names are not enforced (custom sections exist); a name close to a known one
    only yields a typo `warning` in the result.

    `language` also sets the `IsPython` flag in `extraFileOptions`. Forgetting it
    makes Python run as HScript, a common mistake. If omitted, Help is treated as
    text (no flag) and everything else as python.

    Skeleton sections such as Contents/DialogScript cannot be written. Use
    `add_hda_parm`/`edit_hda_parm` for parameters; for the inner node graph
    unlock with `set_hda_editable(editable=True)`, edit, then bake with
    `save_hda_contents`.

    Args:
        target: HDA instance node path or node type name.
        name: Section name. E.g. PythonModule, OnCreated, Help (see list above).
        contents: Contents to write. Write script comments in English.
        language: python / hscript / text (text = not a script). Defaults to
            text for Help, python otherwise.

    Returns:
        Definition summary, section name, created flag, size, language, section list,
        saved file and an optional warning.
    """
    if language is None:
        language = "text" if (name or "").strip() == "Help" else "python"
    if language not in LANGUAGES:
        raise ValueError(
            f"language must be one of {', '.join(LANGUAGES)}: {language!r}"
        )
    if not name or not name.strip():
        raise ValueError("name is empty. Pass a section name, e.g. PythonModule.")
    name = name.strip()
    if name in PROTECTED:
        raise ValueError(
            f"{name!r} is a skeleton section of the definition and cannot be written directly. "
            f"Use add_hda_parm/edit_hda_parm for parameters; for inner nodes unlock "
            f"with set_hda_editable(editable=True), edit, then bake with "
            f"save_hda_contents."
        )

    definition = require_definition(target)
    existed = name in definition.sections()
    unknown_warning = None
    if not existed and name not in EVENT_SECTIONS:
        hint = _name_hint(name)
        if hint:
            unknown_warning = f"{name!r} is not a known event section name.{hint}"
    definition.addSection(name, contents)

    flag = LANGUAGES[language]
    if flag is not None:
        definition.setExtraFileOption(f"{name}/{PYTHON_OPTION}", flag)
    saved = persist(definition)

    result: dict[str, Any] = {
        "definition": definition_summary(definition),
        "name": name,
        "created": not existed,
        "size": definition.sections()[name].size(),
        "language": language,
        "sections": sorted(definition.sections()),
        "saved_to": saved,
    }
    if unknown_warning:
        result["warning"] = unknown_warning
    return result


@tool()
@undoable("Remove HDA section")
def remove_hda_section(target: str, name: str) -> dict[str, Any]:
    """Remove a section and save the .hda file.

    Skeleton sections cannot be removed. Use it to detach a callback script or
    drop unused help.

    Args:
        target: HDA instance node path or node type name.
        name: Name of the section to remove.

    Returns:
        Definition summary, removed name and size, remaining sections and saved file.
    """
    definition = require_definition(target)
    sections = definition.sections()
    if name not in sections:
        raise ValueError(
            f"{definition.nodeTypeName()} has no section {name!r}. "
            f"Existing sections: {', '.join(sorted(sections))}"
        )
    if name in PROTECTED:
        raise ValueError(
            f"{name!r} is a skeleton section; removing it would break the asset. "
            f"Removable sections: "
            f"{', '.join(sorted(set(sections) - PROTECTED)) or '(none)'}"
        )

    size = sections[name].size()
    definition.removeSection(name)
    option = f"{name}/{PYTHON_OPTION}"
    if option in definition.extraFileOptions():
        definition.removeExtraFileOption(option)
    saved = persist(definition)

    return {
        "definition": definition_summary(definition),
        "removed": name,
        "removed_size": size,
        "sections": sorted(definition.sections()),
        "saved_to": saved,
    }
