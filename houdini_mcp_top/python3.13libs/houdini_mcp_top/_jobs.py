"""백그라운드 TOP 쿡 - hython 프로세스를 띄우고 잡 파일 규약으로 상태를 남긴다. 툴이 아니다.

잡 파일 규약(docs/design/handoff/_common.md): 띄운 직후
`<tempdir>/houdini_mcp_jobs/<job_id>.json` 에 job/pack/kind/node/pid/log/
expected_outputs/frame_range/started/progress_regex 를 쓴다. base 의 `job_status`
가 이 디렉토리를 읽어 모든 팩의 잡을 한 곳에서 보여 준다. 팩끼리 import 하지 않고
상태를 나누는 방법이다.

TOP 잡은 규약에 `summary` 를 더한다. 백그라운드 프로세스가 끝날 때 `_pdg.status` /
`_pdg.failures` 결과를 그 파일에 쓴다. 쿡은 다른 프로세스에서 일어나므로 이 세션의
PDG 그래프에는 결과가 없다 - top_status(job=...) / failed_work_items(job=...) 가
이 요약을 읽는다.

실측 (Houdini 22.0.368, hython)
- `cookWorkItems(block=True)` 는 GIL 을 놓지 않는다. 다른 파이썬 스레드에서 진행률을
  찍을 수 없었다. 그래서 백그라운드 스크립트는 `block=False` 로 걸고 메인 루프에서
  pdg 워크아이템 상태를 세어 진행률 줄을 찍는다(이 방식으로 in-process 항목도 끝까지
  쿡되는 것을 확인했다).
- 백그라운드는 디스크의 씬을 읽지만 사용자의 .hip 은 덮어쓰지 않는다.
  `hou.hipFile.saveAsBackup()` 으로 사본을 떠 잡 디렉토리로 옮기고, 백그라운드 쪽에서
  `hou.hipFile.setName(원래 경로)` 로 `$HIP`/`$HIPNAME` 을 되돌린다(saveAsBackup 은
  세션 이름과 "저장 안 됨" 상태를 건드리지 않는다 - base/render 팩과 같은 방법).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import hou

PACK = "houdini_mcp_top"
JOB_DIR = Path(tempfile.gettempdir()) / "houdini_mcp_jobs"
PROGRESS_REGEX = r"TOP_PROGRESS (\d+(?:\.\d+)?)%"
LIBDIR = Path(__file__).resolve().parents[1]
"""이 팩의 python3.13libs. 백그라운드 프로세스가 `_pdg` 를 import 하도록 sys.path 에 넣는다."""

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
    # import 도 try 안에 둔다. 여기서 깨져도 요약에 에러가 남아야 폴링이 끝난다.
    import hou

    from houdini_mcp_top import _pdg

    hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
    # 사본을 읽었으니 $HIP/$HIPNAME 을 원래 씬 기준으로 되돌린다.
    hou.hipFile.setName(original)
    node = hou.node(node_path)
    if node is None:
        raise SystemExit("no such TOP node: " + node_path)
    started = time.time()
    if mode == "generate":
        node.cookWorkItems(block=True, generate_only=True)
    else:
        # block=True 는 GIL 을 쥐어 진행률을 찍을 수 없다. 비동기로 걸고 여기서 센다.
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
"""백그라운드 hython 이 도는 스크립트. `-c` 대신 파일로 넘겨 따옴표 문제를 피한다."""


def hython() -> Path:
    """`$HFS/bin/hython`. 확장자는 shutil.which 가 PATHEXT 로 찾는다."""
    hfs = hou.text.expandString("$HFS")
    found = shutil.which("hython", path=str(Path(hfs) / "bin")) if hfs else None
    if not found:
        raise RuntimeError(
            f"hython 을 $HFS/bin 에서 찾지 못했습니다 ({hfs or '$HFS 없음'}). "
            f"Houdini 설치를 확인하거나 background=False 로 이 세션에서 쿡하세요."
        )
    return Path(found)


def require_saved_scene() -> str:
    """한 번도 저장하지 않은 씬은 막는다. $HIP 이 정해지지 않고 사본 저장이 대화상자를 띄울 수 있다."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            "씬을 한 번도 저장하지 않아 백그라운드로 쿡할 수 없습니다. 저장 위치를 묻는 "
            "대화상자가 떠 Houdini 가 멈춥니다. save_scene 으로 한 번 저장한 뒤 다시 부르세요."
        )
    return path


def _snapshot_scene(work: Path) -> Path:
    """현재 세션을 사용자 .hip 을 건드리지 않고 사본으로 내린다.

    `hou.hipFile.saveAsBackup()` 은 현재 세션 이름과 "저장 안 됨" 상태를 그대로 두고
    `$HIP/backup/<이름>_bakN.hip` 에 사본만 쓴다(실측, render/base 팩과 같은 방법).
    사용자 폴더를 어지럽히지 않도록 잡 디렉토리로 옮기고, 방금 만든 backup
    디렉토리가 비면 지운다.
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
            pass  # 비어 있지 않으면 남긴다.
    return target


def launch(node: hou.TopNode, mode: str) -> dict[str, Any]:
    """현재 씬의 사본을 떠서 hython 으로 쿡을 띄우고 잡 파일을 쓴다. 완료를 기다리지 않는다.

    사용자의 .hip 은 덮어쓰지 않는다.
    """
    scene = require_saved_scene()
    exe = hython()
    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_top_"))
    # 방금 만든 노드가 백그라운드에서 빠지지 않도록 현재 세션의 사본을 뜬다.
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
        # 콘솔 창이 뜨지 않게 하고, 취소할 때 taskkill /T 로 자식까지 끝낼 수 있게 한다.
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        # 새 세션으로 띄워 취소할 때 프로세스 그룹(워크아이템 자식 포함)째 끝낸다.
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(
            command, stdout=handle, stderr=subprocess.STDOUT, cwd=str(work), **kwargs
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"{exe} 을 띄우지 못했습니다: {exc}") from exc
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
            f"그런 TOP 잡이 없습니다: {job_id}. cook_top(background=True) 가 돌려준 job 을 주세요. "
            f"있는 TOP 잡: {known[-10:] or '없음'}"
        )
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("pack") != PACK:
        raise ValueError(f"{job_id} 는 {record.get('pack')} 의 잡입니다. job_status 로 보세요.")
    return record


PID_REUSE_SLACK = 5.0
"""잡을 띄운 시각보다 이만큼(초) 늦게 생긴 프로세스는 같은 pid 를 다시 받은 남이다."""


def _started_epoch(record: dict[str, Any]) -> float | None:
    try:
        return datetime.fromisoformat(record["started"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def _win_process_alive(pid: int, started: float | None) -> bool:
    """OpenProcess + GetExitCodeProcess. 생성 시각이 잡보다 늦으면 pid 재사용으로 본다."""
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
        # 접근 거부(5)면 프로세스는 있지만 남의 것이다. 우리가 띄운 것이면 열린다.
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
        # FILETIME 은 1601-01-01 부터 100ns 단위다.
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        created_epoch = ticks / 1e7 - 11644473600.0
        return created_epoch <= started + PID_REUSE_SLACK
    finally:
        kernel32.CloseHandle(handle)


def process_alive(record: dict[str, Any]) -> bool:
    """잡의 hython 이 아직 살아 있는가. pid 가 다른 프로세스에 재사용됐으면 False."""
    pid = int(record["pid"])
    if sys.platform == "win32":
        # Windows 에는 os.kill(pid, 0) 이 없다(0 이 CTRL_C_EVENT 로 해석된다).
        return _win_process_alive(pid, _started_epoch(record))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 있지만 남의 프로세스다 - 우리가 띄운 hython 은 같은 사용자라 이렇게 되지 않는다.
        return False
    # 띄운 프로세스가 좀비로 남아 있으면 kill(0) 이 성공한다. 이 세션이 부모면 거둔다.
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
    """요약이 있으면 끝난 것. 없는데 프로세스도 죽었으면 에러로 끝난 것. 그 밖엔 도는 중."""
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
        # 요약을 쓰고 막 끝났을 수 있으니 한 번 더 읽는다.
        summary = _read_summary(summary_path)
        if summary is None:
            state["error"] = (
                "process exited without summary - hython 이 요약을 남기지 못하고 끝났습니다"
                "(라이선스 없음, 크래시, 강제 종료 등). log_tail 을 보고 고친 뒤 다시 거세요."
            )
    if summary is not None:
        state["summary"] = summary
        if "error" in summary:
            state["error"] = summary["error"]
    state["finished"] = summary is not None or state["cancelled"] or "error" in state
    return state


def cancel(record: dict[str, Any]) -> dict[str, Any]:
    """백그라운드 쿡 프로세스를 자식(워크아이템 프로세스)까지 끝낸다."""
    pid = int(record["pid"])
    if Path(record["summary"]).is_file():
        return {"job": record["job"], "cancelled": False, "reason": "이미 끝난 잡입니다."}
    if not process_alive(record):
        # pid 가 이미 다른 프로세스에 재사용됐을 수 있다. 남의 트리를 죽이지 않는다.
        return {
            "job": record["job"],
            "cancelled": False,
            "reason": "프로세스가 이미 끝났습니다(요약 없이). top_status(job=...) 의 log_tail 로 원인을 보세요.",
        }
    if sys.platform == "win32":
        # Windows 에는 프로세스 그룹 신호가 없다. taskkill /T 가 자식 트리까지 끝낸다.
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ok = proc.returncode == 0
        detail = (proc.stdout or proc.stderr).strip()
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            ok, detail = True, "SIGTERM sent to process group"
        except ProcessLookupError:
            ok, detail = False, "process already gone"
    if ok:
        record["cancelled"] = True
        (JOB_DIR / f"{record['job']}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return {"job": record["job"], "cancelled": ok, "detail": detail[:400]}
