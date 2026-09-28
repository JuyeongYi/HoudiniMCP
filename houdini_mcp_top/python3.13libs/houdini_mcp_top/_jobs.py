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
- ROP 의 `executebackground` 처럼 디스크의 씬을 읽으므로 띄우기 전에 저장한다.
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

hip, node_path, mode, summary_path, libdir = sys.argv[1:6]
sys.path.insert(0, libdir)

import hou

from houdini_mcp_top import _pdg


def write(payload):
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)


try:
    hou.hipFile.load(hip, suppress_save_prompt=True, ignore_load_warnings=True)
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
    """백그라운드는 디스크의 씬을 읽는다. 한 번도 저장하지 않은 씬은 막는다."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            "씬을 한 번도 저장하지 않아 백그라운드로 쿡할 수 없습니다. 저장 위치를 묻는 "
            "대화상자가 떠 Houdini 가 멈춥니다. save_scene 으로 한 번 저장한 뒤 다시 부르세요."
        )
    if hou.hipFile.hasUnsavedChanges():
        # 방금 만든 노드가 백그라운드 프로세스에서 빠지지 않게 현재 경로로 저장한다.
        hou.hipFile.save()
    return path


def launch(node: hou.TopNode, mode: str) -> dict[str, Any]:
    """hython 으로 쿡을 띄우고 잡 파일을 쓴다. 완료를 기다리지 않는다."""
    scene = require_saved_scene()
    exe = hython()
    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_top_"))
    script = work / "cook_top.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "cook.log"
    summary = work / "summary.json"
    command = [str(exe), str(script), scene, node.path(), mode, str(summary), str(LIBDIR)]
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


def job_state(record: dict[str, Any], tail_lines: int = 15) -> dict[str, Any]:
    """요약이 있으면 끝난 것. 없으면 로그 꼬리와 마지막 진행률."""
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
    if summary_path.is_file():
        try:
            state["summary"] = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state["summary"] = None
    state["finished"] = bool(state.get("summary")) or state["cancelled"]
    return state


def cancel(record: dict[str, Any]) -> dict[str, Any]:
    """백그라운드 쿡 프로세스를 자식(워크아이템 프로세스)까지 끝낸다."""
    pid = int(record["pid"])
    if Path(record["summary"]).is_file():
        return {"job": record["job"], "cancelled": False, "reason": "이미 끝난 잡입니다."}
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
    record["cancelled"] = True
    (JOB_DIR / f"{record['job']}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return {"job": record["job"], "cancelled": ok, "detail": detail[:400]}
