"""ROP helpers: creation, frame range, execution, background jobs (no tools).

Outputs that go to disk are made with a ROP (CLAUDE.md). All of this pack's export tools
go through here: `ensure_rop` creates or reuses a ROP with a name and comment,
`set_range` sets the range, and `press` renders in the foreground or launches hython.

The needed parts were copied from `houdini_mcp_base.rop`. Packs do not import each other.
Two things were added here:

- `ensure_rop` takes an input connection for ROPs inside a SOP (`rop_fbx` etc.).
- Background jobs follow the common job-file convention:
  `tempfile.gettempdir()/houdini_mcp_jobs/<job_id>.json`. The base `job_status` reads
  this directory. When the launched process ends, it writes `finished` and
  `returncode` into the same file.

Measured (Houdini 22.0.368):

- `f1`/`f2` have `$FSTART`/`$FEND` expressions by default. If you `parmTuple("f").set(...)` without clearing the expressions,
  **the value is ignored and the expression wins** - this was the cause of io's
  export_alembic/export_fbx silently ignoring frame_range
  (reproduced with the Geometry ROP: put in (3,5,1) but it wrote all of 1~240).
- The ROP's `Render in Background` button does nothing. Background launches
  `$HFS/bin/hython` directly. The background process reads the scene on disk but
  does not overwrite the user's .hip - a copy is taken with `hou.hipFile.saveAsBackup()`
  and moved to the job directory, and on the background side `hou.hipFile.setName(original path)` restores
  `$HIP`/`$HIPNAME` (saveAsBackup does not touch the session name or the "unsaved" state).
- A ROP inside a SOP (`rop_fbx`, `rop_geometry`) is also a `hou.RopNode`, so `render()` works.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import hou

from . import _paths as paths

PACK = "houdini_mcp_io"

FRAME_PARMS = ("f1", "f2", "f3")
"""The ROP's frame range parameters. The default is an expression, so it must be cleared before writing."""

MAX_FOREGROUND_FRAMES = 500
"""Upper limit of frames to run in the foreground. Blocks it before it hits the main thread's 120-second limit.

The cost per frame differs per scene, so this is a rough boundary. Beyond it, the caller is told to go with
background=True.
"""

JOB_DIR_NAME = "houdini_mcp_jobs"
PROGRESS_REGEX = r"ALF_PROGRESS (\d+)%"


def job_dir() -> Path:
    """The common job-file directory. Every pack uses the same place (HOUDINI_MCP_JOB_DIR, otherwise the temp folder)."""
    raw = os.environ.get("HOUDINI_MCP_JOB_DIR", "").strip()
    return Path(raw) if raw else Path(tempfile.gettempdir()) / JOB_DIR_NAME


# --------------------------------------------------------------------------
# Range
# --------------------------------------------------------------------------


def parse_range(frame_range: Sequence[float] | None) -> tuple[float, float, float] | None:
    """[start, end] or [start, end, step] to (start, end, step). With None, the current frame."""
    if frame_range is None:
        return None
    values = [float(v) for v in frame_range]
    if len(values) == 2:
        values.append(1.0)
    if len(values) != 3:
        raise ValueError(
            f"frame_range must be [start, end] or [start, end, step]: "
            f"{list(frame_range)}. E.g. [1, 24] or [1, 24, 2]"
        )
    start, end, step = values
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}). Swap them.")
    return start, end, step


def frame_count(window: tuple[float, float, float] | None) -> int:
    if window is None:
        return 1
    start, end, step = window
    return int((end - start) / step + 1e-6) + 1


def guard_foreground(window: tuple[float, float, float] | None, background: bool, tool: str) -> None:
    """Do not run a long range in the foreground. It hits the 120-second limit and is cut off midway."""
    count = frame_count(window)
    if not background and count > MAX_FOREGROUND_FRAMES:
        raise ValueError(
            f"Running {count} frames in the foreground may hit the main-thread time limit (120 s by default) "
            f"(limit {MAX_FOREGROUND_FRAMES}). Call {tool}(..., background=True) instead, or "
            f"test 1-2 frames first and split the range."
        )


def set_range(rop: hou.RopNode, window: tuple[float, float, float] | None) -> dict[str, Any]:
    """Set the frame range. With None, only the current frame.

    First clears the default expressions (`$FSTART`/`$FEND`) of `f1`/`f2`/`f3`. If not cleared,
    the expression wins even when a value is put in (measured).
    """
    trange = rop.parm("trange")
    if window is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    start, end, step = window
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


# --------------------------------------------------------------------------
# Creating
# --------------------------------------------------------------------------


def require_comment(comment: str) -> str:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. The ROP stays in the scene, so say in English what it exports, "
            "e.g. \"Export wall body for Unreal, frames 1-24\""
        )
    return comment.strip()


def ensure_rop(
    network: hou.Node,
    node_type: str,
    name: str,
    comment: str,
    input_node: hou.Node | None = None,
) -> hou.RopNode:
    """Reuse a ROP of the same name if there is one, otherwise create it.

    So that `geometry1`, `geometry2` do not pile up when the same target is exported twice.
    If input_node is given, it is connected to the first input (`rop_fbx` in a SOP, `usd_rop` in a LOP).
    """
    existing = network.node(name)
    if existing is not None:
        if existing.type().name().split("::")[0] != node_type.split("::")[0]:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not {node_type}, so it "
                f"cannot be reused. Rename or delete that node, then call again."
            )
        rop = existing
    else:
        try:
            rop = network.createNode(node_type, name)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not create a {node_type!r} node in {network.path()}: {exc} "
                f"Check that this Houdini installation has that ROP type."
            ) from exc
        if input_node is None:
            rop.moveToGoodPosition()
    if input_node is not None:
        rop.setInput(0, input_node)
        if existing is None:
            rop.setPosition(input_node.position() + hou.Vector2(0, -1.2))
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    return rop


ROP_NETWORK = "/out"
"""The network to make export ROPs in. They stay in the scene so the user can run the same job again."""


def rop_name(node: hou.Node, suffix: str) -> str:
    """Make the ROP name from the target node. Attach the parent name so it does not collide with a
    SOP of the same name in another object. Example: /obj/castle/wall_body -> castle_wall_body_geo"""
    parent = node.parent()
    stem = node.name() if parent is None or parent.path() in ("/", "/obj", "/stage") else (
        f"{parent.name()}_{node.name()}"
    )
    return f"{stem}_{suffix}"


def out_network() -> hou.Node:
    network = hou.node(ROP_NETWORK)
    if network is None:
        raise ValueError(f"No {ROP_NETWORK} network: this scene has nowhere to create the ROP.")
    return network


def set_output(rop: hou.RopNode, parm_name: str, file_path: str) -> str:
    """Set the output path as the original text. The directory is made by the ROP's mkpath."""
    parm = rop.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} has no {parm_name} parameter. Check the ROP type."
        )
    paths.require_resolved(file_path)
    raw = paths.to_parm(file_path)
    parm.set(raw)
    for flag in ("mkpath", "makepath"):
        mkpath = rop.parm(flag)
        if mkpath is not None:
            mkpath.set(1)
    return raw


def set_parm_checked(rop: hou.RopNode, name: str, value: Any) -> None:
    """Set a ROP parameter. If absent, turn it into an error that reports a version difference."""
    parm = rop.parm(name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} ({rop.type().name()}) has no {name} parameter. "
            f"The parameter may have been renamed in another Houdini version. "
            f"Check the real name with node_type_info."
        )
    parm.set(value)


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------


def require_saved_scene(action: str) -> str:
    """Check the scene state before a background run. Block it if the scene has never been saved."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"Cannot run in the background ({action}): the scene has never been saved. "
            f"The background process reads the scene from disk. Save it once with "
            f"save_scene or call with background=False."
        )
    return path


def render_foreground(rop: hou.RopNode, action: str) -> None:
    """Run a ROP in the foreground. On failure, pass on the ROP error as is."""
    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        errors = " ".join(rop.errors()) or str(exc).strip()
        raise ValueError(
            f"Running {rop.path()} failed ({action}): {errors[:400]} "
            f"Check the output path, license and input nodes."
        ) from exc


SPAWN_SCRIPT = """import json
import sys
from datetime import datetime

import hou

snapshot, original, rop_path, job_file = sys.argv[1:5]
frames = [float(value) for value in sys.argv[5:]]
code = 0
error = None
try:
    hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
    # The copy was read, so restore $HIP/$HIPNAME relative to the original scene.
    hou.hipFile.setName(original)
    node = hou.node(rop_path)
    if node is None:
        raise RuntimeError("no such ROP: " + rop_path)
    if frames:
        node.render(frame_range=(frames[0], frames[1], frames[2]), verbose=True)
    else:
        node.render(verbose=True)
    print("done", rop_path)
except Exception as exc:
    code = 1
    error = str(exc)[:2000]
    print("failed", rop_path, error)
try:
    with open(job_file, encoding="utf-8") as handle:
        job = json.load(handle)
    job["finished"] = datetime.now().astimezone().isoformat(timespec="seconds")
    job["returncode"] = code
    if error:
        job["error"] = error
    with open(job_file, "w", encoding="utf-8") as handle:
        json.dump(job, handle, indent=1)
except Exception:
    pass
sys.exit(code)
"""
"""The script the background process runs. hython is freer of quoting problems
when given a file instead of `-c`. When finished, it writes finished/returncode into the job file."""


def _snapshot_scene(work: Path) -> Path:
    """Drop the current session as a copy without touching the user's .hip.

    `hou.hipFile.saveAsBackup()` leaves the current session name and the "unsaved" state as they are and
    writes only a copy to `$HIP/backup/<name>_bakN.hip` (measured, same method as the render/base packs).
    So as not to clutter the user's folder, it is moved to the job directory, and the backup
    directory just made is deleted if it becomes empty.
    """
    backup_dir = Path(paths.expand("$HIP")) / "backup"
    existed = backup_dir.exists()
    written = Path(hou.hipFile.saveAsBackup())
    target = work / f"scene{written.suffix or '.hip'}"
    shutil.move(str(written), str(target))
    if not existed and written.parent == backup_dir:
        try:
            written.parent.rmdir()
        except OSError:
            pass  # Leave it if it is not empty.
    return target


def launch(
    rop: hou.RopNode,
    action: str,
    window: tuple[float, float, float] | None,
    expected_outputs: list[str],
) -> dict[str, Any]:
    """Take a copy of the current scene and launch a process that bakes the ROP with hython. Does not wait.

    Does not overwrite the user's .hip.

    Right after launching, writes the job file (`houdini_mcp_jobs/<job_id>.json`).
    """
    scene = require_saved_scene(action)
    hython = paths.require_hfs_bin("hython")
    alf = rop.parm("alfprogress")
    if alf is not None:
        alf.set(1)  # ALF_PROGRESS must be printed in the log for progress to be readable.

    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_io_rop_"))
    # The background process reads the scene on disk. So the ROP just made is not left out,
    # take a copy of the current session into the job directory (the user's .hip is not saved).
    snapshot = _snapshot_scene(work)
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "rop.log"
    jobs = job_dir()
    jobs.mkdir(parents=True, exist_ok=True)
    job_file = jobs / f"{job_id}.json"

    command = [str(hython), str(script), snapshot.as_posix(), scene, rop.path(), str(job_file)]
    if window is not None:
        command += [f"{value:g}" for value in window]
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(work),
            # Keeps a console window from popping up on Windows. A flag that does not exist on other platforms.
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"Could not start {hython}: {exc}") from exc

    job = {
        "job": job_id,
        "pack": PACK,
        "kind": "rop",
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected_outputs,
        "frame_range": list(window) if window is not None else [hou.frame(), hou.frame(), 1.0],
        "started": datetime.now().astimezone().isoformat(timespec="seconds"),
        "progress_regex": PROGRESS_REGEX,
    }
    job_file.write_text(json.dumps(job, indent=1), encoding="utf-8")
    return {
        "started": True,
        "background": True,
        "job": job_id,
        "job_file": job_file.as_posix(),
        "pid": process.pid,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
        "log": log.as_posix(),
        "note": (
            "Cooking in a separate hython process. This call neither waits for completion nor "
            "verifies the result. Follow progress with job_status(job) and check the result "
            "afterwards with probe_file. The process reads a copy of the current scene made in "
            "the job directory; the user's .hip was not saved."
        ),
    }


def expected_outputs(rop: hou.RopNode, parm_name: str, window: tuple[float, float, float] | None, limit: int = 20) -> list[str]:
    """Resolve the output path for each frame. If the paths are the same, put it in only once."""
    parm = rop.parm(parm_name)
    if parm is None:
        return []
    if window is None:
        return [parm.eval()]
    start, end, step = window
    seen: list[str] = []
    frame = start
    while frame <= end + 1e-6 and len(seen) < limit:
        value = parm.evalAtFrame(frame)
        if value not in seen:
            seen.append(value)
        frame += step
    return seen
