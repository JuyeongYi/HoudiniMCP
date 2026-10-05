"""Undo and redo scene changes, and switch the cook update mode.

툴 호출 하나는 Undo 하나로 묶여 있다(`@undoable`, 레이블 접두사 "MCP: "). 그 묶음을
모델이 직접 되돌릴 수 있게 한다. 잘못 만든 것을 delete_node 로 하나씩 치우는 것보다
정확하다 - 파라미터 변경·연결·플래그까지 호출 전 상태로 돌아간다.

Undo 히스토리는 사용자와 함께 쓴다. 맨 위 항목이 모델이 한 일이 아니면(접두사가 없으면)
사용자의 작업이므로, 명시적으로 허락받지 않으면 되돌리지 않는다.

여기 툴은 `@undoable` 로 감싸지 않는다. Undo 를 Undo 그룹 안에서 부를 수 없다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/undos.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

LABEL_PREFIX = "MCP: "
"""houdini_mcp.undo.LABEL_PREFIX 와 같은 값. 모델이 만든 Undo 항목의 표식이다."""

MAX_STEPS = 20
PREVIEW = 5


def _preview(labels: tuple[str, ...]) -> list[str]:
    return list(labels[:PREVIEW])


@tool(writes=True)
def undo(steps: int = 1, allow_user_changes: bool = False) -> dict[str, Any]:
    """Undo the most recent scene change(s), newest first. One tool call is one undo step.

    Use it to take back your own mistake exactly: the node, its parameters, wiring and flags
    return to the state before that call. Files already written to disk and scene saves are
    not undone.

    The undo history is shared with the user. A step that is not labelled "MCP: ..." is the
    user's own work; this stops there unless allow_user_changes is True. Call with steps=0
    to only look at the history.

    Args:
        steps: How many steps to undo. 0 = just list the history. Max 20.
        allow_user_changes: Also undo steps the user made by hand. Ask the user first.
    """
    if not 0 <= steps <= MAX_STEPS:
        raise ValueError(f"steps must be between 0 and {MAX_STEPS}: {steps}")
    undone: list[str] = []
    stopped = None
    for _ in range(steps):
        labels = hou.undos.undoLabels()
        if not labels:
            stopped = "Nothing left to undo."
            break
        if not labels[0].startswith(LABEL_PREFIX) and not allow_user_changes:
            stopped = (
                f"Stopped: the next step ({labels[0]!r}) was made by the user, not by a tool call. "
                f"Ask the user, then call again with allow_user_changes=True."
            )
            break
        if not hou.undos.performUndo():
            stopped = f"Houdini could not undo {labels[0]!r}."
            break
        undone.append(labels[0])
    result: dict[str, Any] = {
        "undone": undone,
        "next_undo": _preview(hou.undos.undoLabels()),
        "next_redo": _preview(hou.undos.redoLabels()),
    }
    if stopped:
        result["note"] = stopped
    return result


@tool(writes=True)
def redo(steps: int = 1) -> dict[str, Any]:
    """Redo change(s) that were just undone, in the order they were originally made.

    Redo is only possible until the next scene change; any new change clears the redo list.

    Args:
        steps: How many steps to redo. 0 = just list the history. Max 20.
    """
    if not 0 <= steps <= MAX_STEPS:
        raise ValueError(f"steps must be between 0 and {MAX_STEPS}: {steps}")
    redone: list[str] = []
    stopped = None
    for _ in range(steps):
        labels = hou.undos.redoLabels()
        if not labels:
            stopped = "Nothing left to redo."
            break
        if not hou.undos.performRedo():
            stopped = f"Houdini could not redo {labels[0]!r}."
            break
        redone.append(labels[0])
    result: dict[str, Any] = {
        "redone": redone,
        "next_undo": _preview(hou.undos.undoLabels()),
        "next_redo": _preview(hou.undos.redoLabels()),
    }
    if stopped:
        result["note"] = stopped
    return result


UpdateMode = Literal["auto", "on_mouse_up", "manual"]

_MODES = {
    "auto": hou.updateMode.AutoUpdate,
    "on_mouse_up": hou.updateMode.OnMouseUp,
    "manual": hou.updateMode.Manual,
}


def _mode_name(mode: Any) -> str:
    for name, value in _MODES.items():
        if value == mode:
            return name
    return str(mode)


@tool(writes=True)
def set_update_mode(mode: UpdateMode | None = None) -> dict[str, Any]:
    """Read or set Houdini's cook update mode (Auto Update / On Mouse Up / Manual).

    In a heavy scene every parameter change recooks the displayed network. Switch to
    "manual" before a batch of edits (many set_parms / create_node calls on an expensive
    network or a simulation), then back to "auto" so the viewport shows the result.

    In manual mode the viewport does not update, so viewport_snapshot shows stale geometry;
    tools that read geometry (geometry_stats, explain_node, report=True) still cook what
    they read. **Always restore "auto" when done** - the user sees a frozen viewport
    otherwise. This is a session setting, not part of the undo history.

    Args:
        mode: auto / on_mouse_up / manual. Omit to only read the current mode.
    """
    previous = _mode_name(hou.updateModeSetting())
    if mode is None:
        return {"mode": previous}
    if mode not in _MODES:
        raise ValueError(f"Unknown mode {mode!r}. Use one of: {', '.join(_MODES)}.")
    # setUpdateMode 는 접두사 없는 "Change Update Mode" Undo 항목을 남긴다(실측). 남으면
    # 그 뒤의 undo 툴이 사용자 작업으로 보고 멈추고, 되돌리면 뷰포트가 다시 얼어붙는다.
    with hou.undos.disabler():
        hou.setUpdateMode(_MODES[mode])
    result: dict[str, Any] = {"mode": _mode_name(hou.updateModeSetting()), "previous": previous}
    if mode == "manual":
        result["note"] = 'The viewport is frozen until you call set_update_mode("auto"). Restore it when the edits are done.'
    return result
