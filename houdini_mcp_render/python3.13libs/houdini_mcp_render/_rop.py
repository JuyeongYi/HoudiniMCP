"""Helpers that create render ROPs and run them in a background hython. No tools.

Took the needed parts from the rop module of houdini_mcp_base (`ensure_rop` / `set_range` / `launch`) and
adapted them for rendering (pack independence principle). A render going out to disk is made with a ROP -
with the ROP left in the scene a person can rerun the same render with one button.

Measured (Houdini 22.0.368, hython):

- `f1`/`f2` of `usdrender_rop` have `$FSTART`/`$FEND` expressions on them. Putting in a value without clearing
    the expression is ignored - `set_range` clears it.
- Pressing the `executebackground` button in hython launches husk and **renders on the spot**,
    returning after it finishes (a 64x48 frame takes 3.5 seconds, no separate hbatch process). The earlier document's
    "save the hip and launch hbatch" did not reproduce in hython, and base's
    "pressing it in the GUI does nothing" cannot be confirmed with hython. Either way
    it hands back no handle, so it is not used.
- So the background launches `$HFS/bin/hython` directly and calls `RopNode.render()`.
    With `alfprogress` on, husk prints `ALF_PROGRESS n%` to stdout, and if hython's
    stdout is redirected to a log file, that line stays in the log as is.
- If `soho_foreground` is off, the ROP launches husk and does not wait. Then
    hython finishes first and the job's pid goes out of step with the render lifetime. Turn it on only inside the background script
    (it is not left in the scene).
- **Do not overwrite the scene.** The background process reads the scene on disk, so the current state must be
    written to disk, but saving to the user's .hip would be a save the user did not want.
    `hou.hipFile.saveAsBackup()` writes only a copy and leaves the current session name and the "not saved" state as is
    (measured). Move the copy into the job directory, and after the background reads it,
    `hou.hipFile.setName(original path)` returns `$HIP`/`$HIPNAME` to the original scene
    (measured: `$HIP` in the output path resolves to the original directory).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import hou

from . import _paths as paths

PACK = "houdini_mcp_render"

FRAME_PARMS = ("f1", "f2", "f3")

JOBS_DIR = (
    Path(os.environ["HOUDINI_MCP_JOB_DIR"].strip())
    if os.environ.get("HOUDINI_MCP_JOB_DIR", "").strip()
    else Path(tempfile.gettempdir()) / "houdini_mcp_jobs"
)
"""Directory of the background job file convention. base's `job_status`/`cancel_job` read and write here.
If HOUDINI_MCP_JOB_DIR is set, that location (the same rule for all packs). Decided once at import time."""

PROGRESS_REGEX = r"ALF_PROGRESS (\d+)%"
"""Progress line husk prints via `alfprogress`. Goes from 0 to 100 again for every frame."""

OUTPUT_PARMS = (
    "outputimage",
    "picture",
    "vm_picture",
    "copoutput",
    "sopoutput",
    "dopoutput",
    "lopoutput",
    "vm_uvoutputpicture1",
    "filename",
    "file",
)
"""Names of the parameters in which a ROP holds its output path. There is no common convention in HOM, so they were
collected by measurement. Only the first one with a value is used - `lopoutput` of usdrender_rop is a temporary USD
handed to husk and not the result, so it is placed last even when `outputimage` is empty."""

MAX_LISTED_OUTPUTS = 20


# ---- creating the ROP and the range ----------------------------------------------------


def ensure_rop(parent: hou.Node, node_type: str, name: str, comment: str) -> hou.RopNode:
    """Reuse the ROP of the same name if it exists, otherwise create it.

    So that `usdrender_rop1`, `usdrender_rop2` do not pile up each time the same target
    is rendered. The comment is swapped for the newly received one.
    """
    existing = parent.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not a {node_type}, "
                f"so it cannot be reused. Pass a different rop_name."
            )
        rop = existing
    else:
        rop = parent.createNode(node_type, name)
        rop.moveToGoodPosition()
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    return rop


def set_range(rop: hou.RopNode, frame_range: list[float] | None) -> tuple[float, float, float]:
    """Set the frame range. If omitted, the current frame only. Returns (start, end, step).

    First clears the default expressions (`$FSTART`/`$FEND`) of `f1`/`f2`/`f3`. If not cleared, the expression wins even when a value is
    put in. When no range was given, do not render with the full range set on the ROP -
    that would launch a long sequence without anyone knowing.
    """
    trange = rop.parm("trange")
    if not frame_range:
        if trange is not None:
            trange.set(0)
        current = float(hou.frame())
        return current, current, 1.0
    if len(frame_range) > 3:
        raise ValueError(
            f"frame_range must be [start], [start, end] or [start, end, step]: {frame_range}"
        )
    start = float(frame_range[0])
    end = float(frame_range[1]) if len(frame_range) > 1 else start
    step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
    if end < start:
        raise ValueError(f"End frame ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # clear the default expression ($FSTART etc.).
        parm.set(value)
    return start, end, step


def frames_of(start: float, end: float, step: float, limit: int = MAX_LISTED_OUTPUTS) -> list[float]:
    frames: list[float] = []
    current = start
    while current <= end + 1e-6 and len(frames) < limit:
        frames.append(round(current, 4))
        current += step
    return frames


def rop_outputs(rop: hou.RopNode, frames: list[float]) -> list[str]:
    """Files the ROP will write per frame (expanded form). Looks only at the first output parameter with a value."""
    seen: list[str] = []
    for frame in frames:
        for name in OUTPUT_PARMS:
            parm = rop.parm(name)
            if parm is None:
                continue
            try:
                value = parm.evalAsStringAtFrame(frame).strip()
            except hou.OperationFailed:
                continue
            if not value:
                continue
            if name == "lopoutput" and rop.type().name() in ("usdrender_rop", "usdrender"):
                break  # temporary USD handed to husk. Not the result image.
            resolved = paths.to_path(value, frame).as_posix()
            if resolved not in seen:
                seen.append(resolved)
            break
    return seen


# ---- background execution ------------------------------------------------------


def require_saved_scene() -> str:
    """Block a scene that has never been saved. Saving a copy can pop up a dialog."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            "The scene has never been saved, so it cannot be rendered in the "
            "background. The background process reads the scene from disk, and $HIP "
            "is also defined by the scene path. Save it once with save_scene, then "
            "call again."
        )
    return path


def _snapshot_scene(work: Path) -> Path:
    """Write the current session out as a copy without touching the user's .hip.

    saveAsBackup writes to `$HIP/backup/<name>_bakN.hip`. So as not to clutter the user's folder,
    move it into the job directory, and delete the backup directory just created if it becomes empty.
    """
    backup_dir = Path(paths.expand("$HIP")) / "backup"
    existed = backup_dir.exists()
    written = Path(hou.hipFile.saveAsBackup())
    target = work / "scene.hip"
    shutil.move(str(written), str(target))
    if not existed and written.parent == backup_dir:
        try:
            written.parent.rmdir()
        except OSError:
            pass  # leave it if it is not empty.
    return target


SPAWN_SCRIPT = """import sys
import traceback

import hou

snapshot, original, rop_path = sys.argv[1], sys.argv[2], sys.argv[3]
start, end, step = (float(value) for value in sys.argv[4:7])
hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
# Having read the copy, return $HIP/$HIPNAME to the original scene.
hou.hipFile.setName(original)
node = hou.node(rop_path)
if node is None:
    raise SystemExit("no such ROP: " + rop_path)
# Turn it on only inside this process. Waits for husk (pid lifetime = render lifetime),
# and emits ALF_PROGRESS to the log.
for name in ("soho_foreground", "alfprogress"):
    parm = node.parm(name)
    if parm is not None:
        parm.set(1)
print("HMCP_RENDER", rop_path, start, end, step, flush=True)
try:
    node.render(frame_range=(start, end, step), verbose=True, output_progress=False)
except hou.OperationFailed:
    traceback.print_exc()
    sys.exit(1)
errors = [text for text in node.errors() if text.strip()]
if errors:
    print("HMCP_ROP_ERRORS", errors, flush=True)
    sys.exit(2)
print("HMCP_DONE", rop_path, flush=True)
"""
"""Script run by the background hython. Taking a file instead of `-c` is
free of quoting problems."""


def _write_job(path: Path, record: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def job_file(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def read_job(job_id: str) -> dict[str, Any]:
    path = job_file(job_id)
    if not path.is_file():
        known = sorted(
            p.stem for p in JOBS_DIR.glob(f"{PACK}-*.json")
        ) if JOBS_DIR.is_dir() else []
        raise ValueError(
            f"No such render job: {job_id}. Jobs of this pack: {', '.join(known[-10:]) or 'none'}. "
            f"Call job_status() without arguments to see them all."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _reap(job_id: str, process: subprocess.Popen) -> None:
    """Reap the finished process and record the exit code in the job file (daemon thread)."""
    code = process.wait()
    path = job_file(job_id)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    record["exit_code"] = code
    record["finished"] = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    try:
        _write_job(path, record)
    except OSError:
        pass


def launch(
    rop: hou.RopNode,
    start: float,
    end: float,
    step: float,
    expected_outputs: list[str],
) -> dict[str, Any]:
    """Write out a scene copy and launch a process that renders the ROP with hython. Does not wait.

    Writes the job file (the convention of `_common.md`) right after launching. Progress, log and output checks are done by base's
    `job_status` through that file.
    """
    scene = require_saved_scene()
    hython = paths.require_hfs_bin("hython")
    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = JOBS_DIR / job_id
    work.mkdir(parents=True, exist_ok=True)
    snapshot = _snapshot_scene(work)
    script = work / "render_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "render.log"
    command = [
        str(hython), str(script), snapshot.as_posix(), scene, rop.path(),
        f"{start:g}", f"{end:g}", f"{step:g}",
    ]
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        # Do not pop up a console window. A flag that does not exist on other platforms.
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        # A separate process group is needed so that base's cancel_job can kill hython and husk together.
        options["start_new_session"] = True
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command, stdout=handle, stderr=subprocess.STDOUT, cwd=str(work), **options
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"Could not launch {hython}: {exc}") from exc
    handle.close()  # the child inherited the handle. Close it on the parent side.

    record = {
        "job": job_id,
        "pack": PACK,
        "kind": "render",
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected_outputs,
        "frame_range": [start, end, step],
        "started": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "progress_regex": PROGRESS_REGEX,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
    }
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    _write_job(job_file(job_id), record)
    threading.Thread(target=_reap, args=(job_id, process), daemon=True).start()
    return record
