"""렌더 ROP 을 만들고 백그라운드 hython 으로 돌리는 헬퍼. 툴은 없다.

houdini_mcp_base 의 rop 모듈(`ensure_rop` / `set_range` / `launch`)에서 필요한 부분을
복사해 렌더용으로 고쳤다(팩 독립 원칙). 디스크로 나가는 렌더는 ROP 으로 만든다 -
씬에 남은 ROP 으로 사람이 같은 렌더를 버튼 하나로 다시 돌릴 수 있다.

실측(Houdini 22.0.368, hython):

- `usdrender_rop` 의 `f1`/`f2` 에는 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지
  않고 값을 넣으면 무시된다 - `set_range` 가 지운다.
- `executebackground` 버튼은 hython 에서 누르면 husk 를 띄워 **그 자리에서 렌더하고**
  끝난 뒤에 돌아온다(64x48 한 장 3.5초, 별도 hbatch 프로세스 없음). 이전 문서의
  "hip 을 저장해 hbatch 를 띄운다" 는 hython 에서 재현되지 않았고, base 의
  "GUI 에서 누르면 아무 일도 안 한다" 는 hython 으로는 확인할 수 없다. 어느 쪽이든
  핸들을 돌려주지 않으므로 쓰지 않는다.
- 그래서 백그라운드는 `$HFS/bin/hython` 을 직접 띄워 `RopNode.render()` 를 부른다.
  `alfprogress` 를 켜면 husk 가 `ALF_PROGRESS n%` 를 stdout 으로 찍고, hython 의
  stdout 을 로그 파일로 돌리면 그 줄이 그대로 로그에 남는다.
- `soho_foreground` 가 꺼져 있으면 ROP 이 husk 를 띄우고 기다리지 않는다. 그러면
  hython 이 먼저 끝나 잡의 pid 가 렌더 수명과 어긋난다. 백그라운드 스크립트 안에서만
  켠다(씬에는 남기지 않는다).
- **씬을 덮어쓰지 않는다.** 백그라운드 프로세스는 디스크의 씬을 읽으므로 현재 상태를
  디스크에 내려야 하지만, 사용자의 .hip 에 저장하면 사용자가 원하지 않은 저장이 된다.
  `hou.hipFile.saveAsBackup()` 은 현재 세션 이름과 "저장 안 됨" 상태를 그대로 두고
  사본만 쓴다(실측). 사본을 잡 디렉토리로 옮기고, 백그라운드에서 읽은 뒤
  `hou.hipFile.setName(원래 경로)` 로 `$HIP`/`$HIPNAME` 을 원래 씬 기준으로 돌린다
  (실측: 출력 경로의 `$HIP` 이 원래 디렉토리로 풀린다).
"""

from __future__ import annotations

import json
import os
import shutil
import signal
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

JOBS_DIR = Path(tempfile.gettempdir()) / "houdini_mcp_jobs"
"""백그라운드 잡 파일 규약의 디렉토리. base 의 `job_status` 가 여기를 읽는다."""

PROGRESS_REGEX = r"ALF_PROGRESS (\d+)%"
"""husk 가 `alfprogress` 로 찍는 진행률 줄. 프레임마다 0 에서 100 으로 다시 돈다."""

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
"""ROP 이 출력 경로를 담는 파라미터 이름들. HOM 에 공통 규약이 없어 실측으로
모았다. 값이 있는 첫 번째 것만 쓴다 - usdrender_rop 의 `lopoutput` 은 husk 에
넘기는 임시 USD 라 결과가 아니므로 `outputimage` 가 비었을 때도 뒤로 둔다."""

MAX_LISTED_OUTPUTS = 20

_PROCESSES: dict[str, subprocess.Popen] = {}
"""이 세션이 띄운 잡. 끝난 뒤에도 남겨 둔다 - cancel 이 "이 세션의 잡인가" 를 여기서
안다(pid 재사용 때문에 남의 pid 를 끊지 않기 위해). 거두기는 _reap 이 한다."""


# ---- ROP 만들기와 범위 ----------------------------------------------------


def ensure_rop(parent: hou.Node, node_type: str, name: str, comment: str) -> hou.RopNode:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다.

    같은 대상을 두 번 렌더할 때마다 `usdrender_rop1`, `usdrender_rop2` 가 쌓이지 않게
    한다. 코멘트는 새로 받은 것으로 갈아 끼운다.
    """
    existing = parent.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} 는 {existing.type().name()} 입니다. {node_type} 이 "
                f"아니라서 다시 쓸 수 없습니다. rop_name 을 다른 것으로 주세요."
            )
        rop = existing
    else:
        rop = parent.createNode(node_type, name)
        rop.moveToGoodPosition()
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    return rop


def set_range(rop: hou.RopNode, frame_range: list[float] | None) -> tuple[float, float, float]:
    """프레임 범위를 건다. 생략하면 현재 프레임 하나. (start, end, step) 을 돌려준다.

    `f1`/`f2`/`f3` 의 기본 식(`$FSTART`/`$FEND`)을 먼저 지운다. 지우지 않으면 값을
    넣어도 식이 이긴다. 범위를 받지 않았을 때 ROP 에 걸린 전체 범위로 돌리지 않는다 -
    모르는 사이에 긴 시퀀스를 걸게 되기 때문이다.
    """
    trange = rop.parm("trange")
    if not frame_range:
        if trange is not None:
            trange.set(0)
        current = float(hou.frame())
        return current, current, 1.0
    if len(frame_range) > 3:
        raise ValueError(
            f"frame_range 는 [시작], [시작, 끝] 또는 [시작, 끝, 증가폭] 입니다: {frame_range}"
        )
    start = float(frame_range[0])
    end = float(frame_range[1]) if len(frame_range) > 1 else start
    step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
    if end < start:
        raise ValueError(f"끝 프레임({end:g})이 시작({start:g})보다 앞입니다.")
    if step <= 0:
        raise ValueError(f"증가폭은 0보다 커야 합니다: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # 기본 식($FSTART 등)을 지운다.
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
    """ROP 이 프레임마다 쓸 파일(전개판). 값이 있는 첫 출력 파라미터만 본다."""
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
                break  # husk 에 넘기는 임시 USD. 결과 이미지가 아니다.
            resolved = paths.to_path(value, frame).as_posix()
            if resolved not in seen:
                seen.append(resolved)
            break
    return seen


# ---- 백그라운드 실행 ------------------------------------------------------


def require_saved_scene() -> str:
    """한 번도 저장하지 않은 씬은 막는다. 사본 저장이 대화상자를 띄울 수 있다."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            "씬을 한 번도 저장하지 않아 백그라운드로 렌더할 수 없습니다. 백그라운드 "
            "프로세스는 디스크의 씬을 읽고, $HIP 이 어디인지도 씬 경로로 정해집니다. "
            "save_scene 으로 한 번 저장한 뒤 다시 부르세요."
        )
    return path


def _snapshot_scene(work: Path) -> Path:
    """현재 세션을 사용자 .hip 을 건드리지 않고 사본으로 내린다.

    saveAsBackup 은 `$HIP/backup/<이름>_bakN.hip` 에 쓴다. 사용자 폴더를 어지럽히지
    않도록 잡 디렉토리로 옮기고, 방금 만든 backup 디렉토리가 비면 지운다.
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
            pass  # 비어 있지 않으면 남긴다.
    return target


SPAWN_SCRIPT = """import sys
import traceback

import hou

snapshot, original, rop_path = sys.argv[1], sys.argv[2], sys.argv[3]
start, end, step = (float(value) for value in sys.argv[4:7])
hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
# 사본을 읽었으니 $HIP/$HIPNAME 을 원래 씬 기준으로 되돌린다.
hou.hipFile.setName(original)
node = hou.node(rop_path)
if node is None:
    raise SystemExit("no such ROP: " + rop_path)
# 이 프로세스 안에서만 켠다. husk 를 기다리고(pid 수명 = 렌더 수명),
# ALF_PROGRESS 를 로그로 내보낸다.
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
"""백그라운드 hython 이 도는 스크립트. `-c` 대신 파일을 받는 편이 따옴표 문제에서
자유롭다."""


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
            f"그런 렌더 잡이 없습니다: {job_id}. 이 팩의 잡: {', '.join(known[-10:]) or '없음'}. "
            f"job_status() 를 인자 없이 부르면 전부 볼 수 있습니다."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _reap(job_id: str, process: subprocess.Popen) -> None:
    """끝난 프로세스를 거두고 종료 코드를 잡 파일에 남긴다(데몬 스레드)."""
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
    """씬 사본을 내리고 hython 으로 ROP 을 렌더하는 프로세스를 띄운다. 기다리지 않는다.

    띄운 직후 잡 파일(`_common.md` 의 규약)을 쓴다. 진행·로그·출력 확인은 base 의
    `job_status` 가 그 파일로 한다.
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
        # 콘솔 창을 띄우지 않는다. 다른 플랫폼에는 없는 플래그다.
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        # 프로세스 그룹을 따로 둬야 cancel 때 hython 과 husk 를 함께 끊을 수 있다.
        options["start_new_session"] = True
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command, stdout=handle, stderr=subprocess.STDOUT, cwd=str(work), **options
        )
    except OSError as exc:
        handle.close()
        raise ValueError(f"{hython} 을 띄우지 못했습니다: {exc}") from exc
    handle.close()  # 자식이 핸들을 물려받았다. 부모 쪽은 닫는다.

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
    _PROCESSES[job_id] = process
    threading.Thread(target=_reap, args=(job_id, process), daemon=True).start()
    return record


def kill_tree(pid: int) -> str:
    """hython 과 그 아래 husk 까지 끊는다. 무엇을 했는지 한 줄로 돌려준다."""
    if sys.platform == "win32":
        # Windows 에는 프로세스 그룹 시그널이 없다. taskkill /T 가 자식까지 끊는다.
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return (proc.stdout + proc.stderr).strip()[:300] or f"taskkill exit {proc.returncode}"
    try:
        os.killpg(pid, signal.SIGTERM)  # launch 가 start_new_session 으로 띄웠다.
    except ProcessLookupError:
        return "이미 끝난 프로세스입니다."
    return f"SIGTERM 을 프로세스 그룹 {pid} 에 보냈습니다."


def is_running(job_id: str) -> bool | None:
    """이 세션이 띄운 잡이면 확실히 안다. 아니면 None(모른다)."""
    process = _PROCESSES.get(job_id)
    if process is not None:
        return process.poll() is None
    return None


def mark_cancelled(job_id: str) -> None:
    path = job_file(job_id)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        record["cancelled"] = True
        _write_job(path, record)
    except (OSError, ValueError):
        pass
