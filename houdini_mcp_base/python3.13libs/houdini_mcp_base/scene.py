"""Save, open and reset the scene file, and set the frame range.

Without this, what was built disappears the moment Houdini is closed. A castle was once built and then lost
because it could not be saved.

Overwriting a file or discarding unsaved changes cannot be undone, so every such
action must be requested explicitly (`overwrite`, `discard_changes`).

The current scene path, save state and license are provided by `scene_info` in the info module.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool

from . import paths
from .info import license_hint

_license_hint = license_hint


@tool(writes=True)
def save_scene(path: str | None = None, overwrite: bool = False) -> dict[str, Any]:
    """Save the scene.

    Without a path it overwrites the current scene file. If you pass a new path and that
    file already exists, overwrite must be True, so other work is never overwritten silently.

    Apprentice licenses can only save .hipnc, Indie only .hiplc.

    Args:
        path: Path to save to. Default: the current scene path.
        overwrite: True to overwrite an existing file.
    """
    license_name, required = _license_hint()

    if path:
        # hou.hipFile.save does not accept a raw `$HIP` (measured). Expand it before passing.
        paths.require_resolved(path)
        target = paths.to_path(path)
    else:
        target = Path(hou.hipFile.path())
    if required and target.suffix.lower() != required:
        raise ValueError(
            f"A {license_name} license can only save {required} files. "
            f"Given path: {target.name}"
        )

    if path and target.exists() and not overwrite:
        raise ValueError(
            f"File already exists: {target}. Pass overwrite=True to overwrite it."
        )

    paths.ensure_parent(target)
    try:
        hou.hipFile.save(str(target))
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not save: {target} ({exc})") from exc

    return {
        "path": hou.hipFile.path(),
        "bytes": target.stat().st_size if target.exists() else 0,
        "has_unsaved_changes": hou.hipFile.hasUnsavedChanges(),
    }


@tool(writes=True)
def load_scene(path: str, discard_changes: bool = False) -> dict[str, Any]:
    """Open a scene file.

    Refused by default if there are unsaved changes. To discard them and open anyway,
    set discard_changes: it cannot be undone, so it must be explicit.

    Args:
        path: .hip / .hipnc / .hiplc path to open.
        discard_changes: Discard unsaved changes and open.
    """
    # hou.hipFile.load does not accept a raw `$HIP` either (measured).
    target = paths.require_file(path)

    if hou.hipFile.hasUnsavedChanges() and not discard_changes:
        raise ValueError(
            f"There are unsaved changes ({hou.hipFile.basename()}). Save first "
            f"with save_scene, or pass discard_changes=True to discard them."
        )

    try:
        hou.hipFile.load(str(target), suppress_save_prompt=True)
    except hou.LoadWarning as warning:
        # Warnings are not fatal. Report what the problem was and continue.
        return {"path": hou.hipFile.path(), "warnings": str(warning)[:1000]}
    return {"path": hou.hipFile.path(), "name": hou.hipFile.basename()}


@tool(writes=True)
def new_scene(discard_changes: bool = False) -> dict[str, Any]:
    """Clear the scene and start a new one.

    Args:
        discard_changes: Discard unsaved changes. Otherwise unsaved changes make the call fail.
    """
    if hou.hipFile.hasUnsavedChanges() and not discard_changes:
        raise ValueError(
            f"There are unsaved changes ({hou.hipFile.basename()}). Save first "
            f"with save_scene, or pass discard_changes=True to discard them."
        )
    hou.hipFile.clear(suppress_save_prompt=True)
    return {"path": hou.hipFile.path(), "name": hou.hipFile.basename()}


@tool(writes=True)
def set_frame_range(start: float, end: float, current: float | None = None) -> dict[str, Any]:
    """Set the playbar frame range.

    Args:
        start: Start frame.
        end: End frame.
        current: Current frame. Default: leave unchanged.
    """
    if end < start:
        raise ValueError(f"end is smaller than start: {start} to {end}")
    hou.playbar.setFrameRange(start, end)
    hou.playbar.setPlaybackRange(start, end)
    if current is not None:
        hou.setFrame(current)
    rng = hou.playbar.frameRange()
    return {"start": rng[0], "end": rng[1], "current": hou.frame(), "fps": hou.fps()}
