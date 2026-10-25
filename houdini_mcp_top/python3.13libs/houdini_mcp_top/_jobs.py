"""Background TOP cook helpers: spawn a hython process and record its state in the shared job-file format (no tools).

Job file convention (shared by all packs, the format read by base's `jobs` module): right
after launch, write job/pack/kind/node/pid/log/expected_outputs/frame_range/started/
progress_regex to `<tempdir>/houdini_mcp_jobs/<job_id>.json`. Base's `job_status` reads this
directory and shows the jobs of all packs in one place. It is a way to share state without
packs importing each other.

TOP jobs add `summary` (a JSON file path) to the convention. When the background process
finishes, it writes the results of `_pdg.status` / `_pdg.failures` to that file. The cook
happens in another process, so this session's PDG graph has no results. Base's `job_status`
reads the record's `summary` path and attaches it as is, and this pack's
failed_work_items(job=...) trims the `failures` inside it with limit / tail_lines.
Cancellation is done by base's `cancel_job`, which ends the pid tree and writes `cancelled`
in the record - this pack has no cancel code.

Measured (Houdini 22.0.368, hython)
- `cookWorkItems(block=True)` does not release the GIL. Progress could not be printed from
  another Python thread. So the background script starts with `block=False` and counts the
  pdg work item states in the main loop to print progress lines (confirmed that in-process
  items also cook to the end this way).
- The background reads the scene on disk but does not overwrite the user's .hip. Take a copy
  with `hou.hipFile.saveAsBackup()`, move it to the job directory, and on the background side
  restore `$HIP`/`$HIPNAME` with `hou.hipFile.setName(original path)` (saveAsBackup does not
  touch the session name or the "unsaved" state - same method as the base/render packs).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import hou

PACK = "houdini_mcp_top"
JOB_DIR = (
    Path(os.environ["HOUDINI_MCP_JOB_DIR"].strip())
    if os.environ.get("HOUDINI_MCP_JOB_DIR", "").strip()
    else Path(tempfile.gettempdir()) / "houdini_mcp_jobs"
)
"""Job file directory. If HOUDINI_MCP_JOB_DIR is set, there (all packs follow the same rule)."""
PROGRESS_REGEX = r"TOP_PROGRESS (\d+(?:\.\d+)?)%"
LIBDIR = Path(__file__).resolve().parents[1]
"""This pack's python3.13libs. Put on sys.path so the background process can import `_pdg`."""

SPAWN_SCRIPT = r'''import json
import sys
import time
import traceback

snapshot, original, node_path, mode, summary_path, libdir = sys.argv[1:7]
sys.path.insert(0, libdir)


def write(payload):
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)


try:
    # The import is also kept inside the try. Even if it breaks here, the error must remain
    # in the summary so polling can end.
    import hou

    from houdini_mcp_top import _pdg

    hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
    # The copy was read, so restore $HIP/$HIPNAME relative to the original scene.
    hou.hipFile.setName(original)
    node = hou.node(node_path)
    if node is None:
        raise SystemExit("no such TOP node: " + node_path)
    started = time.time()
    if mode == "generate":
        node.cookWorkItems(block=True, generate_only=True)
    else:
        # block=True holds the GIL so progress cannot be printed. Start it asynchronously and count here.
        node.cookWorkItems(block=False)
        context = node.getPDGGraphContext()
        last = None
        idle = 0
        while True:
            time.sleep(1.0)
            snap = _pdg.status(node)
            if snap["progress"] is not None and snap["progress"] != last:
                last = snap["progress"]
                print("TOP_PROGRESS %.1f%% (%d items, %d failed)" % (last, snap["total"], snap["failed"]), flush=True)
            if context is None or not context.cooking:
                idle += 1
                if idle >= 2:
                    break
            else:
                idle = 0
    snap = _pdg.status(node)
    print("TOP_PROGRESS %.1f%%" % (snap["progress"] or 100.0), flush=True)
    write({
        "finished": True,
        "mode": mode,
        "seconds": round(time.time() - started, 2),
        "status": snap,
        "failures": _pdg.failures(node, limit=20),
    })
    print("done", node_path, flush=True)
except BaseException as exc:
    traceback.print_exc()
    write({"finished": True, "error": "%s: %s" % (type(exc).__name__, exc)})
    raise
'''
"""Script the background hython runs. Passed as a file instead of `-c` to avoid quoting problems."""


def hython() -> Path:
    """`$HFS/bin/hython`. The extension is found by shutil.which via PATHEXT."""
    hfs = hou.text.expandString("$HFS")
    found = shutil.which("hython", path=str(Path(hfs) / "bin")) if hfs else None
    if not found:
        raise RuntimeError(
            f"hython was not found in $HFS/bin ({hfs or '$HFS is unset'}). "
            f"Check the Houdini installation, or cook in this session with background=False."
        )
    return Path(found)


def require_saved_scene() -> str:
    """Block a scene that was never saved. $HIP is not set and saving a copy may open a dialog."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            "The scene was never saved, so it cannot be cooked in the background "
            "(a save-location dialog would freeze Houdini). Save it once with save_scene, then call again."
        )
    return path


def _snapshot_scene(work: Path) -> Path:
    """Write the current session out as a copy without touching the user's .hip.

    `hou.hipFile.saveAsBackup()` leaves the current session name and the "unsaved" state as
    they are and writes only a copy to `$HIP/backup/<name>_bakN.hip` (measured, same method as
    the render/base packs). To avoid cluttering the user's folder, move it to the job
    directory, and delete the backup directory just created if it becomes empty.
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
            pass  # Leave it if it is not empty.
    return target


def launch(node: hou.TopNode, mode: str) -> dict[str, Any]:
    """Take a copy of the current scene, launch the cook in hython and write the job file. Does not wait for completion.

    Does not overwrite the user's .hip.
    """
    scene = require_saved_scene()
    exe = hython()
    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_top_"))
    # Take a copy of the current session so that nodes just created are not missing from the background.
    snapshot = _snapshot_scene(work)
    script = work / "cook_top.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "cook.log"
    summary = work / "summary.json"
    command = [
        str(exe), str(script), snapshot.as_posix(), scene, node.path(), mode, str(summary), str(LIBDIR),
    ]
    handle = log.open("w", encoding="utf-8")
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        # Suppress the console window, and let a cancel end the children too with taskkill /T.
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        # Launch in a new session so that on cancel the whole process group (including work item children) ends.
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(
            command, stdout=handle, stderr=subprocess.STDOUT, cwd=str(work), **kwargs
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"Could not launch {exe}: {exc}") from exc
    handle.close()
    record = {
        "job": job_id,
        "pack": PACK,
        "kind": "top",
        "node": node.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": [summary.as_posix()],
        "frame_range": None,
        "started": datetime.now(timezone.utc).isoformat(),
        "progress_regex": PROGRESS_REGEX,
        "mode": mode,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
        "summary": summary.as_posix(),
    }
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    (JOB_DIR / f"{job_id}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record


def read_job(job_id: str) -> dict[str, Any]:
    path = JOB_DIR / f"{job_id}.json"
    if not path.is_file():
        known = sorted(entry.stem for entry in JOB_DIR.glob(f"{PACK}-*.json")) if JOB_DIR.is_dir() else []
        raise ValueError(
            f"No such TOP job: {job_id}. Pass the job returned by cook_top(background=True). "
            f"Known TOP jobs: {known[-10:] or 'none'}"
        )
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("pack") != PACK:
        raise ValueError(f"{job_id} is a job of {record.get('pack')}. Inspect it with job_status.")
    return record


PID_REUSE_SLACK = 5.0
"""A process that appeared this many seconds (or more) after the job was launched is someone
else who got the same pid again."""


def _started_epoch(record: dict[str, Any]) -> float | None:
    try:
        return datetime.fromisoformat(record["started"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _win_process_alive(pid: int, started: float | None) -> bool:
    """OpenProcess + GetExitCodeProcess. If the creation time is later than the job, treat it as pid reuse."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    process_query_limited_information = 0x1000
    still_active = 259
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        # On access denied (5) the process exists but is someone else's. One we launched can be opened.
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != still_active:
            return False
        if started is None:
            return True
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return True
        # FILETIME is in 100ns units since 1601-01-01.
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        created_epoch = ticks / 1e7 - 11644473600.0
        return created_epoch <= started + PID_REUSE_SLACK
    finally:
        kernel32.CloseHandle(handle)


def process_alive(record: dict[str, Any]) -> bool:
    """Is the job's hython still alive. False if the pid was reused by another process."""
    pid = int(record["pid"])
    if sys.platform == "win32":
        # Windows has no os.kill(pid, 0) (0 is interpreted as CTRL_C_EVENT).
        return _win_process_alive(pid, _started_epoch(record))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # It exists but is someone else's process - the hython we launched is the same user, so this does not happen.
        return False
    # If the launched process remains as a zombie, kill(0) succeeds. If this session is the parent, reap it.
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return True
    return done == 0


def _read_summary(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def job_state(record: dict[str, Any], tail_lines: int = 15) -> dict[str, Any]:
    """If there is a summary, it finished. If there is none and the process is dead too, it ended
    in error. Otherwise it is running."""
    summary_path = Path(record["summary"])
    log_path = Path(record["log"])
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    found = re.findall(record.get("progress_regex") or PROGRESS_REGEX, log)
    state: dict[str, Any] = {
        "job": record["job"],
        "node": record["node"],
        "pid": record["pid"],
        "mode": record.get("mode"),
        "started": record.get("started"),
        "cancelled": record.get("cancelled", False),
        "log": record["log"],
        "progress": float(found[-1]) if found else None,
        "log_tail": "\n".join([line for line in log.splitlines() if line.strip()][-tail_lines:]),
    }
    summary = _read_summary(summary_path)
    if summary is None and not state["cancelled"] and not process_alive(record):
        # It may have just finished after writing the summary, so read once more.
        summary = _read_summary(summary_path)
        if summary is None:
            state["error"] = (
                "process exited without summary - hython ended without writing a summary "
                "(no license, crash, forced kill, ...). Read log_tail, fix the cause and cook again."
            )
    if summary is not None:
        state["summary"] = summary
        if "error" in summary:
            state["error"] = summary["error"]
    state["finished"] = summary is not None or state["cancelled"] or "error" in state
    return state

