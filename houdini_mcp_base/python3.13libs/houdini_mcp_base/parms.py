"""Inspect node parameters: names, current values, types, menus, ramps.

You need to know what parameters a node has, what their values are now, and what values can go in
to use set_parms properly. A node has hundreds of parameters, so narrow down with
name patterns and label search.

Menu items are read from the **instance** `parm.menuItems()`. menuItems() on the template is an empty list
for dynamic menus filled by script (attribute names, colorspaces, etc.).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import fnmatch
from typing import Any

import hou

from houdini_mcp import tool

from ._common import jsonable, require
from .parmset import find_parm, menu_items, not_found

MAX_MENU_ITEMS = 40
"""How many menu items to show. Some, like the node type list, have hundreds."""

MAX_LISTED = 300
"""Upper limit on parameters list_parms returns at once."""


def _template_type(template: hou.ParmTemplate) -> str:
    return str(template.type()).rsplit(".", 1)[-1]


def _folder(parm: hou.Parm) -> str | None:
    """Folder path containing the parameter. E.g. "Transform/Pivot"."""
    try:
        labels = parm.containingFolders()
    except (hou.OperationFailed, AttributeError):
        return None
    return "/".join(labels) if labels else None


def _describe(parm: hou.Parm, detailed: bool = False) -> dict[str, Any]:
    """Summarize one parameter."""
    template = parm.parmTemplate()
    kind = _template_type(template)
    entry: dict[str, Any] = {
        "name": parm.name(),
        "label": template.label(),
        "type": kind,
        "value": jsonable(parm.eval()) if kind != "Button" else None,
        "at_default": parm.isAtDefault(),
    }

    tuple_parm = parm.tuple()
    if tuple_parm is not None and len(tuple_parm) > 1:
        # For a vector component, tell what name to give set_parms.
        entry["component_of"] = tuple_parm.name()
        entry["components"] = [p.name() for p in tuple_parm]

    if parm.isDisabled():
        entry["disabled"] = True
    if parm.isLocked():
        entry["locked"] = True
    expression = _expression(parm)
    if expression is not None:
        entry["expression"] = expression
    folder = _folder(parm)
    if folder:
        entry["folder"] = folder

    if detailed:
        entry.update(_details(parm, template))
    return entry


def _expression(parm: hou.Parm) -> str | None:
    """The expression if one is attached. Otherwise None."""
    try:
        return parm.expression()
    except hou.OperationFailed:
        return None


def _menu(parm: hou.Parm, template: hou.ParmTemplate) -> dict[str, Any]:
    """Menu items and kind. Read from the instance first, and fall back to the template if empty."""
    items, labels = menu_items(parm)
    source = "instance"
    if not items:
        getter = getattr(template, "menuItems", None)
        if getter is not None:
            try:
                items = list(getter() or [])
                labels = list(getattr(template, "menuLabels", lambda: [])() or [])
                source = "template"
            except hou.OperationFailed:
                items = []
    out: dict[str, Any] = {}
    menu_type = getattr(template, "menuType", None)
    script = ""
    script_getter = getattr(template, "itemGeneratorScript", None)
    if script_getter is not None:
        try:
            script = script_getter() or ""
        except hou.OperationFailed:
            script = ""
    if menu_type is not None:
        try:
            kind = str(menu_type()).rsplit(".", 1)[-1]
        except hou.OperationFailed:
            kind = None
        if kind:
            out["menu_type"] = kind
            # Normal/Mini accept only values in the menu. Replace types are free input.
            out["menu_strict"] = kind in ("Normal", "Mini")
    if script:
        out["dynamic_menu"] = True
    if items:
        out["menu"] = [
            {"value": v, "label": labels[i] if i < len(labels) else v}
            for i, v in enumerate(items[:MAX_MENU_ITEMS])
        ]
        out["menu_source"] = source
        if len(items) > MAX_MENU_ITEMS:
            out["menu_truncated"] = len(items)
    elif script:
        out["menu_note"] = "Script-generated menu that is empty right now. Connect inputs, cook, then look again."
    return out


def _details(parm: hou.Parm, template: hou.ParmTemplate) -> dict[str, Any]:
    """Value range, menu, help, ramp keys, button callback."""
    out: dict[str, Any] = {}
    kind = _template_type(template)

    default = getattr(template, "defaultValue", None)
    if default is not None:
        try:
            out["default"] = jsonable(default())
        except hou.OperationFailed:
            pass

    for key, getter in (("min", "minValue"), ("max", "maxValue")):
        method = getattr(template, getter, None)
        if method is None:
            continue
        try:
            out[key] = method()
        except hou.OperationFailed:
            pass

    out.update(_menu(parm, template))

    if kind == "Ramp":
        value = parm.eval()
        if isinstance(value, hou.Ramp):
            out["ramp"] = jsonable(value)
            out["ramp_note"] = "Pass keys back to set_ramp as-is."
    if kind == "Button":
        try:
            script = template.scriptCallback()
        except (hou.OperationFailed, AttributeError):
            script = ""
        if script:
            out["callback"] = script[:500]
        out["press_with"] = "press_button"

    help_text = getattr(template, "help", None)
    if help_text is not None:
        try:
            text = help_text()
        except hou.OperationFailed:
            text = ""
        if text:
            out["help"] = text
    return out


def _matches_search(parm: hou.Parm, words: list[str]) -> bool:
    """Whether the search term appears in any of name, label, folder and tooltip."""
    template = parm.parmTemplate()
    haystack = [parm.name(), template.label()]
    folder = _folder(parm)
    if folder:
        haystack.append(folder)
    try:
        haystack.append(template.help() or "")
    except hou.OperationFailed:
        pass
    text = " ".join(haystack).lower()
    return any(word in text for word in words)


@tool()
def list_parms(
    path: str,
    pattern: str = "*",
    changed_only: bool = False,
    names: list[str] | None = None,
    spare_only: bool = False,
    search: str | None = None,
    detailed: bool = False,
) -> dict[str, Any]:
    """List a node's parameters with name, label, type and current value, plus the node comment.

    Nodes can have hundreds of parameters, so narrow the query. If you do not know the name,
    use `search` to match labels, folders and tooltips - you think in concepts like
    "initial velocity", which name wildcards do not catch.

    - Read a few values: `names=["tx", "sizex"]`
    - Only modified ones: `changed_only=True`
    - Only added spare parameters: `spare_only=True` (candidates for remove_spare_parm)

    Args:
        path: Node path.
        pattern: Name wildcard, case-insensitive. Several patterns separated by spaces match
            if any matches (OR). E.g. "size*", "t?", "*color* *pattern*".
        changed_only: If True, only parameters that differ from their default.
        names: Parameter names to read. If given, pattern is ignored. Vector names (t) work.
        spare_only: If True, only spare parameters.
        search: Words to find in name, label, folder and tooltip; several separated by spaces (OR).
            E.g. "velocity", "sub step".
        detailed: If True, also return each parameter's default, range, menu and help.
    """
    node = require(path)
    if names:
        matched: list[hou.Parm] = []
        for name in names:
            target = find_parm(node, name)
            if target is None:
                raise not_found(node, name)
            matched.extend(target if isinstance(target, hou.ParmTuple) else [target])
    else:
        # Same rule as node_type_info(parm_pattern): matches if any of the whitespace-separated patterns match.
        patterns = [part.lower() for part in pattern.split()] or ["*"]
        matched = [
            p for p in node.parms()
            if any(fnmatch.fnmatchcase(p.name().lower(), part) for part in patterns)
        ]

    if spare_only:
        spare = {p.name() for p in node.spareParms()}
        matched = [p for p in matched if p.name() in spare]
    if changed_only:
        matched = [p for p in matched if not p.isAtDefault()]
    if search:
        words = [w.lower() for w in search.split() if w]
        matched = [p for p in matched if _matches_search(p, words)]

    shown = matched[:MAX_LISTED]
    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "count": len(matched),
        "parms": [_describe(parm, detailed) for parm in shown],
    }
    if len(matched) > MAX_LISTED:
        result["truncated"] = f"Showing {MAX_LISTED} of {len(matched)}. Narrow with pattern or search."
    if not matched and (search or pattern.strip() not in ("", "*")):
        result["hint"] = "No matches. Pass a word from the label in search, or use pattern='*' to see all."
    return result


@tool()
def parm_info(path: str, name: str) -> dict[str, Any]:
    """One parameter in detail: default, range, menu items and kind, help, ramp keys.

    Look here first when you do not know which values are allowed. Menus are read from this
    node instance, so dynamic menus filled from inputs show up. If `menu_strict` is True
    only tokens in the menu are accepted.

    Args:
        path: Node path.
        name: Parameter name; for a vector, a component name. E.g. sizex, type.
    """
    node = require(path)
    target = find_parm(node, name)
    if target is None:
        raise not_found(node, name)
    if isinstance(target, hou.ParmTuple):
        if len(target) != 1:
            components = ", ".join(p.name() for p in target)
            raise ValueError(
                f"{name!r} is a vector parameter. Look up a component instead: {components}"
            )
        target = target[0]

    described = _describe(target, detailed=True)
    # Parameters alone lack context. Also give what the node is for.
    described["node"] = {"path": node.path(), "comment": node.comment()}
    return described
