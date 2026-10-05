"""Save, open and reset the scene file, and set the frame range.

이게 없으면 만든 것이 Houdini 를 닫는 순간 사라진다. 실제로 성을 만들어 놓고
저장하지 못해 날아간 적이 있다.

파일을 덮어쓰거나 저장하지 않은 변경을 버리는 일은 되돌릴 수 없으므로, 그런
동작은 전부 명시적으로 요구한다(`overwrite`, `discard_changes`).

현재 씬 경로·저장 상태·라이선스는 info 모듈의 `scene_info` 가 준다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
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
        # hou.hipFile.save 는 `$HIP` 원문을 받지 않는다(실측). 전개해서 넘긴다.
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
    # hou.hipFile.load 도 `$HIP` 원문을 받지 않는다(실측).
    target = paths.require_file(path)

    if hou.hipFile.hasUnsavedChanges() and not discard_changes:
        raise ValueError(
            f"There are unsaved changes ({hou.hipFile.basename()}). Save first "
            f"with save_scene, or pass discard_changes=True to discard them."
        )

    try:
        hou.hipFile.load(str(target), suppress_save_prompt=True)
    except hou.LoadWarning as warning:
        # 경고는 치명적이지 않다. 무엇이 문제였는지 알려 주고 계속한다.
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
