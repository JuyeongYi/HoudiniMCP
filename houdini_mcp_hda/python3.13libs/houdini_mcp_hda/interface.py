"""Build the parameter interface of an HDA **definition**.

`houdini_mcp_base` 의 parmedit 과 헷갈리면 안 된다.

| | base 의 `add_spare_parm` | 여기의 `add_hda_parm` |
|---|---|---|
| 대상 | 노드 인스턴스 하나 | HDA 정의 |
| 범위 | 그 노드에만 남는다 | 그 타입의 **모든 인스턴스**가 함께 바뀐다 |
| 저장 | hip 파일 | .hda 파일 |

파라미터 템플릿을 만드는 일은 이 팩 안의 `parmtemplate` 모듈이 한다(base 를
참조하지 않는다 - 팩 독립).
DialogScript 문자열을 조립하지 않는다 — 기존 구현들이 거기서 깨졌다.

`promote_parm` 은 내부 노드의 템플릿을 **그대로 꺼내 올린다.** 이름·타입·범위·
메뉴·기본값이 자동으로 따라오고, 올린 뒤 내부 파라미터에 식을 걸어 묶는다.
문자열 조립으로는 이게 안 된다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/ParmTemplateGroup.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    definition_summary,
    describe_entry,
    describe_group,
    interface_parm_count,
    persist,
    require_definition,
    top_level_names,
)
from .parmtemplate import (
    KINDS,
    build_parm_template,
    component_names,
    folder_children,
    is_multiparm,
    is_ramp,
    menu_index,
)


def _reject_conflict(group: hou.ParmTemplateGroup, name: str) -> None:
    if group.find(name) is not None:
        raise ValueError(
            f"The interface already has a parameter {name!r}. Use another name or "
            f"remove it first with remove_hda_parm."
        )


def _place(
    group: hou.ParmTemplateGroup, template: hou.ParmTemplate, folder: list[str] | None
) -> None:
    """템플릿을 그룹에 넣는다. 폴더를 주면 없을 때 만든다."""
    if not folder:
        group.append(template)
        return
    existing = group.findFolder(tuple(folder))
    if existing is None:
        # 중첩 폴더는 바깥부터 하나씩 만든다. 한 번에 만드는 API 가 없다.
        trail: list[str] = []
        for label in folder:
            trail.append(label)
            if group.findFolder(tuple(trail)) is not None:
                continue
            new_folder = hou.FolderParmTemplate(
                label.strip().lower().replace(" ", "_"), label
            )
            if len(trail) == 1:
                group.append(new_folder)
            else:
                group.appendToFolder(group.findFolder(tuple(trail[:-1])), new_folder)
        existing = group.findFolder(tuple(folder))
    group.appendToFolder(existing, template)


def _apply_group(
    definition: hou.HDADefinition, group: hou.ParmTemplateGroup
) -> None:
    try:
        definition.setParmTemplateGroup(group)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not change the interface of {definition.nodeTypeName()}: {exc} "
            f"Check the current structure with hda_interface."
        ) from exc


def _interface_result(
    definition: hou.HDADefinition, extra: dict[str, Any]
) -> dict[str, Any]:
    group = definition.parmTemplateGroup()
    result: dict[str, Any] = {
        "definition": definition_summary(definition),
        "interface": describe_group(group),
        "interface_parm_count": interface_parm_count(group),
    }
    result.update(extra)
    return result


@tool()
def hda_interface(target: str) -> dict[str, Any]:
    """Read the parameter interface of an HDA definition, expanded through folders.

    Unlike `list_parms` (one instance), this shows what the **definition**
    declares: folder structure, defaults, menus and component names. Vector
    parameters split into several real names; `component_names` gives the names
    to pass to `set_parms`.

    Args:
        target: HDA instance node path or node type name
            (Sop/ns::brick_maker::1.0).

    Returns:
        Definition summary, version, icon, interface tree, top-level names and
        the supported parameter kinds.
    """
    definition = require_definition(target)
    group = definition.parmTemplateGroup()
    return {
        "definition": definition_summary(definition),
        "version": definition.version(),
        "icon": definition.icon(),
        "interface": describe_group(group),
        "interface_parm_count": interface_parm_count(group),
        "top_level": top_level_names(group),
        "kinds": list(KINDS),
    }


@tool()
@undoable("Add HDA parameter")
def add_hda_parm(
    target: str,
    kind: Literal[
        "float", "int", "string", "toggle", "menu", "button",
        "ramp_float", "ramp_color", "separator",
    ],
    name: str,
    label: str,
    size: int = 1,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
    menu_items: list[str] | None = None,
    menu_labels: list[str] | None = None,
    string_type: Literal["regular", "file", "node", "node_list"] = "regular",
    help_text: str | None = None,
    folder: list[str] | None = None,
    disable_when: str | None = None,
    hide_when: str | None = None,
    script_callback: str | None = None,
    script_callback_language: Literal["python", "hscript"] = "python",
) -> dict[str, Any]:
    """Add a new parameter to an HDA definition's interface and save the .hda file.

    It appears on **every instance** of the type. To add one to a single node,
    use `add_spare_parm` instead. To expose a value that already exists on an
    inner node, use `promote_parm` (type, range, menu and the link expression
    follow automatically); use this for new controls with no inner counterpart.

    A button does nothing when pressed without a script_callback: first write
    a function in PythonModule (`set_hda_section`), then pass e.g.
    `script_callback="hou.phm().on_bake()"`. Labels show in the Houdini UI, so
    write them in English.

    Args:
        target: HDA instance node path or node type name.
        kind: float / int / string / toggle / menu / button / ramp_float /
            ramp_color / separator.
        name: Internal name used by expressions and set_parms. E.g. wall_height
        label: UI label, in English. E.g. "Wall Height"
        size: Number of components; only for float/int/string.
        default: Default value. For vectors pass a list or one value to fill
            all components. For menus a token ("b") or 0-based index (1).
        min_value: Slider minimum.
        max_value: Slider maximum.
        menu_items: Choices for the menu kind.
        menu_labels: Display names for those choices.
        string_type: For the string kind: regular / file / node / node_list.
        help_text: Parameter tooltip, in English.
        folder: Folder path to put it in. E.g. ["Controls"]; created if missing.
        disable_when: Disable condition. E.g. `{ usefile == 0 }`
        hide_when: Hide condition. E.g. `{ mode != 1 }`
        script_callback: Script run when the value changes (most kinds) or the
            button is pressed.
        script_callback_language: Language of script_callback: python / hscript.

    Returns:
        Updated interface, the added entry, its component names, folder and saved file.
    """
    definition = require_definition(target)
    group = definition.parmTemplateGroup()
    _reject_conflict(group, name)

    template = build_parm_template(
        kind=kind,
        name=name,
        label=label,
        size=size,
        default=default,
        min_value=min_value,
        max_value=max_value,
        menu_items=menu_items,
        menu_labels=menu_labels,
        string_type=string_type,
        help_text=help_text,
        disable_when=disable_when,
        hide_when=hide_when,
        script_callback=script_callback,
        script_callback_language=script_callback_language,
    )
    _place(group, template, folder)
    _apply_group(definition, group)
    saved = persist(definition)

    return _interface_result(
        definition,
        {
            "added": describe_entry(template),
            "component_names": component_names(template),
            "folder": list(folder or ()),
            "saved_to": saved,
        },
    )


@tool()
@undoable("Promote HDA parameter")
def promote_parm(
    path: str,
    inner: str,
    parm: str,
    name: str | None = None,
    label: str | None = None,
    folder: list[str] | None = None,
    link: bool = True,
    relock: bool = True,
) -> dict[str, Any]:
    """Promote an inner node's parameter to the HDA interface and link it by expression.

    The inner template is lifted **as is**, so type, component count, range,
    menu and default follow. Each inner parameter then gets a
    `ch("../<promoted name>")` expression so changes from outside drive the
    inside.

    If the instance contents are locked, editing is enabled first, expressions
    are set, and the definition is re-baked from this instance: the interface
    and the contents are saved **together**. Afterwards the instance is relocked
    (`relock=True`, like `save_hda_contents`); left unlocked, later definition
    updates (`save_hda_contents`, `reload_hda`) would silently not reach it.
    Nothing is lost by relocking since the contents were just baked. Pass
    relock=False to keep editing.

    Ramps cannot be linked with `ch()`: link=True is rejected. Use link=False to
    only promote and wire the inner ramp by hand.

    Args:
        path: HDA instance node path (an instance is needed to reach inner nodes).
        inner: Relative path of the inner node. E.g. brick_body
        parm: Parameter to promote; use the tuple name for vectors. E.g. size
        name: New name on the interface; keeps the original if omitted.
        label: UI label, in English; keeps the original if omitted.
        folder: Folder path to put it in. E.g. ["Controls"]; created if missing.
        link: If True, link the inner parameter by expression; if False, only promote.
        relock: If True, relock the instance after saving (only relevant with
            link=True); if False, leave it unlocked.

    Returns:
        Updated interface, promoted entry, component names, links, current values and saved file.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. Pass the path of an HDA instance."
        )
    definition = node.type().definition()
    if definition is None:
        raise ValueError(
            f"{path} is a {node.type().name()} node, not an HDA. "
            f"Bake one first with create_hda."
        )

    inner_node = node.node(inner)
    if inner_node is None:
        children = ", ".join(child.name() for child in node.children()) or "(none)"
        raise ValueError(
            f"No node {inner!r} inside {path}. Nodes inside: {children}"
        )

    parm_tuple = inner_node.parmTuple(parm)
    if parm_tuple is None:
        single = inner_node.parm(parm)
        parm_tuple = single.tuple() if single is not None else None
    if parm_tuple is None:
        raise ValueError(
            f"{inner_node.path()} has no parameter {parm!r}. "
            f"Check names with list_parms."
        )

    template = parm_tuple.parmTemplate()
    if link and is_ramp(template):
        raise ValueError(
            f"{inner_node.path()}/{parm} is a ramp and cannot be linked with ch(). "
            f"Promote it with link=False and wire the inner ramp by hand "
            f"(a ch() per point)."
        )
    if name:
        template.setName(name)
    if label:
        template.setLabel(label)

    group = definition.parmTemplateGroup()
    _reject_conflict(group, template.name())
    _place(group, template, folder)
    _apply_group(definition, group)

    promoted_names = component_names(template)
    links: list[dict[str, str]] = []
    # 다시 잠그면 안쪽 노드가 정의에서 새로 만들어져 inner_node 참조가 죽는다. 먼저 뽑는다.
    inner_path = inner_node.path()
    if link:
        # 잠긴 내용물에는 식을 걸 수 없다. 편집을 열고 나면 정의를 이 인스턴스
        # 내용으로 다시 구워야 다른 인스턴스에도 식이 간다.
        node.allowEditingOfContents()
        relative = inner_node.relativePathTo(node)
        is_string = template.type() == hou.parmTemplateType.String
        function = "chs" if is_string else "ch"
        for component, promoted in zip(parm_tuple, promoted_names):
            expression = f'{function}("{relative}/{promoted}")'
            component.setExpression(expression, language=hou.exprLanguage.Hscript)
            links.append({"inner": component.path(), "expression": expression})

    saved = persist(definition, template_node=node if link else None)
    relocked = link and relock
    if relocked:
        # 방금 이 인스턴스 내용으로 정의를 구웠으므로 잠가도 잃는 것이 없다 - 식은
        # 정의에 들어 있다. 풀린 채 두면 이후 정의 갱신이 이 인스턴스에 안 들어온다.
        node.matchCurrentDefinition()

    return _interface_result(
        definition,
        {
            "path": node.path(),
            "inner": inner_path,
            "promoted": describe_entry(template),
            "component_names": promoted_names,
            "links": links,
            "linked": link,
            "relocked": relocked,
            "values": list(node.parmTuple(template.name()).eval())
            if node.parmTuple(template.name()) is not None
            else None,
            "saved_to": saved,
        },
    )


@tool()
@undoable("Remove HDA parameter")
def remove_hda_parm(target: str, name: str) -> dict[str, Any]:
    """Remove a parameter or folder from the HDA interface.

    A folder name removes everything inside it. Check the structure with
    `hda_interface` first. The parameter disappears from every instance, and
    inner expressions that referenced it break.

    Args:
        target: HDA instance node path or node type name.
        name: Internal name of the parameter/folder to remove; tuple name for vectors.

    Returns:
        Updated interface, the removed entry and saved file.
    """
    definition = require_definition(target)
    group = definition.parmTemplateGroup()
    template = group.find(name)
    if template is None:
        raise ValueError(
            f"{definition.nodeTypeName()} interface has no {name!r}. "
            f"Current top-level entries: {', '.join(top_level_names(group)) or '(none)'}"
        )

    removed = describe_entry(template)
    group.remove(template)
    _apply_group(definition, group)
    saved = persist(definition)
    return _interface_result(definition, {"removed": removed, "saved_to": saved})


@tool()
@undoable("Reorder HDA parameters")
def reorder_hda_parms(target: str, order: list[str]) -> dict[str, Any]:
    """Reorder the top-level entries of the HDA interface.

    Folders move as a whole, keeping their inner order. `order` must list
    **every** current top-level name (so nothing is dropped silently); the names
    are in `top_level` of `hda_interface`.

    Args:
        target: HDA instance node path or node type name.
        order: All top-level entry names in the desired order. E.g. ["size", "controls"]

    Returns:
        Updated interface, the previous order and the new order.
    """
    definition = require_definition(target)
    group = definition.parmTemplateGroup()
    current = top_level_names(group)

    if sorted(order) != sorted(current):
        missing = [n for n in current if n not in order]
        unknown = [n for n in order if n not in current]
        detail = []
        if missing:
            detail.append(f"missing: {', '.join(missing)}")
        if unknown:
            detail.append(f"unknown names: {', '.join(unknown)}")
        raise ValueError(
            f"order does not match the current top-level entries. {'; '.join(detail)}. "
            f"Current order: {', '.join(current)}"
        )

    templates = {template.name(): template for template in group.parmTemplates()}
    rebuilt = hou.ParmTemplateGroup()
    for entry in order:
        rebuilt.append(templates[entry])
    _apply_group(definition, rebuilt)
    saved = persist(definition)

    return _interface_result(
        definition, {"was": current, "now": order, "saved_to": saved}
    )


def _range_cast(template: hou.ParmTemplate):
    """범위 값을 템플릿 타입에 맞춘다. Int 템플릿에 1.5 를 주면 SWIG TypeError 가 난다(실측)."""
    return int if isinstance(template, hou.IntParmTemplate) else float


def _set_default(template: hou.ParmTemplate, default: Any) -> None:
    """템플릿 종류에 맞춰 기본값을 편다. 종류마다 받는 파이썬 타입이 다르다."""
    size = template.numComponents() if hasattr(template, "numComponents") else 1
    values = list(default) if isinstance(default, (list, tuple)) else [default] * size

    if isinstance(template, hou.ToggleParmTemplate):
        template.setDefaultValue((bool(values[0]),))
    elif isinstance(template, hou.MenuParmTemplate):
        # 튜플이 아니라 맨 int 를 받는다(실측). 토큰 문자열도 인덱스로 푼다.
        template.setDefaultValue(menu_index(template.menuItems(), default))
    elif isinstance(template, hou.StringParmTemplate):
        template.setDefaultValue(tuple(str(v) for v in values))
    elif isinstance(template, hou.IntParmTemplate):
        template.setDefaultValue(tuple(int(v) for v in values))
    elif isinstance(template, hou.FloatParmTemplate):
        template.setDefaultValue(tuple(float(v) for v in values))
    else:
        raise ValueError(
            f"The {type(template).__name__.replace('ParmTemplate', '').lower()} kind "
            f"does not support changing default."
        )


@tool()
@undoable("Edit HDA parameter")
def edit_hda_parm(
    target: str,
    name: str,
    label: str | None = None,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
    disable_when: str | None = None,
    hide_when: str | None = None,
    help_text: str | None = None,
    script_callback: str | None = None,
    script_callback_language: Literal["python", "hscript"] = "python",
) -> dict[str, Any]:
    """Edit an existing HDA interface parameter in place.

    Removing and re-adding with `remove_hda_parm` + `add_hda_parm` breaks inner
    `ch()`/`chs()` expressions even under the same name. This edits the template
    where it stands, keeping instance expressions and values.

    The kind, component count (size) and menu items cannot be changed; to change
    them, recreate the parameter with `remove_hda_parm` + `add_hda_parm` and
    re-link with `promote_parm`. Folders cannot be edited here either; rebuild
    them with `remove_hda_parm` / `add_hda_parm`. Only arguments you pass are changed.

    Args:
        target: HDA instance node path or node type name.
        name: Internal name of the parameter to edit; a vector uses its tuple
            name (e.g. size, not t).
        label: New label, in English.
        default: New default. For vectors pass a list or one value to fill all
            components. For menus a token ("b") or 0-based index (1).
        min_value: New slider minimum; float/int only (truncated for int).
        max_value: New slider maximum; float/int only (truncated for int).
        disable_when: Disable condition. E.g. `{ usefile == 0 }`
        hide_when: Hide condition. E.g. `{ mode != 1 }`
        help_text: New tooltip, in English.
        script_callback: New callback script.
        script_callback_language: Language of script_callback: python / hscript.

    Returns:
        Updated interface, the edited entry and saved file.
    """
    definition = require_definition(target)
    group = definition.parmTemplateGroup()
    template = group.find(name)
    if template is None:
        raise ValueError(
            f"{definition.nodeTypeName()} interface has no {name!r}. "
            f"Current top-level entries: {', '.join(top_level_names(group)) or '(none)'}. "
            f"If it is inside a folder, pass the parameter's own internal name, not the folder's."
        )
    if is_multiparm(template) or folder_children(template) is not None:
        raise ValueError(
            f"{name!r} is a folder. edit_hda_parm edits a single parameter. "
            f"To change the folder structure use remove_hda_parm / add_hda_parm."
        )

    if label is not None:
        template.setLabel(label)
    if default is not None:
        _set_default(template, default)
    if min_value is not None:
        if not hasattr(template, "setMinValue"):
            raise ValueError(
                f"The {type(template).__name__.replace('ParmTemplate', '').lower()} kind "
                f"has no min_value (only float/int do)."
            )
        template.setMinValue(_range_cast(template)(min_value))
    if max_value is not None:
        if not hasattr(template, "setMaxValue"):
            raise ValueError(
                f"The {type(template).__name__.replace('ParmTemplate', '').lower()} kind "
                f"has no max_value (only float/int do)."
            )
        template.setMaxValue(_range_cast(template)(max_value))
    if disable_when is not None:
        template.setDisableWhen(disable_when)
    if hide_when is not None:
        template.setConditional(hou.parmCondType.HideWhen, hide_when)
    if help_text is not None:
        template.setHelp(help_text)
    if script_callback is not None:
        if script_callback_language not in ("python", "hscript"):
            raise ValueError(
                f"script_callback_language must be python or hscript: "
                f"{script_callback_language!r}"
            )
        template.setScriptCallback(script_callback)
        template.setScriptCallbackLanguage(
            hou.scriptLanguage.Python
            if script_callback_language == "python"
            else hou.scriptLanguage.Hscript
        )

    group.replace(name, template)
    _apply_group(definition, group)
    saved = persist(definition)

    return _interface_result(
        definition, {"edited": describe_entry(template), "saved_to": saved}
    )
