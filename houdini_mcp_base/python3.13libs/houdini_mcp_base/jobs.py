"""Background job status and cancellation, in one place whichever pack started the job.

`run_rop(background=True)`, `write_cache(background=True)`, 그리고 다른 팩의
백그라운드 렌더·시뮬은 띄운 직후 잡 파일을 남긴다(팩 독립을 지키면서 상태를
공유하는 규약):

    <tempfile.gettempdir()>/houdini_mcp_jobs/<job>.json
    {"job", "pack", "kind", "node", "pid", "log", "expected_outputs",
     "frame_range", "started", "progress_regex"}

선택 필드: `summary`(프로세스가 끝날 때 결과 요약 JSON 을 쓰는 경로 - TOP 쿡),
`cancelled`(cancel_job 이 끊었을 때 true), `started_epoch`.

`job_status` 는 이 디렉토리를 읽어 프로세스가 살아 있는지, 종료 코드(알 수 있으면),
로그 끝, 로그에서 뽑은 진행률, 기대 출력이 생겼는지, 요약 파일이 있으면 그 내용을
준다. 파일을 읽기만 하므로 Houdini 메인 스레드를 쓰지 않는다.

`cancel_job` 은 어느 팩의 잡이든 프로세스 트리를 끊는다(Windows 는 `taskkill /T`,
그 밖은 프로세스 그룹 SIGTERM - houdini_mcp_render / houdini_mcp_top 이 쓰던 방법).
pid 는 재사용되므로 잡이 시작된 뒤에 생긴 프로세스는 남으로 보고 건드리지 않는다
(생성 시각: Windows 는 GetProcessTimes, Linux 는 /proc. macOS 는 생성 시각을 싸게 읽을
길이 없어 살아 있는지만 보고, 끊을 때 그룹 리더가 아니면 그 프로세스 하나만 끊는다).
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
"""job_status 가 그대로 실어 줄 요약 파일 크기 상한. 넘으면 경로만 준다."""
PID_REUSE_SLACK = 5.0
"""잡을 띄운 시각보다 이만큼(초) 늦게 생긴 프로세스는 같은 pid 를 다시 받은 남이다."""


def _alive(pid: int) -> tuple[bool | None, int | None]:
    """(살아 있는지, 종료 코드). 알 수 없으면 None.

    psutil 없이 플랫폼 API 로 본다. Windows 는 OpenProcess + GetExitCodeProcess 로
    종료 코드까지 얻고, 나머지는 signal 0 으로 존재만 본다.
    """
    if sys.platform == "win32":
        # Windows 에는 os.kill(pid, 0) 이 없어 커널 API 를 직접 부른다.
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False, None
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None, None
            still_active = 259
            return (True, None) if code.value == still_active else (False, int(code.value))
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False, None
    except PermissionError:
        return True, None
    return True, None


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
    """로그에서 진행률(%). 캡처가 둘이면 (현재, 전체), 하나면 퍼센트로 본다."""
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
    process = rop.RUNNING.get(job)
    if process is not None:
        code = process.poll()
        alive, exit_code = code is None, code
    elif record.get("pid"):
        alive, exit_code = _alive(int(record["pid"]))
    else:
        alive, exit_code = None, None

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
    elif any("done" in line for line in lines[-3:]) or (expected and len(present) == len(expected)):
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
    """레코드에 `summary` 경로가 있으면 그 JSON. (내용, 안내). 없으면 (None, None)."""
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
    # started 는 ISO8601 문자열이라 문자열 정렬이 곧 시간 순서다.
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


def _started_epoch(record: dict[str, Any]) -> float | None:
    if isinstance(record.get("started_epoch"), (int, float)):
        return float(record["started_epoch"])
    try:
        return datetime.fromisoformat(str(record["started"])).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _win_owned_alive(pid: int, started: float | None) -> bool:
    """살아 있고, 잡보다 먼저 생긴(= pid 를 재사용한 남이 아닌) 프로세스인가. Windows 전용."""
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
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:
            return False  # 259 = STILL_ACTIVE
        if started is None:
            return True
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)
        ):
            return True
        # FILETIME 은 1601-01-01 부터 100ns 단위다.
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return ticks / 1e7 - 11644473600.0 <= started + PID_REUSE_SLACK
    finally:
        kernel32.CloseHandle(handle)


def _owned_alive(record: dict[str, Any]) -> bool:
    """잡의 프로세스가 아직 살아 있는가. pid 가 다른 프로세스에 재사용됐으면 False."""
    process = rop.RUNNING.get(record.get("job", ""))
    if process is not None:
        return process.poll() is None
    pid = int(record["pid"])
    if sys.platform == "win32":
        # Windows 에는 os.kill(pid, 0) 이 없다(0 이 CTRL_C_EVENT 로 해석된다).
        return _win_owned_alive(pid, _started_epoch(record))
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        # PermissionError: 있지만 남의 프로세스다. 우리가 띄운 hython 은 같은 사용자다.
        return False
    created = _linux_created_epoch(pid)
    started = _started_epoch(record)
    if created is not None and started is not None:
        return created <= started + PID_REUSE_SLACK
    return True


def _linux_created_epoch(pid: int) -> float | None:
    """Linux 에서 프로세스가 생긴 시각(epoch). /proc 이 없으면(macOS) None.

    /proc/<pid>/stat 의 22번째 필드(부팅 후 클럭 틱)와 /proc/stat 의 btime 으로 계산한다.
    """
    if not sys.platform.startswith("linux"):
        return None
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        # 둘째 필드(comm)에 공백·괄호가 있을 수 있어 마지막 ')' 뒤부터 센다.
        fields = stat[stat.rindex(")") + 2:].split()
        ticks = int(fields[19])
        boot = next(
            int(line.split()[1]) for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines()
            if line.startswith("btime ")
        )
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def _kill_tree(pid: int) -> tuple[bool, str]:
    """프로세스와 그 자식(husk, 워크아이템 프로세스)까지 끊는다. (성공, 한 줄 설명)."""
    if sys.platform == "win32":
        # Windows 에는 프로세스 그룹 시그널이 없다. taskkill /T 가 자식 트리까지 끊는다.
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
    # 띄울 때 start_new_session 으로 그룹 리더가 된 프로세스만 그룹째 끊는다. 아니면
    # (다른 방식으로 띄운 잡) 그룹이 Houdini 자신의 것일 수 있으므로 그 프로세스만 끊는다.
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
    if not _owned_alive(record):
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
