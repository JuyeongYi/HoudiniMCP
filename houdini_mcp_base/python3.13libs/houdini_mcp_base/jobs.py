"""Background job status and cancellation, in one place whichever pack started the job.

`run_rop(background=True)`, `write_cache(background=True)`, and background renders and sims
of other packs leave a job file right after starting (a convention that shares status while
keeping packs independent):

    <tempfile.gettempdir()>/houdini_mcp_jobs/<job>.json
    {"job", "pack", "kind", "node", "pid", "log", "expected_outputs",
     "frame_range", "started", "progress_regex"}

Optional fields: `summary` (path where the process writes a result summary JSON when it ends - TOP cook),
`cancelled` (true when cancel_job cut it off), `started_epoch`.

`job_status` reads this directory and gives whether the process is alive, the exit code (if it can be known),
the log tail, progress extracted from the log, whether the expected output exists, and the contents of the
summary file if there is one. It only reads files, so it does not use the Houdini main thread.

`cancel_job` cuts off the process tree of any pack's job (Windows `taskkill /T`, elsewhere
SIGTERM to the process group - the method houdini_mcp_render / houdini_mcp_top used).
Pids are reused, so a process that appeared after the job started is treated as someone else's: job_status does
not report the job as running and cancel_job leaves it alone (creation time: GetProcessTimes on Windows, /proc on
Linux. macOS has no cheap way to read creation time, so it only checks whether the process is alive, and when
cutting, if it is not a group leader it cuts just that one process).
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from houdini_mcp import AFFINITY_ANY, tool

from . import rop

MAX_JOBS_LISTED = 30
TAIL_LINES = 20
MAX_TAIL_BYTES = 64 * 1024
MAX_SUMMARY_BYTES = 256 * 1024
"""Upper limit on summary file size job_status includes as is. If exceeded, only the path is given."""
PID_REUSE_SLACK = 5.0
"""A process created this many seconds (or more) after the job started is someone else that got the same pid again."""
DONE_MARKERS = ("done", "HMCP_DONE")
"""First word of the line a job script prints when it finishes (`done <node>`; the render pack prints `HMCP_DONE <rop>`)."""


def _started_epoch(record: dict[str, Any]) -> float | None:
    if isinstance(record.get("started_epoch"), (int, float)):
        return float(record["started_epoch"])
    try:
        return datetime.fromisoformat(str(record["started"])).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _liveness(record: dict[str, Any]) -> tuple[bool | None, int | None]:
    """(Whether the job's process is alive, exit code). None where it cannot be known.

    Uses the Popen handle while this session holds it. Without one (another session, or Houdini was
    restarted) the pid in the job file is checked with platform APIs, without psutil. Pids are reused,
    so a process created after the job started is someone else's: it counts as not alive and its exit
    code is not the job's. job_status and cancel_job both decide with this.
    """
    process = rop.RUNNING.get(record.get("job", ""))
    if process is not None:
        code = process.poll()
        return code is None, code
    if not record.get("pid"):
        return None, None
    pid = int(record["pid"])
    started = _started_epoch(record)
    if sys.platform == "win32":
        # Windows has no os.kill(pid, 0) (0 is interpreted as CTRL_C_EVENT).
        return _win_liveness(pid, started)
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        # PermissionError: it exists but belongs to someone else. The hython we started is the same user.
        return False, None
    created = _linux_created_epoch(pid)
    if created is not None and started is not None and created > started + PID_REUSE_SLACK:
        return False, None
    return True, None


def _win_liveness(pid: int, started: float | None) -> tuple[bool | None, int | None]:
    """_liveness on Windows: OpenProcess + GetExitCodeProcess, creation time from GetProcessTimes."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False, None
    try:
        if started is not None:
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            if kernel32.GetProcessTimes(
                handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
            ):
                # FILETIME counts in 100 ns units from 1601-01-01.
                ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
                if ticks / 1e7 - 11644473600.0 > started + PID_REUSE_SLACK:
                    return False, None
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None, None
        if code.value == 259:  # STILL_ACTIVE
            return True, None
        return False, int(code.value)
    finally:
        kernel32.CloseHandle(handle)


def _linux_created_epoch(pid: int) -> float | None:
    """Time (epoch) a process was created on Linux. None if there is no /proc (macOS).

    Computed from field 22 of /proc/<pid>/stat (clock ticks since boot) and btime of /proc/stat.
    """
    if not sys.platform.startswith("linux"):
        return None
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        # The second field (comm) may contain spaces or parentheses, so count from after the last ')'.
        fields = stat[stat.rindex(")") + 2:].split()
        ticks = int(fields[19])
        boot = next(
            int(line.split()[1]) for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines()
            if line.startswith("btime ")
        )
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def _finished_line(line: str) -> bool:
    words = line.split(maxsplit=1)
    return bool(words) and words[0] in DONE_MARKERS


def _tail(path: Path) -> list[str]:
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - MAX_TAIL_BYTES))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-TAIL_LINES:]


def _progress(lines: list[str], pattern: str | None) -> float | None:
    """Progress (%) from the log. With two captures it is (current, total); with one, read it as a percent."""
    if not pattern:
        return None
    try:
        regex = re.compile(pattern)
    except re.error:
        return None
    for line in reversed(lines):
        match = regex.search(line)
        if not match:
            continue
        groups = [g for g in match.groups() if g is not None]
        try:
            if len(groups) >= 2 and float(groups[1]) > 0:
                return round(100.0 * float(groups[0]) / float(groups[1]), 1)
            if groups:
                return round(float(groups[0]), 1)
        except ValueError:
            return None
    return None


def _status(record: dict[str, Any], detailed: bool) -> dict[str, Any]:
    job = record.get("job", "")
    alive, exit_code = _liveness(record)

    log = Path(record["log"]) if record.get("log") else None
    lines = _tail(log) if log is not None else []
    expected = [Path(p) for p in record.get("expected_outputs") or []]
    present = [p for p in expected if p.is_file()]

    summary, summary_note = _summary(record)
    if alive:
        state = "running"
    elif record.get("cancelled"):
        state = "cancelled"
    elif isinstance(summary, dict) and summary.get("error"):
        state = "failed"
    elif exit_code not in (None, 0):
        state = "failed"
    elif any(_finished_line(line) for line in lines[-3:]) or (expected and len(present) == len(expected)):
        state = "finished"
    elif alive is False:
        state = "exited" if exit_code is None else "finished"
    else:
        state = "unknown"
    if state == "finished" and expected and len(present) < len(expected):
        state = "finished_missing_outputs"

    out: dict[str, Any] = {
        "job": job,
        "pack": record.get("pack"),
        "kind": record.get("kind"),
        "node": record.get("node"),
        "state": state,
        "pid": record.get("pid"),
        "exit_code": exit_code,
        "started": record.get("started"),
        "progress_percent": 100.0 if state == "finished" else _progress(lines, record.get("progress_regex")),
        "outputs": {"expected": len(expected), "present": len(present)},
    }
    if record.get("cancelled"):
        out["cancelled"] = True
    if detailed:
        if summary is not None:
            out["summary"] = summary
        if summary_note:
            out["summary_note"] = summary_note
        out["log"] = log.as_posix() if log is not None else None
        out["log_tail"] = lines
        out["frame_range"] = record.get("frame_range")
        missing = [p.as_posix() for p in expected if not p.is_file()]
        if missing:
            out["missing_outputs"] = missing[:20]
        if state in ("failed", "finished_missing_outputs"):
            out["next"] = "Read the error in log_tail, fix it, then start the job again with the same tool."
    return out


def _summary(record: dict[str, Any]) -> tuple[Any, str | None]:
    """The JSON at the record's `summary` path if there is one. (content, note). (None, None) if there is none."""
    raw = record.get("summary")
    if not raw:
        return None, None
    path = Path(raw)
    if not path.is_file():
        return None, None
    try:
        if path.stat().st_size > MAX_SUMMARY_BYTES:
            return None, f"Summary file exceeds {MAX_SUMMARY_BYTES // 1024} KB and was not included: {path.as_posix()}"
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as exc:
        return None, f"Could not read the summary file ({exc}): {path.as_posix()}"


def _records() -> list[dict[str, Any]]:
    records = []
    for path in rop.job_dir().glob("*.json"):
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    # started is an ISO8601 string, so string order is time order.
    records.sort(key=lambda r: str(r.get("started") or ""), reverse=True)
    return records


@tool(affinity=AFFINITY_ANY)
def job_status(job: str | None = None, pack: str | None = None) -> dict[str, Any]:
    """Status of background jobs (ROP, cache, render, sim, TOP cook): finished or not, percent done, output files present.

    Takes the job id returned by `run_rop(background=True)`, `write_cache(background=True)`
    and background tools of other packages (start_render (render package),
    cook_top(background=True) (top package), etc.). Omit job to list recent jobs. To stop one,
    use `cancel_job`.

    state: running / finished / finished_missing_outputs / failed / cancelled / exited / unknown.
    If failed, the reason is in log_tail. When the job writes a result summary file (e.g. TOP cook
    work-item status and failure list), passing job includes its content verbatim as `summary`.

    Args:
        job: Job id. Example: houdini_mcp_base-1a2b3c4d. Omit to list jobs.
        pack: Filter the list to this pack's jobs. Example: houdini_mcp_render
    """
    records = _records()
    if job:
        for record in records:
            if record.get("job") == job:
                return _status(record, detailed=True)
        known = ", ".join(r.get("job", "") for r in records[:10]) or "(none)"
        raise ValueError(f"No such job: {job}. Recent jobs: {known}. Omit job to list them.")
    if pack:
        records = [r for r in records if r.get("pack") == pack]
    shown = records[:MAX_JOBS_LISTED]
    return {
        "directory": rop.job_dir().as_posix(),
        "count": len(records),
        "jobs": [_status(record, detailed=False) for record in shown],
        "truncated": len(records) > len(shown),
    }


def _kill_tree(pid: int) -> tuple[bool, str]:
    """Cut off a process and its children (husk, work item processes). (success, one-line description)."""
    if sys.platform == "win32":
        # Windows has no process group signal. taskkill /T cuts the child tree too.
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        detail = (proc.stdout + proc.stderr).strip()[:300] or f"taskkill exit {proc.returncode}"
        return proc.returncode == 0, detail
    try:
        group = os.getpgid(pid)
    except ProcessLookupError:
        return False, "The process has already ended."
    # Cut a whole group only for a process that became a group leader via start_new_session at launch. Otherwise
    # (a job launched some other way) the group may be Houdini's own, so cut just that process.
    try:
        if group == pid:
            os.killpg(group, signal.SIGTERM)
            return True, f"Sent SIGTERM to process group {group}."
        os.kill(pid, signal.SIGTERM)
        return True, f"Sent SIGTERM to process {pid} (it is not a group leader, so children may survive)."
    except ProcessLookupError:
        return False, "The process has already ended."


@tool(writes=True, affinity=AFFINITY_ANY)
def cancel_job(job: str) -> dict[str, Any]:
    """Cancel a background job, whichever pack started it: ROP, cache, render (start_render), TOP cook.

    Kills the process and its children (husk, PDG work-item processes). Files written before
    the cancel stay. It records cancelled in the job file, so `job_status(job)` afterwards
    reports state=cancelled. If the job already finished, nothing happens and the result says
    so. If the pid was already reused by another process (one started after the job), it is
    not killed.

    An in-process cook running inside this session (TOP's in-process cook) is not a job;
    stop it with that pack's tool (cook_top(mode="cancel") (top package)).

    Args:
        job: Job id returned by a background tool. Example: houdini_mcp_render-1a2b3c4d.
            If unknown, list jobs with job_status().
    """
    path = rop.job_dir() / f"{job}.json"
    if not path.is_file():
        known = ", ".join(r.get("job", "") for r in _records()[:10]) or "(none)"
        raise ValueError(f"No such job: {job}. Recent jobs: {known}. List them with job_status().")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not read the job file: {path.as_posix()} ({exc})") from exc
    if not record.get("pid"):
        raise ValueError(f"The job file of {job} has no pid, so it cannot be cancelled: {path.as_posix()}")
    pid = int(record["pid"])
    if record.get("cancelled"):
        return {"job": job, "cancelled": False, "state": "cancelled", "note": "This job was already cancelled."}
    if not _liveness(record)[0]:
        status = _status(record, detailed=False)
        return {
            "job": job,
            "cancelled": False,
            "state": status["state"],
            "note": (
                "The process has already ended (or its pid was reused by another process). Nothing to cancel. "
                f"See the result and log_tail with job_status('{job}')."
            ),
        }
    ok, detail = _kill_tree(pid)
    if ok:
        record["cancelled"] = True
        try:
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    return {
        "job": job,
        "pack": record.get("pack"),
        "cancelled": ok,
        "pid": pid,
        "detail": detail,
        "next": f"Check the outputs already written and the log with job_status('{job}').",
    }
