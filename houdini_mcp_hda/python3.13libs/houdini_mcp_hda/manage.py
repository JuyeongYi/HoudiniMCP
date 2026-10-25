"""Install, uninstall and reload HDA libraries in the session and read what they contain.

Existing implementations called `installFile` and stopped. Here **the file is read before
installing**, and it returns which types are coming in together with whether it would overwrite an existing type.
When uninstalling, the live instances are counted first — uninstalling an asset in use turns those
nodes into shells without a definition (confirmed by measurement).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/hda.html
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    definition_summary,
    instance_paths,
    interface_parm_count,
    persist,
    require_definition,
    require_hda_file,
    type_components,
)

# category -> Tab menu <contextNetType> token. Values confirmed by measurement (the actual
# Tools.shelf content of installed HDA libraries, Houdini 22.0.368).
TAB_MENU_CONTEXT: dict[str, str] = {
    "Sop": "SOP",
    "Object": "OBJ",
    "Dop": "DOP",
    "Cop": "COP",
    "Cop2": "COP2",
    "Lop": "LOP",
    "Vop": "VOP",
    "Chop": "CHOP",
    "Driver": "ROP",
    "Shop": "SHOP",
    "Top": "TOP",
}

# category -> the standard tool module that creates the node when the Tab menu is clicked. Reading the actual Tools.shelf of
# bundled HDAs (Dop such as agentarcingcliplayer, Cop such as adjacency_attribsample) with hython confirmed that
# doptoolutils/coptoolutils exist too - previously it was reported that these two did not exist and
# hou.pwd().createNode was used instead, but that was a wrong assumption.
TAB_MENU_TOOLUTILS: dict[str, str] = {
    "Sop": "soptoolutils",
    "Object": "objecttoolutils",
    "Dop": "doptoolutils",
    "Cop": "coptoolutils",
    "Cop2": "cop2toolutils",
    "Lop": "loptoolutils",
    "Vop": "voptoolutils",
    "Chop": "choptoolutils",
    "Driver": "drivertoolutils",
    "Shop": "shoptoolutils",
    "Top": "toptoolutils",
}

# category -> the viewer-side <toolMenuContext name="..."> value. Mostly "viewer", but
# the Cop2 bundled HDAs (anaglyph etc.) use "cop_viewer" as measured. Categories not in the table
# use "viewer".
VIEWER_CONTEXT_NAME: dict[str, str] = {
    "Cop2": "cop_viewer",
}


def _file_definitions(path: Path) -> list[hou.HDADefinition]:
    try:
        return list(hou.hda.definitionsInFile(str(path)))
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not read {path} as an HDA library: {exc} "
            f"Check that it is a valid .hda/.otl file."
        ) from exc


def _brief(definition: hou.HDADefinition) -> dict[str, Any]:
    return {
        "type_name": definition.nodeTypeName(),
        "category": definition.nodeTypeCategory().name(),
        "components": type_components(definition),
        "description": definition.description(),
        "comment": definition.comment(),
        "installed": definition.isInstalled(),
        "preferred": definition.isPreferred(),
    }


def _existing_type(definition: hou.HDADefinition) -> str | None:
    """If the same type name is already coming from another file, that file path."""
    category = definition.nodeTypeCategory()
    node_type = category.nodeTypes().get(definition.nodeTypeName())
    if node_type is None:
        return None
    current = node_type.definition()
    if current is None:
        return None
    return current.libraryFilePath()


@tool()
@undoable("Install HDA library")
def install_hda(file_path: str) -> dict[str, Any]:
    """Install an .hda library into this session and report what came in.

    The definitions in the file are read first; a type name that already comes
    from another file is listed in `replaces`, so you do not overwrite someone
    else's asset unknowingly. The install lasts for the session only; to keep it
    across restarts, add it via a package JSON or `$HOUDINI_OTLSCAN_PATH`.

    Args:
        file_path: .hda or .otl file path.

    Returns:
        File, definitions now installed, `replaces` and loaded file count.
    """
    path = require_hda_file(file_path)
    definitions = _file_definitions(path)
    if not definitions:
        raise ValueError(
            f"{path} contains no digital asset definitions (empty library)."
        )

    replaces = [
        {"type_name": d.nodeTypeName(), "was_from": source}
        for d in definitions
        if (source := _existing_type(d)) and Path(source) != path
    ]

    try:
        hou.hda.installFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not install {path}: {exc}") from exc

    return {
        "file": path.as_posix(),
        "count": len(definitions),
        "definitions": [_brief(d) for d in _file_definitions(path)],
        "replaces": replaces,
        "loaded_files": len(hou.hda.loadedFiles()),
    }


@tool()
@undoable("Uninstall HDA library")
def uninstall_hda(file_path: str, force: bool = False) -> dict[str, Any]:
    """Remove an .hda library from this session; the file itself is kept.

    Instances left in the scene would become shells without a definition, so by
    default this refuses while instances exist and lists the blocking nodes.
    Pass `force=True` to uninstall anyway. To remove definitions embedded in the
    hip file, pass "Embedded" as file_path.

    Args:
        file_path: .hda file path, or "Embedded".
        force: If True, uninstall even when instances exist.

    Returns:
        File, uninstalled type names, broken instances and loaded file count.
    """
    embedded = file_path.strip() == "Embedded"
    path = Path("Embedded") if embedded else require_hda_file(file_path)

    definitions = _file_definitions(path) if not embedded else []
    blocking: list[dict[str, Any]] = []
    for definition in definitions:
        if not definition.isInstalled():
            continue
        instances = instance_paths(definition)
        if instances["count"]:
            blocking.append({"type_name": definition.nodeTypeName(), **instances})

    if blocking and not force:
        where = "; ".join(
            f"{item['type_name']}: {', '.join(item['paths'][:5])}" for item in blocking
        )
        raise ValueError(
            f"Uninstalling {path} would break instances in the scene: {where}. "
            f"Delete those nodes first, or call again with force=True."
        )

    try:
        hou.hda.uninstallFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not uninstall {path}: {exc}") from exc

    return {
        "file": path.as_posix(),
        "uninstalled": [d.nodeTypeName() for d in definitions],
        "broken_instances": blocking,
        "forced": bool(blocking and force),
        "loaded_files": len(hou.hda.loadedFiles()),
    }


@tool()
@undoable("Reload HDA library")
def reload_hda(file_path: str) -> dict[str, Any]:
    """Re-read an .hda file from disk; scene instances update to the new definition.

    Use it when the file changed outside this session (edited by someone else,
    or re-folded from a directory with `collapse_hda`). Changes made by tools in
    this session are already applied, so no reload is needed for them.

    Args:
        file_path: .hda file path.

    Returns:
        File and its definitions with instance counts.
    """
    path = require_hda_file(file_path)
    try:
        hou.hda.reloadFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not reload {path}: {exc}") from exc

    definitions = _file_definitions(path)
    return {
        "file": path.as_posix(),
        "count": len(definitions),
        "definitions": [
            {**_brief(d), **{"instances": instance_paths(d)["count"]}}
            for d in definitions
        ],
    }


@tool()
def list_installed_hdas(
    pattern: str | None = None, category: str | None = None, limit: int = 60
) -> dict[str, Any]:
    """List the HDA libraries installed in this session and the assets inside them.

    Bundled assets can add up to hundreds, so narrow with `pattern` (a glob
    matched against both the type name and the file path).

    Args:
        pattern: Glob pattern. E.g. "*brick*", "*/castle/*"
        category: Filter by node category. E.g. Sop, Object, Lop
        limit: Maximum number of libraries to return.

    Returns:
        Libraries with their definitions, totals and a truncated flag.
    """
    matched: list[dict[str, Any]] = []
    total_files = 0
    total_defs = 0

    for file_path in sorted(hou.hda.loadedFiles()):
        total_files += 1
        try:
            definitions = list(hou.hda.definitionsInFile(file_path))
        except hou.OperationFailed:
            # So that a library that cannot be read does not block the whole list.
            continue

        entries = []
        for definition in definitions:
            total_defs += 1
            if category and definition.nodeTypeCategory().name() != category:
                continue
            if pattern and not (
                fnmatch.fnmatch(definition.nodeTypeName(), pattern)
                or fnmatch.fnmatch(Path(file_path).as_posix(), pattern)
            ):
                continue
            entries.append(_brief(definition))

        if entries:
            matched.append({"file": file_path, "count": len(entries), "definitions": entries})

    return {
        "loaded_files": total_files,
        "total_definitions": total_defs,
        "matched_files": len(matched),
        "libraries": matched[:limit],
        "truncated": len(matched) > limit,
        "filter": {"pattern": pattern, "category": category},
    }


@tool()
def hda_info(target: str) -> dict[str, Any]:
    """Read one HDA definition in detail: metadata, options, sections and instances.

    `node_info` describes an instance node; this describes the **definition** it
    came from. Check the library path and version here before editing. The
    version in the type name (`::1.0`) and the definition metadata `version` are
    separate; both are returned so a mismatch is visible.

    Args:
        target: HDA instance node path or node type name
            (Sop/ns::brick_maker::1.0).

    Returns:
        Definition summary, version, icon, inputs, sections, options and instances.
    """
    definition = require_definition(target)
    options = definition.options()
    group = definition.parmTemplateGroup()

    return {
        "definition": definition_summary(definition),
        "version": definition.version(),
        "icon": definition.icon(),
        "preferred": definition.isPreferred(),
        "modified": definition.modificationTime(),
        "inputs": {
            "min": definition.minNumInputs(),
            "max": definition.maxNumInputs(),
        },
        "max_outputs": definition.maxNumOutputs(),
        "interface_parm_count": interface_parm_count(group),
        "top_level": [template.name() for template in group.parmTemplates()],
        "sections": sorted(definition.sections()),
        "options": {
            "compress_contents": options.compressContents(),
            "lock_contents": options.lockContents(),
            "unlock_new_instances": options.unlockNewInstances(),
            "save_cached_code": options.saveCachedCode(),
            "save_spare_parms": options.saveSpareParms(),
            "forbid_outside_parms": options.forbidOutsideParms(),
            "check_for_external_links": options.checkForExternalLinks(),
        },
        "instances": instance_paths(definition),
    }


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml_unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _current_tab_menu(definition: hou.HDADefinition) -> tuple[bool, list[str]]:
    """Read (hidden or not, submenu path) from the current Tools.shelf.

    If there is no Tools.shelf, it is seen as visible/top level - this is the state when `create_hda` first
    bakes and has not made one yet. If there is no `<contextNetType>` at all it does not appear
    in any pane/network (measured) - this is used to judge hidden.
    """
    sections = definition.sections()
    if "Tools.shelf" not in sections:
        return False, []
    try:
        text = sections["Tools.shelf"].contents()
    except (UnicodeDecodeError, hou.OperationFailed):
        return False, []
    contexts = re.findall(r"<contextNetType>(.*?)</contextNetType>", text)
    submenu_match = re.search(r"<toolSubmenu>(.*?)</toolSubmenu>", text, re.S)
    submenu = _xml_unescape(submenu_match.group(1)).split("/") if submenu_match else []
    return not contexts, submenu


def _build_tools_shelf(category: str, submenu: list[str], hidden: bool) -> str:
    """Rebuild the definition's default Tab menu entry as a standard Tools.shelf XML.

    This schema is not hand-invented - it was confirmed by reading, with hython, the actual Tools.shelf
    content of the Houdini 22.0.368 bundled HDAs installed on this machine
    (Dop agentarcingcliplayer, Cop adjacency_attribsample, Cop2 anaglyph,
    Chop constraintbegin, etc.). `hou.shelves.newTool(hda_definition=...)` is not used because,
    unlike how it looks, it is not actually saved in the definition file (measured) - the section
    text is written directly.

    Two things confirmed by measurement differ from the previous version:

    1. `<contextNetType>` exists only in the `viewer` toolMenuContext. The `network`
       side has only `<contextOpType>$HDA_TABLE_AND_NAME</contextOpType>` and no
       `<contextNetType>` (the same for the hidden Chop/constraintbegin
       - `<contextNetType>` is still there yet nt.hidden() was True. That is, the presence of
       `<contextNetType>` in Tools.shelf and `hou.NodeType.hidden()` are
       different mechanisms).
    2. So when `hidden=True`, it is not only `<contextNetType>` that is emptied; the whole
       `network` toolMenuContext block is removed - otherwise it could still show up in the
       network view Tab menu because of `<contextOpType>`.
    3. For Cop2 the viewer-side name is "cop_viewer", not "viewer"
       (`VIEWER_CONTEXT_NAME`).

    Separately from this section (saved to disk, it remains after install/reload), `hidden` is also
    applied to this session right away because `set_hda_options` also calls `hou.NodeType.setHidden()`
    (that one remains only in the session - see `decisions_notes`).

    One call **overwrites** the whole Tools.shelf with this template. If you have put in a more
    complex tool by hand, manage it directly with `set_hda_section`.
    """
    net_type = TAB_MENU_CONTEXT.get(category)
    if net_type is None:
        raise ValueError(
            f"Unknown Tab menu context for category {category}. "
            f"Supported categories: {', '.join(sorted(TAB_MENU_CONTEXT))}"
        )
    viewer_name = VIEWER_CONTEXT_NAME.get(category, "viewer")
    submenu_tag = (
        f"<toolSubmenu>{_xml_escape('/'.join(submenu))}</toolSubmenu>" if submenu else ""
    )
    module = TAB_MENU_TOOLUTILS.get(category)
    script = (
        f"import {module}\n{module}.genericTool(kwargs, '$HDA_NAME')"
        if module
        else 'hou.pwd().createNode("$HDA_NAME")'
    )
    if hidden:
        viewer_block = f'<toolMenuContext name="{viewer_name}">\n    </toolMenuContext>'
        network_block = ""
    else:
        viewer_block = (
            f'<toolMenuContext name="{viewer_name}">\n'
            f"      <contextNetType>{net_type}</contextNetType>\n"
            f"    </toolMenuContext>"
        )
        network_block = (
            '<toolMenuContext name="network">\n'
            "      <contextOpType>$HDA_TABLE_AND_NAME</contextOpType>\n"
            "    </toolMenuContext>"
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<shelfDocument>
  <tool name="$HDA_DEFAULT_TOOL" label="$HDA_LABEL" icon="$HDA_ICON">
    {viewer_block}
    {network_block}
    {submenu_tag}
    <script scriptType="python"><![CDATA[{script}]]></script>
  </tool>
</shelfDocument>
"""


@tool()
@undoable("Set HDA options")
def set_hda_options(
    target: str,
    preferred: bool | None = None,
    hidden: bool | None = None,
    tab_submenu: list[str] | None = None,
    min_inputs: int | None = None,
    max_inputs: int | None = None,
    label: str | None = None,
    icon: str | None = None,
) -> dict[str, Any]:
    """Edit the metadata of an existing HDA definition (inputs, label, icon, Tab menu placement).

    `create_hda` sets these only when baking; use this to change them later
    without re-baking. Only arguments you pass are changed; at least one is required.

    `hidden` / `tab_submenu` rewrite the definition's `Tools.shelf` section from
    a standard template, so a hand-customized Tools.shelf is lost; back it up
    first with `hda_sections` / `get_hda_section` and manage it yourself with
    `set_hda_section` in that case. `hidden` also calls
    `hou.NodeType.setHidden()` so it takes effect in **this session** at once
    (session-only, not saved to the file); `session_hidden` in the result shows
    what `hidden()` returns now. Verify the Tab menu in the GUI.

    Args:
        target: HDA instance node path or node type name.
        preferred: If True, prefer this definition among versions of the same name.
        hidden: True hides it from the Tab menu; False shows it.
        tab_submenu: Tab menu submenu path. E.g. ["Krafton", "Walls"]; an empty
            list puts it at top level.
        min_inputs: Minimum number of inputs.
        max_inputs: Maximum number of inputs.
        label: Name shown in the Tab menu and node header, in English (same
            slot as `create_hda`'s label).
        icon: Icon name. E.g. SOP_box

    Returns:
        Definition summary, the changed values, saved file and session_hidden.
    """
    definition = require_definition(target)
    changed: dict[str, Any] = {}

    if preferred is not None:
        definition.setIsPreferred(preferred)
        changed["preferred"] = preferred
    if min_inputs is not None:
        definition.setMinNumInputs(min_inputs)
        changed["min_inputs"] = min_inputs
    if max_inputs is not None:
        definition.setMaxNumInputs(max_inputs)
        changed["max_inputs"] = max_inputs
    if label is not None:
        definition.setDescription(label)
        changed["label"] = label
    if icon is not None:
        definition.setIcon(icon)
        changed["icon"] = icon
    session_hidden: bool | None = None
    if hidden is not None or tab_submenu is not None:
        was_hidden, was_submenu = _current_tab_menu(definition)
        new_hidden = was_hidden if hidden is None else hidden
        new_submenu = was_submenu if tab_submenu is None else list(tab_submenu)
        definition.addSection(
            "Tools.shelf",
            _build_tools_shelf(
                definition.nodeTypeCategory().name(), new_submenu, new_hidden
            ),
        )
        changed["hidden"] = new_hidden
        changed["tab_submenu"] = new_submenu
        node_type = definition.nodeType()
        if node_type is not None:
            node_type.setHidden(new_hidden)
            session_hidden = node_type.hidden()

    if not changed:
        raise ValueError(
            "No value to change was given. Pass at least one of preferred / hidden / "
            "tab_submenu / min_inputs / max_inputs / label / icon."
        )

    saved = persist(definition)
    result: dict[str, Any] = {
        "definition": definition_summary(definition),
        "changed": changed,
        "saved_to": saved,
    }
    if session_hidden is not None:
        result["session_hidden"] = session_hidden
    return result
