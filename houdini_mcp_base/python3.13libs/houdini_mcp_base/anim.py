"""파라미터에 식과 키프레임을 거는 툴들.

set_parms 는 값만 건다. 값 대신 식을 걸거나 시간에 따라 변하게 하려면 다른
경로가 필요하다. 컨텍스트를 가리지 않으므로 base 에 둔다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

LANGUAGES = {"hscript": hou.exprLanguage.Hscript, "python": hou.exprLanguage.Python}

# 보간 이름 -> Houdini 채널 식. 값 키에 이 식을 걸어 보간 방식을 정한다.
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
"""set_keyframes 한 번에 받을 키 수."""


def _require_parm(path: str, name: str) -> hou.Parm:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    parm = node.parm(name)
    if parm is not None:
        return parm
    tuple_parm = node.parmTuple(name)
    if tuple_parm is not None:
        components = ", ".join(p.name() for p in tuple_parm)
        raise ValueError(
            f"{name!r} 은 벡터 파라미터입니다. 성분 이름으로 거세요: {components}"
        )
    raise ValueError(f"{path} 에 그런 파라미터가 없습니다: {name}")


@tool()
def get_expression(path: str, name: str) -> dict[str, Any]:
    """파라미터에 걸린 식을 읽는다.

    값만 보면 그 값이 고정인지 계산된 것인지 알 수 없다.

    Args:
        path: 노드 경로.
        name: 파라미터 이름.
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
    """파라미터에 식을 건다.

    다른 노드 값을 참조하거나 프레임에 따라 변하게 할 때 쓴다.
    예: `ch("../box1/sizex")`, `$F * 0.1`

    Args:
        path: 노드 경로.
        name: 파라미터 이름.
        expression: 식 문자열.
        language: hscript 또는 python.
    """
    if language not in LANGUAGES:
        raise ValueError(f"language 는 {', '.join(LANGUAGES)} 중 하나여야 합니다: {language!r}")
    parm = _require_parm(path, name)
    try:
        parm.setExpression(expression, language=LANGUAGES[language])
    except hou.OperationFailed as exc:
        raise ValueError(f"식을 걸지 못했습니다: {expression!r} ({exc})") from exc
    return {"path": path, "name": name, "expression": expression, "value": parm.eval()}


@tool()
@undoable("Clear expression")
def clear_expression(path: str, name: str, keep_value: bool = True) -> dict[str, Any]:
    """파라미터의 식과 키프레임을 떼고 보통 값으로 되돌린다. **키 애니메이션도 함께 지워진다.**

    Houdini 에서 식은 키프레임에 붙어 저장되므로 식을 떼는 방법은 키를 전부 지우는
    것이다. 애니메이션을 남기고 싶으면 이 툴 대신 delete_keyframes 로 구간만 지운다.
    결과의 removed_keyframes 로 몇 개가 사라졌는지 알려 준다.

    Args:
        path: 노드 경로.
        name: 파라미터 이름.
        keep_value: 식이 지금 프레임에서 낸 값을 그대로 남긴다.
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
    """키를 찍을 (파라미터, 값) 목록. 벡터 이름(t)이면 성분으로 펼친다."""
    parm = node.parm(name)
    if parm is not None:
        if isinstance(value, (list, tuple)):
            raise ValueError(f"{parm.path()} 는 값 하나를 받습니다. 벡터면 튜플 이름(예: t)을 주세요.")
        return [(parm, value)]
    tuple_parm = node.parmTuple(name)
    if tuple_parm is None:
        raise ValueError(
            f"{node.path()} 에 그런 파라미터가 없습니다: {name}. list_parms(search=...) 로 이름을 찾으세요."
        )
    if value is None:
        return [(component, None) for component in tuple_parm]
    if not isinstance(value, (list, tuple)) or len(value) != len(tuple_parm):
        components = ", ".join(p.name() for p in tuple_parm)
        raise ValueError(
            f"{name!r} 은 성분 {len(tuple_parm)}개({components})짜리 벡터입니다. value 를 "
            f"길이 {len(tuple_parm)} 리스트로 주거나 성분 이름으로 키를 찍으세요."
        )
    return list(zip(tuple_parm, value))


@tool()
@undoable("Set keyframes")
def set_keyframes(path: str, keys: list[dict[str, Any]]) -> dict[str, Any]:
    """키프레임을 여러 개 한 번에 찍는다. 여러 파라미터·여러 프레임이 Undo 하나로 묶인다.

    키 하나는 {parm, frame, value?, expression?, interpolation?, slope?} 이다.

    - parm 에 벡터 이름(t, r, s)을 주면 value 를 [x, y, z] 로 받아 성분별로 찍는다.
    - value 와 expression 을 둘 다 생략하면 그 프레임의 현재 값을 키로 굳힌다.
    - interpolation: constant / linear / cubic / bezier / ease / easein / easeout / spline
      (Hscript 채널 함수로 건다). expression 을 주면 그 식이 그대로 키의 식이 된다.
    - slope 를 주면 키의 들어오고 나가는 기울기를 같은 값으로 건다(bezier·cubic 에서 의미).

    OBJ 하나를 3개 키로 움직이는 것이 호출 한 번이다:
    keys=[{"parm": "t", "frame": 1, "value": [0, 0, 0]}, {"parm": "t", "frame": 24, "value": [0, 5, 0]}]

    Args:
        path: 노드 경로.
        keys: 키 목록. 최대 500개. 각 항목의 parm 과 frame 은 필수.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    if not keys:
        raise ValueError('keys 가 비어 있습니다. 예: [{"parm": "ty", "frame": 1, "value": 0}]')
    if len(keys) > MAX_KEYS:
        raise ValueError(f"키가 {len(keys)}개입니다. 한 번에 {MAX_KEYS}개까지 받습니다. 나눠서 부르세요.")

    planned: list[tuple[hou.Parm, float, Any, str | None, str, float | None]] = []
    for index, key in enumerate(keys):
        if "parm" not in key or "frame" not in key:
            raise ValueError(f"keys[{index}] 에 parm 과 frame 이 있어야 합니다: {key}")
        interpolation = str(key.get("interpolation", "cubic"))
        if interpolation not in INTERPOLATIONS:
            raise ValueError(
                f"keys[{index}] 의 interpolation {interpolation!r} 는 모릅니다. "
                f"쓸 수 있는 값: {', '.join(INTERPOLATIONS)}"
            )
        expression = key.get("expression")
        slope = key.get("slope")
        for parm, value in _targets(node, str(key["parm"]), key.get("value")):
            planned.append((parm, float(key["frame"]), value, expression, interpolation, slope))

    written: dict[str, int] = {}
    for parm, frame, value, expression, interpolation, slope in planned:
        key = hou.Keyframe()
        key.setFrame(frame)
        if expression is not None:
            key.setExpression(str(expression), hou.exprLanguage.Hscript)
        else:
            key.setValue(parm.evalAtFrame(frame) if value is None else float(value))
            # Houdini 는 보간을 식으로 표현한다. linear() / cubic() / constant() 처럼.
            key.setExpression(f"{INTERP_EXPR[interpolation]}()", hou.exprLanguage.Hscript)
        if slope is not None:
            key.setSlope(float(slope))
            key.setInSlope(float(slope))
        try:
            parm.setKeyframe(key)
        except hou.OperationFailed as exc:
            raise ValueError(f"{parm.path()} 프레임 {frame:g} 에 키를 찍지 못했습니다: {exc}") from exc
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
    """파라미터의 키프레임 목록.

    Args:
        path: 노드 경로.
        name: 파라미터 이름.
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
    """키프레임을 지운다. 범위를 주면 그 구간만.

    Args:
        path: 노드 경로.
        name: 파라미터 이름.
        start: 지울 구간 시작 프레임. 생략하면 전부.
        end: 지울 구간 끝 프레임.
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
    """노드에서 키프레임이나 식이 걸린 파라미터를 찾는다.

    Args:
        path: 노드 경로.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")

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
