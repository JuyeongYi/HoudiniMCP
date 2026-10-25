"""Shared engine that sets parameter values. Has no tools, so it is not listed in TOOL_MODULES.

Shared by `set_parms` and `create_node(parms=...)`. Previously the value was passed straight
to `parm.set()`, so Houdini's raw exception ('Invalid menu item') went to the model as is,
vectors were rejected, and a wrong name offered no candidates.

What it does here:

- **Validate everything first, then apply.** One wrong name never leaves things half applied.
- A list given for a vector (`t`) is applied via `parmTuple`. Component names (`tx`) are accepted as is.
- Menus are checked against the **instance** `parm.menuItems()` (dynamic menus are filled too).
  Tokens, labels and integer indices are all accepted. An integer parameter with a menu rejects
  tokens (measured), so the value is converted to an index and applied.
- USD attribute names containing `:` (`inputs:intensity`) are looked up again with `hou.text.encode`
  (the parameter name rule of LOP nodes).
- For a missing name, 5 similar names and a pointer to `list_parms` are given.
- For a button it points to `press_button`, for a ramp to `set_ramp`.
- A parameter with an expression or keyframes may ignore the value, so a warning is given.
- After applying, the actual eval value is returned - so you can confirm by eye that it went in.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/Parm.html
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import hou

from houdini_mcp import codeguard

from ._common import jsonable, suggest

ParmValue = float | int | str | bool | list[float] | list[int] | list[str]
"""Values accepted for a parameter. A vector is given whole as a list or by component names."""

MAX_LISTED_MENU = 30


@dataclass
class _Plan:
    """One validated setting."""

    name: str
    target: Any  # hou.Parm or hou.ParmTuple
    value: Any
    warnings: list[str] = field(default_factory=list)


_INTERPOLATION = re.compile(
    r"^(bezier|linear|constant|cubic|ease|easein|easeout|easep|easeinp|easeoutp|"
    r"qlinear|quintic|spline|match|matchin|matchout|repeat|repeatt|cycle|cyclet|"
    r"cycleoffset|cycleoffsett|vmatch|vmatchin|vmatchout)\(\)$"
)
"""Interpolation expressions that keyframes attach. If it is only these, it is a keyframe, not an expression."""


def _template_type(template: hou.ParmTemplate) -> str:
    return str(template.type()).rsplit(".", 1)[-1]


def find_parm(node: hou.Node, name: str) -> hou.Parm | hou.ParmTuple | None:
    """Find a parameter or parameter tuple by name. USD attribute names are also accepted."""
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
    """Encode a name like `inputs:intensity` with the Houdini parameter name rule."""
    if ":" not in name:
        return None
    try:
        return hou.text.encode(name)
    except (AttributeError, hou.Error):
        return None


def not_found(node: hou.Node, name: str) -> ValueError:
    """For a missing name, say similar names and the next call."""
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
    """Instance menu items and labels. Dynamic (script) menus are filled here too."""
    try:
        items = list(parm.menuItems() or [])
        labels = list(parm.menuLabels() or [])
    except (hou.OperationFailed, AttributeError):
        return [], []
    return items, labels


def _menu_is_strict(template: hou.ParmTemplate) -> bool:
    """Whether the menu enforces tokens. Replace-type menus accept free strings."""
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


def _match_menu(value: str, items: list[str], labels: list[str]) -> str | None:
    """The token matching a token or label (case-insensitive). None if none."""
    if value in items:
        return value
    lowered = [label.lower() for label in labels]
    if value.lower() in lowered:
        return items[lowered.index(value.lower())]
    return None


def _refreshed_menu(parm: hou.Parm, candidate: str) -> tuple[list[str], list[str]]:
    """Fill and re-read a dynamic menu that only fills after the value changes.

    The signature menu of MaterialX shows only the current value ('default') right after creation.
    Setting the same value again, cooking, or setting another value and restoring it without reading
    all leave it unchanged. After setting another value and reading once, then restoring, the full
    list (color3, vector3 ...) shows (measured, Houdini 22.0). The decision uses the list read after
    restoring - the list while set interleaves the current value, so any token would pass.
    It ends at the original value, so the scene is unchanged. Parameters with keys or expressions
    are not touched.
    """
    # Do not set if it has keys or an expression, or if the trial value itself could be evaluated
    # (backticks) - the value may be evaluated while reading the menu, and this path is also passed by
    # measure_geometry overrides, which are visible in read-only sessions too.
    if _animated(parm) is not None or codeguard.text_reason(candidate):
        return menu_items(parm)
    before = parm.unexpandedString()
    try:
        parm.set(candidate)
        menu_items(parm)
    except (hou.OperationFailed, TypeError):
        pass
    finally:
        parm.set(before)
    return menu_items(parm)


def _resolve_menu(parm: hou.Parm, value: Any) -> Any:
    """Decide the value to put into a menu parameter. If wrong, list the usable values."""
    template = parm.parmTemplate()
    items, labels = menu_items(parm)
    if not items or isinstance(value, bool):
        return value
    strict = _menu_is_strict(template)
    kind = _template_type(template)

    if isinstance(value, str):
        token = _match_menu(value, items, labels)
        if token is None and strict and kind == "String":
            items, labels = _refreshed_menu(parm, value)
            token = _match_menu(value, items, labels)
        if token is None:
            if not strict:
                return value
            raise ValueError(
                f"{parm.path()}: {value!r} is not a menu value. Valid values: "
                f"{_menu_listing(items, labels)}. Pass a token or a 0-based integer index."
            )
        # An integer parameter with a menu does not accept tokens and stores the index (measured:
        # setting 1 on a menu with tokens '2','5','9' reads back as 1). Set it by index.
        if kind == "Int":
            return items.index(token)
        return token

    if isinstance(value, int):
        in_range = 0 <= value < len(items)
        if kind == "String" and in_range:
            # A string menu does not accept integers (Houdini spits out the C++ overload list).
            # Convert the 0-based index to a token.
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
    """What is attached, if an expression or keys are attached."""
    try:
        keys = parm.keyframes()
    except hou.OperationFailed:
        return None
    if not keys:
        return None
    # Setting keyframes attaches an interpolation expression such as bezier() to each key (measured). If there are two
    # or more keys, the time is not 0, or the expression is only an interpolation function, it is reported as keyframes.
    # It is called an expression only when it is a single time-independent key with a hand-set expression.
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
"""Parameters that take wrangle VEX code. Use only through create_wrangle/update_wrangle in the vex pack."""


def _refuse_wrangle_code(node: hou.Node, name: str) -> None:
    """Prevent wrangle code from being set like a normal parameter.

    create_wrangle/update_wrangle compile the code first and check whether newly created
    position/direction-type attributes lack type info. Setting the code directly here would skip both (one entry point).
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
            for parm, item in zip(target, value):
                codeguard.check_parm_value(parm, item)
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

    codeguard.check_parm_value(parm, value)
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
        # A token went into an integer parameter with a menu (a token that passed validation).
        items, _ = menu_items(target)
        if isinstance(value, str) and value in items:
            target.set(items.index(value))
        else:
            raise


def _evaluated(target: Any) -> Any:
    """The actual value after applying. A menu is shown by token, not by index."""
    if isinstance(target, hou.ParmTuple):
        return jsonable(target.eval())
    items, _labels = menu_items(target)
    if items:
        if _template_type(target.parmTemplate()) == "Int":
            # evalAsString of an integer menu is an index like '1'. Convert it to a token.
            index = target.eval()
            if isinstance(index, int) and 0 <= index < len(items):
                return items[index]
            return jsonable(index)
        return target.evalAsString()
    return jsonable(target.eval())


def apply_parms(node: hou.Node, parms: dict[str, Any], run_callbacks: bool = False) -> dict[str, Any]:
    """Validate the parameters and then apply all of them.

    Returns: {"applied": [{name, value}], "warnings": [...]}. If even one fails validation,
    nothing is applied and it fails. If Houdini refuses midway through applying, the error says
    what was already applied.

    With run_callbacks, after applying values the callback script of that parameter is run as if edited in the UI.
    `parm.set()` does not call callbacks (measured). What was run goes into "callbacks".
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
    """Run the callbacks among the parameters whose values were applied. Failures are left as warnings."""
    ran: list[str] = []
    for plan in plans:
        targets = list(plan.target) if isinstance(plan.target, hou.ParmTuple) else [plan.target]
        # For a vector, the components share one callback. Run it only once.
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
    """Parameters of several nodes. Validate all values of all nodes first, then apply.

    If even one node path or name is wrong, nothing is applied. If Houdini refuses midway, the error says
    what was already applied (the whole call is one Undo, so Ctrl+Z can revert it).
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

