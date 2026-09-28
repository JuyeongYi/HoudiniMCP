"""백그라운드 작업 상태 - 어느 팩이 띄웠든 한 곳에서 본다.

`run_rop(background=True)`, `write_cache(background=True)`, 그리고 다른 팩의
백그라운드 렌더·시뮬은 띄운 직후 잡 파일을 남긴다(팩 독립을 지키면서 상태를
공유하는 규약):

    <tempfile.gettempdir()>/houdini_mcp_jobs/<job>.json
    {"job", "pack", "kind", "node", "pid", "log", "expected_outputs",
     "frame_range", "started", "progress_regex"}

`job_status` 는 이 디렉토리를 읽어 프로세스가 살아 있는지, 종료 코드(알 수 있으면),
로그 끝, 로그에서 뽑은 진행률, 기대 출력이 생겼는지를 준다. 파일을 읽기만 하므로
Houdini 메인 스레드를 쓰지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from houdini_mcp import AFFINITY_ANY, tool

from . import rop

MAX_JOBS_LISTED = 30
TAIL_LINES = 20
MAX_TAIL_BYTES = 64 * 1024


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

    if alive:
        state = "running"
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
    if detailed:
        out["log"] = log.as_posix() if log is not None else None
        out["log_tail"] = lines
        out["frame_range"] = record.get("frame_range")
        missing = [p.as_posix() for p in expected if not p.is_file()]
        if missing:
            out["missing_outputs"] = missing[:20]
        if state in ("failed", "finished_missing_outputs"):
            out["next"] = "log_tail 에서 에러를 보고, 고친 뒤 같은 툴로 다시 띄우세요."
    return out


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
    """백그라운드 작업(ROP·캐시·렌더·시뮬)의 상태. 끝났는지, 몇 %인지, 파일이 생겼는지.

    `run_rop(background=True)`, `write_cache(background=True)` 와 다른 팩의 백그라운드
    작업이 돌려준 job 을 준다. job 을 생략하면 최근 작업 목록을 준다.

    state: running / finished / finished_missing_outputs / failed / exited / unknown.
    failed 면 log_tail 에 이유가 있다.

    Args:
        job: 작업 id. 예: houdini_mcp_base-1a2b3c4d. 생략하면 목록.
        pack: 목록을 이 팩의 작업으로 거른다. 예: houdini_mcp_render
    """
    records = _records()
    if job:
        for record in records:
            if record.get("job") == job:
                return _status(record, detailed=True)
        known = ", ".join(r.get("job", "") for r in records[:10]) or "(없음)"
        raise ValueError(f"그런 작업이 없습니다: {job}. 최근 작업: {known}. job 을 비우면 목록을 줍니다.")
    if pack:
        records = [r for r in records if r.get("pack") == pack]
    shown = records[:MAX_JOBS_LISTED]
    return {
        "directory": rop.job_dir().as_posix(),
        "count": len(records),
        "jobs": [_status(record, detailed=False) for record in shown],
        "truncated": len(records) > len(shown),
    }
