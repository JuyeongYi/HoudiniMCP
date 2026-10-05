"""Shared engine that sets parameter values. Has no tools, so it is not listed in TOOL_MODULES.

`set_parms` 와 `create_node(parms=...)` 가 함께 쓴다. 전에는 값을 그대로
`parm.set()` 에 넘겨서 Houdini 원문 예외('Invalid menu item')가 모델에게 그대로
갔고, 벡터는 거절했고, 틀린 이름에는 후보가 없었다.

여기서 하는 일:

- **먼저 전부 검증하고 그다음에 건다.** 이름 하나가 틀려 절반만 걸리는 일이 없다.
- 벡터(`t`)에 리스트를 주면 `parmTuple` 로 건다. 성분 이름(`tx`)도 그대로 받는다.
- 메뉴는 **인스턴스** `parm.menuItems()` 로 대조한다(동적 메뉴도 채워진다).
  토큰·라벨·정수 인덱스를 모두 받는다. 메뉴가 붙은 정수 파라미터는 토큰을
  거부하므로(실측) 인덱스로 바꿔 건다.
- 이름에 `:` 가 든 USD 속성 이름(`inputs:intensity`)은 `hou.text.encode` 로 다시
  찾는다(LOP 노드의 파라미터 이름 규칙).
- 없는 이름이면 비슷한 이름 5개와 `list_parms` 안내를 준다.
- 버튼이면 `press_button`, 램프면 `set_ramp` 로 안내한다.
- 식·키프레임이 걸린 파라미터는 값이 무시될 수 있어 경고한다.
- 건 뒤 실제 eval 값을 돌려준다 - 들어갔는지 눈으로 확인할 수 있게.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/Parm.html
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import hou

from ._common import jsonable, suggest

ParmValue = float | int | str | bool | list[float] | list[int] | list[str]
"""파라미터로 받을 수 있는 값. 벡터는 리스트로 통째로 주거나 성분 이름으로 준다."""

MAX_LISTED_MENU = 30


@dataclass
class _Plan:
    """검증을 마친 설정 하나."""

    name: str
    target: Any  # hou.Parm 또는 hou.ParmTuple
    value: Any
    warnings: list[str] = field(default_factory=list)


_INTERPOLATION = re.compile(
    r"^(bezier|linear|constant|cubic|ease|easein|easeout|easep|easeinp|easeoutp|"
    r"qlinear|quintic|spline|match|matchin|matchout|repeat|repeatt|cycle|cyclet|"
    r"cycleoffset|cycleoffsett|vmatch|vmatchin|vmatchout)\(\)$"
)
"""키프레임이 붙이는 보간 식. 이것뿐이면 식이 아니라 키프레임이다."""


def _template_type(template: hou.ParmTemplate) -> str:
    return str(template.type()).rsplit(".", 1)[-1]


def find_parm(node: hou.Node, name: str) -> hou.Parm | hou.ParmTuple | None:
    """이름으로 파라미터나 파라미터 튜플을 찾는다. USD 속성 이름도 받는다."""
    for candidate in (name, _encoded(name)):
        if not candidate:
            continue
        parm = node.parm(candidate)
        if parm is not None:
            return parm
        tuple_parm = node.parmTuple(candidate)
        if tuple_parm is not None:
            return tuple_parm
    return None


def _encoded(name: str) -> str | None:
    """`inputs:intensity` 같은 이름을 Houdini 파라미터 이름 규칙으로 인코딩한다."""
    if ":" not in name:
        return None
    try:
        return hou.text.encode(name)
    except (AttributeError, hou.Error):
        return None


def not_found(node: hou.Node, name: str) -> ValueError:
    """없는 이름이면 비슷한 이름과 다음 호출을 알려 준다."""
    names = [p.name() for p in node.parms()] + [t.name() for t in node.parmTuples()]
    labels = {p.parmTemplate().label().lower(): p.name() for p in node.parms()}
    close = suggest(name, names)
    by_label = [labels[label] for label in suggest(name.lower(), labels)]
    hints = list(dict.fromkeys(close + by_label))[:5]
    listed = f" Similar: {', '.join(hints)}." if hints else ""
    return ValueError(
        f"{node.path()} has no parameter {name!r}.{listed} "
        f"Search names and labels with list_parms(path={node.path()!r}, search={name!r})."
    )


def menu_items(parm: hou.Parm) -> tuple[list[str], list[str]]:
    """인스턴스 메뉴 항목과 라벨. 동적(스크립트) 메뉴도 여기서는 채워진다."""
    try:
        items = list(parm.menuItems() or [])
        labels = list(parm.menuLabels() or [])
    except (hou.OperationFailed, AttributeError):
        return [], []
    return items, labels


def _menu_is_strict(template: hou.ParmTemplate) -> bool:
    """토큰을 강제하는 메뉴인지. replace 류 메뉴는 자유 문자열을 받는다."""
    getter = getattr(template, "menuType", None)
    if getter is None:
        return True
    try:
        kind = str(getter()).rsplit(".", 1)[-1]
    except hou.OperationFailed:
        return True
    return kind in ("Normal", "Mini")


def _menu_listing(items: list[str], labels: list[str]) -> str:
    pairs = [
        f"{item}({labels[i]})" if i < len(labels) and labels[i] and labels[i] != item else item
        for i, item in enumerate(items[:MAX_LISTED_MENU])
    ]
    more = f" and {len(items) - MAX_LISTED_MENU} more" if len(items) > MAX_LISTED_MENU else ""
    return ", ".join(pairs) + more


def _resolve_menu(parm: hou.Parm, value: Any) -> Any:
    """메뉴 파라미터에 넣을 값을 정한다. 틀리면 쓸 수 있는 값을 나열한다."""
    template = parm.parmTemplate()
    items, labels = menu_items(parm)
    if not items or isinstance(value, bool):
        return value
    strict = _menu_is_strict(template)
    kind = _template_type(template)

    if isinstance(value, str):
        if value in items:
            token = value
        else:
            lowered = [label.lower() for label in labels]
            if value.lower() in lowered:
                token = items[lowered.index(value.lower())]
            elif not strict:
                return value
            else:
                raise ValueError(
                    f"{parm.path()}: {value!r} is not a menu value. Valid values: "
                    f"{_menu_listing(items, labels)}. Pass a token or a 0-based integer index."
                )
        # 메뉴가 달린 정수 파라미터는 토큰을 받지 않고 인덱스를 저장한다(실측:
        # 토큰이 '2','5','9' 인 메뉴에 1 을 걸면 1 로 읽힌다). 인덱스로 건다.
        if kind == "Int":
            return items.index(token)
        return token

    if isinstance(value, int):
        in_range = 0 <= value < len(items)
        if kind == "String" and in_range:
            # 문자열 메뉴는 정수를 받지 않는다(Houdini 가 C++ 오버로드 목록을 뱉는다).
            # 0부터 센 인덱스를 토큰으로 바꾼다.
            return items[value]
        if strict and not in_range:
            raise ValueError(
                f"{parm.path()}: menu index {value} is out of range (0-{len(items) - 1}). "
                f"Valid values: {_menu_listing(items, labels)}"
            )
        if kind == "String":
            return str(value)
    return value


def _animated(parm: hou.Parm) -> str | None:
    """식이나 키가 걸려 있으면 무엇이 걸렸는지."""
    try:
        keys = parm.keyframes()
    except hou.OperationFailed:
        return None
    if not keys:
        return None
    # 키프레임을 찍으면 키마다 bezier() 같은 보간 식이 붙는다(실측). 키가 둘
    # 이상이거나, 시각이 0 이 아니거나, 식이 보간 함수뿐이면 키프레임으로 알린다.
    # 식이라고 부르는 것은 식을 직접 건 시간 무관한 키 하나일 때뿐이다.
    key = keys[0]
    if len(keys) > 1 or key.time() != 0.0:
        return f"{len(keys)} keyframe(s)"
    try:
        expression = key.expression()
    except hou.OperationFailed:
        return f"{len(keys)} keyframe(s)"
    if _INTERPOLATION.match(expression.strip()):
        return f"{len(keys)} keyframe(s)"
    return f"expression {expression!r}"


WRANGLE_CODE_PARMS = ("snippet", "vexsnippet")
"""wrangle 의 VEX 코드가 들어가는 파라미터. vex 팩의 create_wrangle/update_wrangle 로만 쓴다."""


def _refuse_wrangle_code(node: hou.Node, name: str) -> None:
    """wrangle 코드를 일반 파라미터처럼 걸지 못하게 한다.

    create_wrangle/update_wrangle 은 코드를 먼저 컴파일하고, 새로 만드는 위치·방향류 어트리뷰트에
    type info 가 빠졌는지 본다. 여기서 코드를 바로 걸면 그 둘을 건너뛴다(진입점은 하나).
    """
    if name not in WRANGLE_CODE_PARMS:
        return
    parm = node.parm(name)
    if parm is None or parm.parmTemplate().type() != hou.parmTemplateType.String:
        return
    raise ValueError(
        f"{name!r} on {node.path()} is wrangle VEX code. Write it with create_wrangle (new node) "
        f"or update_wrangle (existing node) from the vex package: they compile-check the code first "
        f"and check the type info of new position/direction attributes. Call load_package(\"vex\") "
        f"if it is not loaded. To create the node here without code, leave {name!r} out."
    )


def _plan_one(node: hou.Node, name: str, value: Any) -> _Plan:
    _refuse_wrangle_code(node, name)
    target = find_parm(node, name)
    if target is None:
        raise not_found(node, name)

    if isinstance(target, hou.ParmTuple):
        if len(target) == 1:
            target = target[0]
        else:
            components = [p.name() for p in target]
            if not isinstance(value, (list, tuple)):
                raise ValueError(
                    f"{name!r} is a vector with {len(target)} components. Pass a list of values, or "
                    f"set the components by name: {', '.join(components)}"
                )
            if len(value) != len(target):
                raise ValueError(
                    f"{name!r} has {len(target)} components ({', '.join(components)}) but got "
                    f"{len(value)} value(s)."
                )
            plan = _Plan(name, target, tuple(value))
            for parm in target:
                reason = _animated(parm)
                if reason:
                    plan.warnings.append(
                        f"{parm.name()} has {reason}, so the value may be ignored. "
                        f"Remove it with clear_expression, then set the value again."
                    )
            return plan

    parm = target
    template = parm.parmTemplate()
    kind = _template_type(template)
    if kind == "Button":
        raise ValueError(
            f"{parm.path()} is a button. Press it instead of setting a value: "
            f"press_button(path={node.path()!r}, name={parm.name()!r})"
        )
    if kind == "Ramp":
        raise ValueError(
            f"{parm.path()} is a ramp. Use set_ramp(path={node.path()!r}, name={parm.name()!r}, "
            f"keys=[{{'pos': 0, 'value': 0}}, {{'pos': 1, 'value': 1}}])."
        )
    if isinstance(value, (list, tuple)):
        tuple_parm = parm.tuple()
        if tuple_parm is not None and len(tuple_parm) == len(value) and len(value) > 1:
            return _plan_one(node, tuple_parm.name(), list(value))
        raise ValueError(f"{parm.path()} takes a single value. Pass one value, not a list.")

    plan = _Plan(parm.name(), parm, _resolve_menu(parm, value))
    reason = _animated(parm)
    if reason:
        plan.warnings.append(
            f"{parm.name()} has {reason}, so the value may be ignored. Remove it with "
            f"clear_expression, then set the value again."
        )
    if parm.isLocked():
        raise ValueError(
            f"{parm.path()} is locked. Unlock it with lock_parm(path={node.path()!r}, names=[{parm.name()!r}], "
            f"locked=False), then set the value again."
        )
    return plan


def _set(plan: _Plan) -> None:
    target, value = plan.target, plan.value
    if isinstance(target, hou.ParmTuple):
        target.set(value)
        return
    try:
        target.set(value)
    except TypeError:
        # 메뉴가 달린 정수 파라미터에 토큰이 들어간 경우(검증을 통과한 토큰).
        items, _ = menu_items(target)
        if isinstance(value, str) and value in items:
            target.set(items.index(value))
        else:
            raise


def _evaluated(target: Any) -> Any:
    """건 뒤의 실제 값. 메뉴는 인덱스가 아니라 토큰으로 보여 준다."""
    if isinstance(target, hou.ParmTuple):
        return jsonable(target.eval())
    items, _labels = menu_items(target)
    if items:
        if _template_type(target.parmTemplate()) == "Int":
            # 정수 메뉴의 evalAsString 은 '1' 같은 인덱스다. 토큰으로 바꿔 준다.
            index = target.eval()
            if isinstance(index, int) and 0 <= index < len(items):
                return items[index]
            return jsonable(index)
        return target.evalAsString()
    return jsonable(target.eval())


def apply_parms(node: hou.Node, parms: dict[str, Any], run_callbacks: bool = False) -> dict[str, Any]:
    """파라미터를 검증한 뒤 전부 건다.

    돌려주는 것: {"applied": [{name, value}], "warnings": [...]}. 검증에서 하나라도
    틀리면 아무것도 걸지 않고 실패한다. 거는 도중 Houdini 가 거절하면 무엇이 이미
    걸렸는지 에러에 담는다.

    run_callbacks 면 값을 건 뒤 그 파라미터의 콜백 스크립트를 UI 에서 고친 것처럼 돌린다.
    `parm.set()` 은 콜백을 부르지 않는다(실측). 돌린 것은 "callbacks" 에 싣는다.
    """
    plans = [_plan_one(node, name, value) for name, value in parms.items()]
    applied: list[dict[str, Any]] = []
    warnings: list[str] = []
    for plan in plans:
        try:
            _set(plan)
        except (hou.Error, TypeError, ValueError) as exc:
            done = ", ".join(a["name"] for a in applied) or "none"
            raise ValueError(
                f"Could not set {plan.name} on {node.path()} ({exc}). Already set: {done}. "
                f"Check the accepted values with parm_info."
            ) from exc
        applied.append({"name": plan.name, "value": _evaluated(plan.target)})
        warnings.extend(plan.warnings)
    callbacks = _run_callbacks(plans, warnings) if run_callbacks else []
    return {"applied": applied, "warnings": warnings, "callbacks": callbacks}


def _run_callbacks(plans: list[_Plan], warnings: list[str]) -> list[str]:
    """값을 건 파라미터 가운데 콜백이 있는 것을 돌린다. 실패는 경고로 남긴다."""
    ran: list[str] = []
    for plan in plans:
        targets = list(plan.target) if isinstance(plan.target, hou.ParmTuple) else [plan.target]
        # 벡터는 성분이 콜백 하나를 함께 쓴다. 한 번만 돌린다.
        parm = targets[0]
        if not parm.parmTemplate().scriptCallback():
            continue
        try:
            parm.pressButton()
        except hou.Error as exc:
            warnings.append(f"The callback of {plan.name} failed: {str(exc).strip()[:300]}")
            continue
        ran.append(plan.name)
    return ran


def apply_many(batch: dict[str, dict[str, Any]], run_callbacks: bool = False) -> list[dict[str, Any]]:
    """여러 노드의 파라미터. 모든 노드의 모든 값을 먼저 검증한 뒤 건다.

    노드 경로나 이름 하나라도 틀리면 아무것도 걸지 않는다. 거는 도중 Houdini 가 거절하면
    무엇이 이미 걸렸는지 에러에 담는다(호출 전체가 Undo 하나라 Ctrl+Z 로 되돌릴 수 있다).
    """
    from ._common import require

    planned: list[tuple[hou.Node, list[_Plan]]] = []
    for path, parms in batch.items():
        if not parms:
            raise ValueError(f"No parameters given for {path}. Pass at least one name/value pair or leave the node out.")
        node = require(path)
        try:
            planned.append((node, [_plan_one(node, name, value) for name, value in parms.items()]))
        except ValueError as exc:
            raise ValueError(f"{path}: {exc} Nothing was set.") from exc

    results = []
    done: list[str] = []
    for node, plans in planned:
        applied: list[dict[str, Any]] = []
        warnings: list[str] = []
        for plan in plans:
            try:
                _set(plan)
            except (hou.Error, TypeError, ValueError) as exc:
                raise ValueError(
                    f"Could not set {plan.name} on {node.path()} ({exc}). Already set: "
                    f"{', '.join(done) or 'none'}. Undo this call with undo, or fix the value and call again."
                ) from exc
            applied.append({"name": plan.name, "value": _evaluated(plan.target)})
            warnings.extend(plan.warnings)
            done.append(f"{node.path()}/{plan.name}")
        entry: dict[str, Any] = {"path": node.path(), "applied": applied}
        if run_callbacks:
            entry["callbacks"] = _run_callbacks(plans, warnings)
        if warnings:
            entry["warnings"] = warnings
        results.append(entry)
    return results

