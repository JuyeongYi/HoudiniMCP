"""Undo and redo scene changes, and switch the cook update mode.

Each tool call is bundled into one Undo (`@undoable`, label prefix "MCP: "). This lets
the model undo that bundle itself. It is more accurate than removing a wrongly built thing with delete_node
one by one - parameter changes, connections and flags all return to the state before the call.

The Undo history is shared with the user. If the top entry was not made by the model (no prefix),
it is the user's work, so do not undo it without explicit permission.

The tools here are not wrapped in `@undoable`. Undo cannot be called inside an Undo group.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/undos.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

LABEL_PREFIX = "MCP: "
"""Same value as houdini_mcp.undo.LABEL_PREFIX. It marks Undo entries made by the model."""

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
    # setUpdateMode leaves a "Change Update Mode" Undo entry without the prefix (measured). If it stays,
    # a later undo tool treats it as user work and stops, and undoing it freezes the viewport again.
    with hou.undos.disabler():
        hou.setUpdateMode(_MODES[mode])
    result: dict[str, Any] = {"mode": _mode_name(hou.updateModeSetting()), "previous": previous}
    if mode == "manual":
        result["note"] = 'The viewport is frozen until you call set_update_mode("auto"). Restore it when the edits are done.'
    return result
