"""ROP helpers. There are no tools here - do not put it in TOOL_MODULES.

Copies ensure_rop / set_output / set_range / press / launch from `houdini_mcp_base.rop`
(pack independence rule). Background runs follow the repository-wide **job file convention** -
right after launching, write `<tempdir>/houdini_mcp_jobs/<job_id>.json`, and base's
`job_status` reads it. This is how state is shared without packs importing each other.

Measured (Houdini 22.0.368):

- `f1`/`f2`/`f3` have `$FSTART`/`$FEND` expressions by default. Setting a value without
  clearing the expression is ignored.
- The ROP's `executebackground` button does nothing. So for background runs we launch
  `$HFS/bin/hython` directly. That process reads the **scene on disk** but does not
  overwrite the user's .hip - a copy is made with `hou.hipFile.saveAsBackup()` and moved
  to the job directory, and the background side restores `$HIP`/`$HIPNAME` with
  `hou.hipFile.setName(original path)` (saveAsBackup leaves the session name and the
  "unsaved" state alone). A scene that has never been saved has no `$HIP` set and a dialog
  may pop up, so it is refused.
- Unlike the Output DOP, the Dynamics ROP (`dop`) respects its own f1/f2. Even with 2 substeps it
  writes **one file per frame** (3-7 -> 5 files). However, `$SF` is the sim frame, so
  the numbers go 5, 7, 9...
- During a foreground `render()`, `addRenderEventCallback`'s PreFrame/PostFrame are
  called per frame, and at that point the dopnet is cooked up to that frame. The per-frame
  report is collected with this (the scene's postframe parameter is not touched).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import hou

from . import _paths

PACK = "houdini_mcp_dop"
FRAME_PARMS = ("f1", "f2", "f3")
PROGRESS_REGEX = r"ALF_PROGRESS (\d+)%"
"""Progress printed to the log when the ROP's alfprogress is on. Also written into the job file."""


def jobs_dir() -> Path:
    """Job file directory. A repository-wide convention - if the path changes, job_status cannot read it."""
    # If HOUDINI_MCP_JOB_DIR is set, use it (same rule in every pack - see base rop.job_dir).
    raw = os.environ.get("HOUDINI_MCP_JOB_DIR", "").strip()
    return Path(raw) if raw else Path(tempfile.gettempdir()) / "houdini_mcp_jobs"


def require_saved_scene(action: str) -> str:
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"The scene has never been saved, so it cannot run in the background ({action}). "
            f"A save-location dialog would block Houdini. Save once with save_scene "
            f"and call again, or bake a short range with background=False."
        )
    return path


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> tuple[hou.RopNode, bool]:
    """Reuse the ROP with the same name if there is one, otherwise create it. (node, whether newly created)."""
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No such network: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not a {node_type}, "
                f"so it cannot be reused. Rename or delete that node, then call again."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing, False
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    rop.moveToGoodPosition()
    return rop, True


def set_output(rop: hou.RopNode, parm_name: str, file_path: str) -> str:
    """Set the output path as the raw text. The ROP's mkpath creates the directory."""
    parm = rop.parm(parm_name)
    if parm is None:
        raise ValueError(f"{rop.path()} has no parameter {parm_name}. Check the ROP type.")
    _paths.require_resolved(file_path)
    raw = _paths.to_parm(file_path)
    parm.set(raw)
    mkpath = rop.parm("mkpath")
    if mkpath is not None:
        mkpath.set(1)
    return raw


def set_range(rop: hou.RopNode, start: float, end: float, step: float = 1.0) -> dict[str, Any]:
    """Set the frame range. Clears the default expressions ($FSTART/$FEND) first."""
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    trange = rop.parm("trange")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # clear the default expression. If not cleared, the value is ignored.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


def render_foreground(rop: hou.RopNode) -> None:
    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Running {rop.path()} failed: {exc}. Check the setup with validate_simulation, "
            f"and try a short range first with test_simulation."
        ) from exc


SPAWN_SCRIPT = """import sys

import hou

snapshot, original, rop_path = sys.argv[1], sys.argv[2], sys.argv[3]
frames = [float(value) for value in sys.argv[4:]]
hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
# We read a copy, so restore $HIP/$HIPNAME relative to the original scene.
hou.hipFile.setName(original)
node = hou.node(rop_path)
if node is None:
    raise SystemExit("no such ROP: " + rop_path)
if frames:
    node.render(frame_range=(frames[0], frames[1], frames[2]), verbose=True)
else:
    node.render(verbose=True)
print("done", rop_path)
"""
"""The script the background hython runs. Passed as a file instead of `-c` to avoid quoting problems."""


def _snapshot_scene(work: Path) -> Path:
    """Write out the current session as a copy without touching the user's .hip.

    `hou.hipFile.saveAsBackup()` leaves the current session name and the "unsaved" state as they are and
    writes only a copy to `$HIP/backup/<name>_bakN.hip` (measured, same method as the render/base packs).
    To avoid cluttering the user's folder, it is moved to the job directory, and the backup
    directory just created is deleted if it ends up empty.
    """
    backup_dir = Path(hou.text.expandString("$HIP")) / "backup"
    existed = backup_dir.exists()
    written = Path(hou.hipFile.saveAsBackup())
    target = work / f"scene{written.suffix or '.hip'}"
    shutil.move(str(written), str(target))
    if not existed and written.parent == backup_dir:
        try:
            written.parent.rmdir()
        except OSError:
            pass  # If it is not empty, leave it.
    return target


def launch(
    rop: hou.RopNode,
    action: str,
    kind: str,
    frames: tuple[float, float, float],
    expected_outputs: list[str],
) -> dict[str, Any]:
    """Take a copy of the current scene, launch a process that bakes the ROP with hython, then write the job file.

    The user's .hip is not overwritten.

    It does not wait for completion. The state is read from the job file by base's `job_status(job)`.
    """
    scene = require_saved_scene(action)
    hython = _paths.require_hfs_bin("hython")
    work = Path(tempfile.mkdtemp(prefix="hmcp_dop_rop_"))
    snapshot = _snapshot_scene(work)
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "rop.log"
    command = [
        str(hython), str(script), snapshot.as_posix(), scene, rop.path(),
        *(f"{value:g}" for value in frames),
    ]
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(work),
            # Keep a console window from popping up on Windows. The flag does not exist on other platforms.
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"Could not launch {hython}: {exc}") from exc

    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    record = {
        "job": job_id,
        "pack": PACK,
        "kind": kind,
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected_outputs,
        "frame_range": list(frames),
        "started": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "progress_regex": PROGRESS_REGEX,
    }
    job_file = jobs_dir() / f"{job_id}.json"
    try:
        job_file.parent.mkdir(parents=True, exist_ok=True)
        job_file.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        record["job_file_error"] = str(exc)
    return {
        "started": True,
        "background": True,
        **record,
        "job_file": job_file.as_posix(),
        "scene": scene,
        "snapshot": snapshot.as_posix(),
        "note": (
            "Baking in a separate hython process; this call does not wait for completion. "
            "It reads a copy of the current scene saved to the job directory - the user's .hip is not saved. "
            f"Follow progress with job_status('{job_id}')."
        ),
    }
