"""ROP 헬퍼. 툴은 없다 - TOOL_MODULES 에 넣지 않는다.

`houdini_mcp_base.rop` 의 ensure_rop / set_output / set_range / press / launch 를
복사해 왔다(팩 독립 규칙). 백그라운드 실행은 저장소 공통의 **잡 파일 규약**을
따른다 - 띄운 직후 `<tempdir>/houdini_mcp_jobs/<job_id>.json` 을 쓰고, base 의
`job_status` 가 그것을 읽는다. 팩끼리 import 하지 않고 상태를 공유하는 방법이다.

실측(Houdini 22.0.368):

- `f1`/`f2`/`f3` 에는 기본으로 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지
  않고 값을 넣으면 무시된다.
- ROP 의 `executebackground` 버튼은 아무 일도 하지 않는다. 그래서 백그라운드는
  `$HFS/bin/hython` 을 직접 띄운다. 그 프로세스는 **디스크의 씬**을 읽지만
  사용자의 .hip 은 덮어쓰지 않는다 - `hou.hipFile.saveAsBackup()` 으로 사본을 떠
  잡 디렉토리로 옮기고, 백그라운드 쪽에서 `hou.hipFile.setName(원래 경로)` 로
  `$HIP`/`$HIPNAME` 을 되돌린다(saveAsBackup 은 세션 이름과 "저장 안 됨" 상태를
  건드리지 않는다). 한 번도 저장하지 않은 씬은 `$HIP` 이 정해지지 않고 대화상자가
  뜰 수 있으므로 거절한다.
- Dynamics ROP(`dop`)은 Output DOP 과 달리 자기 f1/f2 를 지킨다. 서브스텝이 2여도
  **프레임마다 파일 하나**를 쓴다(3~7 → 5개). 다만 `$SF` 는 시뮬 프레임이라
  번호가 5, 7, 9... 로 매겨진다.
- 포그라운드 `render()` 중에 `addRenderEventCallback` 의 PreFrame/PostFrame 이
  프레임마다 불리고, 그 시점에 dopnet 은 그 프레임까지 쿡돼 있다. 프레임별
  리포트는 이것으로 모은다(씬의 postframe 파라미터를 건드리지 않는다).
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
"""ROP 의 alfprogress 를 켜면 로그에 찍히는 진행률. 잡 파일에 함께 적는다."""


def jobs_dir() -> Path:
    """잡 파일 디렉토리. 저장소 공통 규약이다 - 경로를 바꾸면 job_status 가 못 읽는다."""
    # HOUDINI_MCP_JOB_DIR 이 있으면 그곳(모든 팩이 같은 규칙 - base rop.job_dir 참고).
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
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다. (노드, 새로 만들었는가)."""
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
    """출력 경로를 원문 그대로 건다. 디렉토리는 ROP 의 mkpath 가 만든다."""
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
    """프레임 범위를 건다. 기본 식($FSTART/$FEND)을 먼저 지운다."""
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
        parm.deleteAllKeyframes()  # 기본 식을 지운다. 안 지우면 값이 무시된다.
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
# 사본을 읽었으니 $HIP/$HIPNAME 을 원래 씬 기준으로 되돌린다.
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
"""백그라운드 hython 이 도는 스크립트. `-c` 대신 파일로 넘겨 따옴표 문제를 피한다."""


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


def launch(
    rop: hou.RopNode,
    action: str,
    kind: str,
    frames: tuple[float, float, float],
    expected_outputs: list[str],
) -> dict[str, Any]:
    """현재 씬의 사본을 떠서 hython 으로 ROP 을 굽는 프로세스를 띄운 뒤 잡 파일을 쓴다.

    사용자의 .hip 은 덮어쓰지 않는다.

    완료를 기다리지 않는다. 상태는 base 의 `job_status(job)` 가 잡 파일을 읽어 준다.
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
            # Windows 에서 콘솔 창이 뜨지 않게 한다. 다른 플랫폼에는 없는 플래그다.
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
