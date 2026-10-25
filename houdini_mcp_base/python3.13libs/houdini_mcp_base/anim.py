"""Parameter expressions and keyframes: get/set expressions, set/get/delete keyframes, list animated parms.

set_parms only sets values. Setting an expression instead of a value, or making a value change over time,
needs a different path. It does not depend on the context, so it lives in base.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import codeguard, tool, undoable

LANGUAGES = {"hscript": hou.exprLanguage.Hscript, "python": hou.exprLanguage.Python}

# Interpolation name -> Houdini channel expression. Applying this expression to a value key sets the interpolation.
INTERP_EXPR = {
    "constant": "constant",
    "linear": "linear",
    "cubic": "cubic",
    "bezier": "bezier",
    "ease": "ease",
    "easein": "easein",
    "easeout": "easeout",
    "spline": "spline",
}
INTERPOLATIONS = tuple(INTERP_EXPR)

Language = Literal["hscript", "python"]
Interpolation = Literal["constant", "linear", "cubic", "bezier", "ease", "easein", "easeout", "spline"]

MAX_KEYS = 500
"""Number of keys set_keyframes accepts in one call."""


def _require_parm(path: str, name: str) -> hou.Parm:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    parm = node.parm(name)
    if parm is not None:
        return parm
    tuple_parm = node.parmTuple(name)
    if tuple_parm is not None:
        components = ", ".join(p.name() for p in tuple_parm)
        raise ValueError(
            f"{name!r} is a vector parameter. Use a component name instead: {components}"
        )
    raise ValueError(f"{path} has no such parameter: {name}")


@tool()
def get_expression(path: str, name: str) -> dict[str, Any]:
    """Read the expression set on a parameter.

    The value alone does not show whether it is fixed or computed.

    Args:
        path: Node path.
        name: Parameter name.
    """
    parm = _require_parm(path, name)
    result: dict[str, Any] = {
        "path": path,
        "name": name,
        "value": parm.eval(),
        "keyframes": len(parm.keyframes()),
    }
    try:
        result["expression"] = parm.expression()
        result["language"] = str(parm.expressionLanguage()).rsplit(".", 1)[-1].lower()
    except hou.OperationFailed:
        result["expression"] = None
    return result


@tool()
@undoable("Set expression")
def set_expression(
    path: str, name: str, expression: str, language: Language = "hscript"
) -> dict[str, Any]:
    """Set an expression on a parameter.

    Use it to reference another node's value or to vary with the frame.
    E.g. `ch("../box1/sizex")`, `$F * 0.1`

    Args:
        path: Node path.
        name: Parameter name.
        expression: Expression string.
        language: hscript or python.
    """
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)}: {language!r}")
    parm = _require_parm(path, name)
    codeguard.check_expression(parm.path(), expression, language)
    try:
        parm.setExpression(expression, language=LANGUAGES[language])
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not set the expression: {expression!r} ({exc})") from exc
    return {"path": path, "name": name, "expression": expression, "value": parm.eval()}


@tool()
@undoable("Clear expression")
def clear_expression(path: str, name: str, keep_value: bool = True) -> dict[str, Any]:
    """Remove a parameter's expression and keyframes and turn it back into a plain value. **Keyframe animation is deleted too.**

    Houdini stores expressions on keyframes, so removing the expression means deleting all
    keys. To keep the animation, delete only a range with delete_keyframes instead.
    removed_keyframes in the result tells how many keys disappeared.

    Args:
        path: Node path.
        name: Parameter name.
        keep_value: Keep the value the expression gave at the current frame.
    """
    parm = _require_parm(path, name)
    value = parm.eval()
    removed = len(parm.keyframes())
    try:
        parm.deleteAllKeyframes()
    except hou.OperationFailed:
        pass
    if keep_value:
        parm.set(value)
    return {"path": path, "name": name, "value": parm.eval(), "removed_keyframes": removed}


def _targets(node: hou.Node, name: str, value: Any) -> list[tuple[hou.Parm, Any]]:
    """List of (parameter, value) pairs to key. A vector name (t) is expanded into its components."""
    parm = node.parm(name)
    if parm is not None:
        if isinstance(value, (list, tuple)):
            raise ValueError(f"{parm.path()} takes a single value. For a vector, use the tuple name (e.g. t).")
        return [(parm, value)]
    tuple_parm = node.parmTuple(name)
    if tuple_parm is None:
        raise ValueError(
            f"{node.path()} has no such parameter: {name}. Find the name with list_parms(search=...)."
        )
    if value is None:
        return [(component, None) for component in tuple_parm]
    if not isinstance(value, (list, tuple)) or len(value) != len(tuple_parm):
        components = ", ".join(p.name() for p in tuple_parm)
        raise ValueError(
            f"{name!r} is a vector with {len(tuple_parm)} components ({components}). Pass value as a "
            f"list of length {len(tuple_parm)}, or key the components by name."
        )
    return list(zip(tuple_parm, value))


@tool()
@undoable("Set keyframes")
def set_keyframes(path: str, keys: list[dict[str, Any]]) -> dict[str, Any]:
    """Set many keyframes at once. Several parameters and frames form one undo step.

    A key is {parm, frame, value?, expression?, interpolation?, slope?}.

    - If parm is a vector name (t, r, s), value is [x, y, z] and keys are set per component.
    - If both value and expression are omitted, the parameter's current value at that frame is baked into the key.
    - interpolation: constant / linear / cubic / bezier / ease / easein / easeout / spline
      (set as an Hscript channel function). If expression is given, it becomes the key's expression as is.
    - slope sets the key's in and out slopes to the same value (meaningful for bezier and cubic).

    Moving one OBJ with 3 keys is a single call:
    keys=[{"parm": "t", "frame": 1, "value": [0, 0, 0]}, {"parm": "t", "frame": 24, "value": [0, 5, 0]}]

    Args:
        path: Node path.
        keys: List of keys. Max 500. Each item needs parm and frame.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    if not keys:
        raise ValueError('keys is empty. E.g. [{"parm": "ty", "frame": 1, "value": 0}]')
    if len(keys) > MAX_KEYS:
        raise ValueError(f"{len(keys)} keys given. At most {MAX_KEYS} are accepted per call. Split into several calls.")

    planned: list[tuple[hou.Parm, float, Any, str | None, str, float | None]] = []
    for index, key in enumerate(keys):
        if "parm" not in key or "frame" not in key:
            raise ValueError(f"keys[{index}] needs parm and frame: {key}")
        interpolation = str(key.get("interpolation", "cubic"))
        if interpolation not in INTERPOLATIONS:
            raise ValueError(
                f"keys[{index}]: unknown interpolation {interpolation!r}. "
                f"Allowed values: {', '.join(INTERPOLATIONS)}"
            )
        expression = key.get("expression")
        slope = key.get("slope")
        for parm, value in _targets(node, str(key["parm"]), key.get("value")):
            if expression is not None:
                codeguard.check_expression(f"keys[{index}] ({parm.path()})", str(expression), "hscript")
            planned.append((parm, float(key["frame"]), value, expression, interpolation, slope))

    written: dict[str, int] = {}
    for parm, frame, value, expression, interpolation, slope in planned:
        key = hou.Keyframe()
        key.setFrame(frame)
        if expression is not None:
            key.setExpression(str(expression), hou.exprLanguage.Hscript)
        else:
            key.setValue(parm.evalAtFrame(frame) if value is None else float(value))
            # Houdini expresses interpolation as an expression, like linear() / cubic() / constant().
            key.setExpression(f"{INTERP_EXPR[interpolation]}()", hou.exprLanguage.Hscript)
        if slope is not None:
            key.setSlope(float(slope))
            key.setInSlope(float(slope))
        try:
            parm.setKeyframe(key)
        except hou.OperationFailed as exc:
            raise ValueError(f"Could not set a key on {parm.path()} at frame {frame:g}: {exc}") from exc
        written[parm.name()] = written.get(parm.name(), 0) + 1

    return {
        "path": node.path(),
        "comment": node.comment(),
        "keys_written": len(planned),
        "parms": {
            name: {"keys_written": count, "keyframes": len(node.parm(name).keyframes())}
            for name, count in written.items()
        },
    }


@tool()
def get_keyframes(path: str, name: str) -> dict[str, Any]:
    """List a parameter's keyframes.

    Args:
        path: Node path.
        name: Parameter name.
    """
    parm = _require_parm(path, name)
    keys = []
    for key in parm.keyframes():
        entry: dict[str, Any] = {"frame": key.frame()}
        try:
            entry["value"] = key.value()
        except hou.OperationFailed:
            pass
        try:
            expression = key.expression()
            if expression:
                entry["expression"] = expression
        except hou.OperationFailed:
            pass
        keys.append(entry)
    return {"path": path, "name": name, "count": len(keys), "keyframes": keys}


@tool()
@undoable("Delete keyframes")
def delete_keyframes(
    path: str, name: str, start: float | None = None, end: float | None = None
) -> dict[str, Any]:
    """Delete keyframes. With a range, only that range.

    Args:
        path: Node path.
        name: Parameter name.
        start: First frame of the range to delete. Default: delete all.
        end: Last frame of the range to delete.
    """
    parm = _require_parm(path, name)
    before = len(parm.keyframes())
    if start is None and end is None:
        parm.deleteAllKeyframes()
    else:
        rng = hou.playbar.frameRange()
        parm.deleteKeyframesInRange(
            start if start is not None else rng[0],
            end if end is not None else rng[1],
        )
    return {
        "path": path,
        "name": name,
        "removed": before - len(parm.keyframes()),
        "remaining": len(parm.keyframes()),
    }


@tool()
def list_animated_parms(path: str) -> dict[str, Any]:
    """Find parameters on a node that have keyframes or expressions.

    Args:
        path: Node path.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")

    animated = []
    for parm in node.parms():
        keys = len(parm.keyframes())
        expression = None
        try:
            expression = parm.expression()
        except hou.OperationFailed:
            pass
        if keys or expression:
            entry: dict[str, Any] = {"name": parm.name(), "value": parm.eval()}
            if keys:
                entry["keyframes"] = keys
            if expression:
                entry["expression"] = expression
            animated.append(entry)

    return {"path": node.path(), "count": len(animated), "parms": animated}
