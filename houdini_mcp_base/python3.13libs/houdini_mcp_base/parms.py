"""Inspect node parameters: names, current values, types, menus, ramps.

노드에 어떤 파라미터가 있는지, 지금 값이 무엇인지, 어떤 값을 넣을 수 있는지를
알아야 set_parms 를 제대로 쓸 수 있다. 노드마다 파라미터가 수백 개라 이름
패턴·라벨 검색으로 좁혀 본다.

메뉴 항목은 **인스턴스** `parm.menuItems()` 로 읽는다. 템플릿의 menuItems() 는
스크립트로 채우는 동적 메뉴(어트리뷰트 이름, 컬러스페이스 등)에서 빈 목록이다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import fnmatch
from typing import Any

import hou

from houdini_mcp import tool

from ._common import jsonable, require
from .parmset import find_parm, menu_items, not_found

MAX_MENU_ITEMS = 40
"""메뉴 항목을 몇 개까지 보여줄지. 노드 타입 목록처럼 수백 개인 것도 있다."""

MAX_LISTED = 300
"""list_parms 가 한 번에 돌려줄 파라미터 수 상한."""


def _template_type(template: hou.ParmTemplate) -> str:
    return str(template.type()).rsplit(".", 1)[-1]


def _folder(parm: hou.Parm) -> str | None:
    """파라미터가 들어 있는 폴더 경로. 예: "Transform/Pivot"."""
    try:
        labels = parm.containingFolders()
    except (hou.OperationFailed, AttributeError):
        return None
    return "/".join(labels) if labels else None


def _describe(parm: hou.Parm, detailed: bool = False) -> dict[str, Any]:
    """파라미터 하나를 요약한다."""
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
        # 벡터 성분이면 set_parms 에 어떤 이름을 줘야 하는지 알려 준다.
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
    """식이 걸려 있으면 그 식. 아니면 None."""
    try:
        return parm.expression()
    except hou.OperationFailed:
        return None


def _menu(parm: hou.Parm, template: hou.ParmTemplate) -> dict[str, Any]:
    """메뉴 항목과 종류. 인스턴스에서 먼저 읽고, 비면 템플릿으로 내려간다."""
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
            # Normal/Mini 는 메뉴에 있는 값만 받는다. Replace 류는 자유 입력이다.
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
    """값 범위, 메뉴, 도움말, 램프 키, 버튼 콜백."""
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
    """이름·라벨·폴더·툴팁에 검색어가 하나라도 들어 있는지."""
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
        # node_type_info(parm_pattern) 과 같은 규칙: 공백으로 가른 패턴 중 하나라도 맞으면.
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
    # 파라미터만 보면 맥락이 없다. 노드가 무엇을 위한 것인지 함께 준다.
    described["node"] = {"path": node.path(), "comment": node.comment()}
    return described
