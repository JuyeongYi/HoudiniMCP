"""ROP 헬퍼. 툴은 없다 - TOOL_MODULES 에 넣지 않는다.

`houdini_mcp_base.rop` 의 ensure_rop / set_output / set_range / press / launch 를
복사해 왔다(팩 독립 규칙). 백그라운드 실행은 저장소 공통의 **잡 파일 규약**을
따른다 - 띄운 직후 `<tempdir>/houdini_mcp_jobs/<job_id>.json` 을 쓰고, base 의
`job_status` 가 그것을 읽는다. 팩끼리 import 하지 않고 상태를 공유하는 방법이다.

실측(Houdini 22.0.368):

- `f1`/`f2`/`f3` 에는 기본으로 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지
  않고 값을 넣으면 무시된다.
- ROP 의 `executebackground` 버튼은 아무 일도 하지 않는다. 그래서 백그라운드는
  `$HFS/bin/hython` 을 직접 띄운다. 그 프로세스는 **디스크의 씬**을 읽으므로
  띄우기 전에 현재 경로로 저장한다. 한 번도 저장하지 않은 씬은 저장 위치를 묻는
  모달이 떠 메인 스레드가 멈추므로 거절한다.
- Dynamics ROP(`dop`)은 Output DOP 과 달리 자기 f1/f2 를 지킨다. 서브스텝이 2여도
  **프레임마다 파일 하나**를 쓴다(3~7 → 5개). 다만 `$SF` 는 시뮬 프레임이라
  번호가 5, 7, 9... 로 매겨진다.
- 포그라운드 `render()` 중에 `addRenderEventCallback` 의 PreFrame/PostFrame 이
  프레임마다 불리고, 그 시점에 dopnet 은 그 프레임까지 쿡돼 있다. 프레임별
  리포트는 이것으로 모은다(씬의 postframe 파라미터를 건드리지 않는다).
"""

from __future__ import annotations

import json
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
    return Path(tempfile.gettempdir()) / "houdini_mcp_jobs"


def require_saved_scene(action: str) -> str:
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"씬을 한 번도 저장하지 않아 백그라운드로 돌릴 수 없습니다({action}). "
            f"저장 위치를 묻는 대화상자가 떠 Houdini 가 멈춥니다. save_scene 으로 "
            f"한 번 저장한 뒤 다시 부르거나 background=False 로 짧은 범위를 구우세요."
        )
    return path


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> tuple[hou.RopNode, bool]:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다. (노드, 새로 만들었는가)."""
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"그런 네트워크가 없습니다: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} 는 {existing.type().name()} 입니다. {node_type} 이 "
                f"아니라서 다시 쓸 수 없습니다. 그 노드의 이름을 바꾸거나 지운 뒤 다시 부르세요."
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
        raise ValueError(f"{rop.path()} 에 {parm_name} 파라미터가 없습니다. ROP 타입을 확인하세요.")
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
        raise ValueError(f"end({end:g}) 가 start({start:g}) 보다 앞입니다.")
    if step <= 0:
        raise ValueError(f"step 은 0보다 커야 합니다: {step:g}")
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
            f"{rop.path()} 실행이 실패했습니다: {exc}. validate_simulation 으로 셋업을 "
            f"확인하고, 먼저 test_simulation 으로 짧은 범위를 돌려 보세요."
        ) from exc


SPAWN_SCRIPT = """import sys

import hou

hip, rop_path = sys.argv[1], sys.argv[2]
frames = [float(value) for value in sys.argv[3:]]
hou.hipFile.load(hip, suppress_save_prompt=True, ignore_load_warnings=True)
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


def launch(
    rop: hou.RopNode,
    action: str,
    kind: str,
    frames: tuple[float, float, float],
    expected_outputs: list[str],
) -> dict[str, Any]:
    """현재 씬을 저장하고 hython 으로 ROP 을 굽는 프로세스를 띄운 뒤 잡 파일을 쓴다.

    완료를 기다리지 않는다. 상태는 base 의 `job_status(job)` 가 잡 파일을 읽어 준다.
    """
    scene = require_saved_scene(action)
    hython = _paths.require_hfs_bin("hython")
    if hou.hipFile.hasUnsavedChanges():
        hou.hipFile.save()
    work = Path(tempfile.mkdtemp(prefix="hmcp_dop_rop_"))
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "rop.log"
    command = [str(hython), str(script), scene, rop.path(), *(f"{value:g}" for value in frames)]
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
        raise ValueError(f"{hython} 을 띄우지 못했습니다: {exc}") from exc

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
        "note": (
            "별도 hython 프로세스에서 굽습니다. 이 호출은 완료를 기다리지 않습니다. "
            "씬은 백그라운드가 읽을 수 있도록 현재 경로에 저장했습니다. "
            f"진행은 job_status('{job_id}') 로 봅니다."
        ),
    }
