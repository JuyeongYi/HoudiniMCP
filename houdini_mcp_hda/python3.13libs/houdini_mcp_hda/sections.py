"""Read and write sections inside an HDA definition: callback scripts and help.

A section is a named file inside the .hda file. It is the place to extend a node's behavior with Python,
and without it the asset is a shell with only parameters.

| Section | When it runs |
|---|---|
| `PythonModule` | asset-specific functions called with `hou.phm()` |
| `OnCreated` | when an instance is created |
| `OnLoaded` | when read from a hip file |
| `OnDeleted` | when deleted |
| `OnInputChanged` | when the input connection changes |
| `OnUpdated` | when the definition is updated |
| `PreFirstCreate` | right before the first instance of that type is created |
| `Help` | node help (wiki syntax) |

Whether a script section is Python or HScript is decided not by the section content but by the
`<section>/IsPython` flag of `extraFileOptions`. If you leave it out, Python code runs as HScript
and gives an inscrutable error — `set_hda_section` fills it in for you.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/HDASection.html
"""

from __future__ import annotations

import difflib
from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import definition_summary, persist, require_definition

PREVIEW_CHARS = 200
"""Length of the beginning of the content to show in the list. Read the whole with get_hda_section."""

PYTHON_OPTION = "IsPython"

LANGUAGES = {
    "python": True,
    "hscript": False,
    "text": None,
}
"""Language name -> IsPython flag. text is for sections that are not scripts (Help etc.)."""

# These form the skeleton of the definition, so touching them by hand breaks the asset.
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
    """Section content as text. (None, True) if it is binary."""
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
"""Known event section name -> when it runs. User-defined sections can also be made, so
names are not enforced - only a warning is given so you notice a typo."""


def _name_hint(name: str) -> str:
    close = difflib.get_close_matches(name, EVENT_SECTIONS, n=3, cutoff=0.6)
    if not close:
        return ""
    return f" Similar names: {', '.join(close)}. If it is a typo, use one of those."


@tool(code=True)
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
