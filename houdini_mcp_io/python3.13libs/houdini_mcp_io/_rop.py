"""ROP helpers: creation, frame range, execution, background jobs (no tools).

디스크로 나가는 결과물은 ROP 으로 만든다(CLAUDE.md). 이 팩의 내보내기 툴은
전부 여기를 거친다: `ensure_rop` 로 이름·코멘트를 단 ROP 을 만들거나 다시 쓰고,
`set_range` 로 범위를 걸고, `press` 로 포그라운드 렌더하거나 hython 을 띄운다.

`houdini_mcp_base.rop` 에서 필요한 부분을 복사했다. 팩은 서로 import 하지 않는다.
여기서 더한 것은 두 가지다.

- `ensure_rop` 가 SOP 안의 ROP(`rop_fbx` 등)을 위해 입력 연결을 받는다.
- 백그라운드 잡은 공통 잡 파일 규약을 따른다:
  `tempfile.gettempdir()/houdini_mcp_jobs/<job_id>.json`. base `job_status` 가
  이 디렉토리를 읽는다. 띄운 프로세스가 끝나면 같은 파일에 `finished` 와
  `returncode` 를 적는다.

실측(Houdini 22.0.368):

- `f1`/`f2` 에는 기본으로 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지 않고
  `parmTuple("f").set(...)` 하면 **값이 무시되고 식이 이긴다** — io 의
  export_alembic/export_fbx 가 frame_range 를 조용히 무시하던 원인이다
  (Geometry ROP 으로 재현: (3,5,1) 을 넣었는데 1~240 을 전부 썼다).
- ROP 의 `Render in Background` 버튼은 아무 일도 하지 않는다. 백그라운드는
  `$HFS/bin/hython` 을 직접 띄운다. 백그라운드 프로세스는 디스크의 씬을 읽지만
  사용자의 .hip 은 덮어쓰지 않는다 — `hou.hipFile.saveAsBackup()` 으로 사본을 떠
  잡 디렉토리로 옮기고, 백그라운드 쪽에서 `hou.hipFile.setName(원래 경로)` 로
  `$HIP`/`$HIPNAME` 을 되돌린다(saveAsBackup 은 세션 이름과 "저장 안 됨" 상태를
  건드리지 않는다).
- SOP 안의 ROP(`rop_fbx`, `rop_geometry`)도 `hou.RopNode` 라 `render()` 가 된다.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import hou

from . import _paths as paths

PACK = "houdini_mcp_io"

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP 의 프레임 범위 파라미터. 기본값이 식이라 지우고 써야 한다."""

MAX_FOREGROUND_FRAMES = 500
"""포그라운드로 돌릴 프레임 수 상한. 메인 스레드 120초 제한에 걸리기 전에 막는다.

프레임당 비용은 씬마다 다르므로 대략의 경계다. 넘으면 background=True 로 가라고
알려 준다.
"""

JOB_DIR_NAME = "houdini_mcp_jobs"
PROGRESS_REGEX = r"ALF_PROGRESS (\d+)%"


def job_dir() -> Path:
    """공통 잡 파일 디렉토리. 모든 팩이 같은 자리를 쓴다(HOUDINI_MCP_JOB_DIR, 없으면 임시 폴더)."""
    raw = os.environ.get("HOUDINI_MCP_JOB_DIR", "").strip()
    return Path(raw) if raw else Path(tempfile.gettempdir()) / JOB_DIR_NAME


# --------------------------------------------------------------------------
# 범위
# --------------------------------------------------------------------------


def parse_range(frame_range: Sequence[float] | None) -> tuple[float, float, float] | None:
    """[start, end] 또는 [start, end, step] 을 (start, end, step) 으로. None 이면 현재 프레임."""
    if frame_range is None:
        return None
    values = [float(v) for v in frame_range]
    if len(values) == 2:
        values.append(1.0)
    if len(values) != 3:
        raise ValueError(
            f"frame_range must be [start, end] or [start, end, step]: "
            f"{list(frame_range)}. E.g. [1, 24] or [1, 24, 2]"
        )
    start, end, step = values
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}). Swap them.")
    return start, end, step


def frame_count(window: tuple[float, float, float] | None) -> int:
    if window is None:
        return 1
    start, end, step = window
    return int((end - start) / step + 1e-6) + 1


def guard_foreground(window: tuple[float, float, float] | None, background: bool, tool: str) -> None:
    """긴 범위를 앞창에서 돌리지 않는다. 120초 제한에 걸려 중간에 끊긴다."""
    count = frame_count(window)
    if not background and count > MAX_FOREGROUND_FRAMES:
        raise ValueError(
            f"Running {count} frames in the foreground may hit the main-thread time limit (120 s by default) "
            f"(limit {MAX_FOREGROUND_FRAMES}). Call {tool}(..., background=True) instead, or "
            f"test 1-2 frames first and split the range."
        )


def set_range(rop: hou.RopNode, window: tuple[float, float, float] | None) -> dict[str, Any]:
    """프레임 범위를 건다. None 이면 현재 프레임 하나만.

    `f1`/`f2`/`f3` 의 기본 식(`$FSTART`/`$FEND`)을 먼저 지운다. 지우지 않으면
    값을 넣어도 식이 이긴다(실측).
    """
    trange = rop.parm("trange")
    if window is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    start, end, step = window
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


# --------------------------------------------------------------------------
# 만들기
# --------------------------------------------------------------------------


def require_comment(comment: str) -> str:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. The ROP stays in the scene, so say in English what it exports, "
            "e.g. \"Export wall body for Unreal, frames 1-24\""
        )
    return comment.strip()


def ensure_rop(
    network: hou.Node,
    node_type: str,
    name: str,
    comment: str,
    input_node: hou.Node | None = None,
) -> hou.RopNode:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다.

    같은 대상을 두 번 내보낼 때 `geometry1`, `geometry2` 가 쌓이지 않게 한다.
    input_node 를 주면 첫 입력에 연결한다(SOP 안의 `rop_fbx`, LOP 의 `usd_rop`).
    """
    existing = network.node(name)
    if existing is not None:
        if existing.type().name().split("::")[0] != node_type.split("::")[0]:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not {node_type}, so it "
                f"cannot be reused. Rename or delete that node, then call again."
            )
        rop = existing
    else:
        try:
            rop = network.createNode(node_type, name)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not create a {node_type!r} node in {network.path()}: {exc} "
                f"Check that this Houdini installation has that ROP type."
            ) from exc
        if input_node is None:
            rop.moveToGoodPosition()
    if input_node is not None:
        rop.setInput(0, input_node)
        if existing is None:
            rop.setPosition(input_node.position() + hou.Vector2(0, -1.2))
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    return rop


ROP_NETWORK = "/out"
"""내보내기 ROP 을 만들 네트워크. 씬에 남아 사용자가 같은 작업을 다시 돌릴 수 있다."""


def rop_name(node: hou.Node, suffix: str) -> str:
    """대상 노드에서 ROP 이름을 짓는다. 부모 이름을 붙여 다른 오브젝트의 같은
    이름 SOP 과 겹치지 않게 한다. 예: /obj/castle/wall_body -> castle_wall_body_geo"""
    parent = node.parent()
    stem = node.name() if parent is None or parent.path() in ("/", "/obj", "/stage") else (
        f"{parent.name()}_{node.name()}"
    )
    return f"{stem}_{suffix}"


def out_network() -> hou.Node:
    network = hou.node(ROP_NETWORK)
    if network is None:
        raise ValueError(f"No {ROP_NETWORK} network: this scene has nowhere to create the ROP.")
    return network


def set_output(rop: hou.RopNode, parm_name: str, file_path: str) -> str:
    """출력 경로를 원문 그대로 건다. 디렉토리는 ROP 의 mkpath 가 만든다."""
    parm = rop.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} has no {parm_name} parameter. Check the ROP type."
        )
    paths.require_resolved(file_path)
    raw = paths.to_parm(file_path)
    parm.set(raw)
    for flag in ("mkpath", "makepath"):
        mkpath = rop.parm(flag)
        if mkpath is not None:
            mkpath.set(1)
    return raw


def set_parm_checked(rop: hou.RopNode, name: str, value: Any) -> None:
    """ROP 파라미터를 건다. 없으면 버전 차이를 알리는 에러로 바꾼다."""
    parm = rop.parm(name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} ({rop.type().name()}) has no {name} parameter. "
            f"The parameter may have been renamed in another Houdini version. "
            f"Check the real name with node_type_info."
        )
    parm.set(value)


# --------------------------------------------------------------------------
# 실행
# --------------------------------------------------------------------------


def require_saved_scene(action: str) -> str:
    """백그라운드 실행 전 씬 상태를 본다. 한 번도 저장하지 않은 씬이면 막는다."""
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"Cannot run in the background ({action}): the scene has never been saved. "
            f"The background process reads the scene from disk. Save it once with "
            f"save_scene or call with background=False."
        )
    return path


def render_foreground(rop: hou.RopNode, action: str) -> None:
    """앞창에서 ROP 을 돌린다. 실패하면 ROP 에러를 그대로 전한다."""
    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        errors = " ".join(rop.errors()) or str(exc).strip()
        raise ValueError(
            f"Running {rop.path()} failed ({action}): {errors[:400]} "
            f"Check the output path, license and input nodes."
        ) from exc


SPAWN_SCRIPT = """import json
import sys
from datetime import datetime

import hou

snapshot, original, rop_path, job_file = sys.argv[1:5]
frames = [float(value) for value in sys.argv[5:]]
code = 0
error = None
try:
    hou.hipFile.load(snapshot, suppress_save_prompt=True, ignore_load_warnings=True)
    # 사본을 읽었으니 $HIP/$HIPNAME 을 원래 씬 기준으로 되돌린다.
    hou.hipFile.setName(original)
    node = hou.node(rop_path)
    if node is None:
        raise RuntimeError("no such ROP: " + rop_path)
    if frames:
        node.render(frame_range=(frames[0], frames[1], frames[2]), verbose=True)
    else:
        node.render(verbose=True)
    print("done", rop_path)
except Exception as exc:
    code = 1
    error = str(exc)[:2000]
    print("failed", rop_path, error)
try:
    with open(job_file, encoding="utf-8") as handle:
        job = json.load(handle)
    job["finished"] = datetime.now().astimezone().isoformat(timespec="seconds")
    job["returncode"] = code
    if error:
        job["error"] = error
    with open(job_file, "w", encoding="utf-8") as handle:
        json.dump(job, handle, indent=1)
except Exception:
    pass
sys.exit(code)
"""
"""백그라운드 프로세스가 도는 스크립트. hython 은 `-c` 대신 파일을 받는 편이
따옴표 문제에서 자유롭다. 끝나면 잡 파일에 finished/returncode 를 적는다."""


def _snapshot_scene(work: Path) -> Path:
    """현재 세션을 사용자 .hip 을 건드리지 않고 사본으로 내린다.

    `hou.hipFile.saveAsBackup()` 은 현재 세션 이름과 "저장 안 됨" 상태를 그대로 두고
    `$HIP/backup/<이름>_bakN.hip` 에 사본만 쓴다(실측, render/base 팩과 같은 방법).
    사용자 폴더를 어지럽히지 않도록 잡 디렉토리로 옮기고, 방금 만든 backup
    디렉토리가 비면 지운다.
    """
    backup_dir = Path(paths.expand("$HIP")) / "backup"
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
    window: tuple[float, float, float] | None,
    expected_outputs: list[str],
) -> dict[str, Any]:
    """현재 씬의 사본을 떠서 hython 으로 ROP 을 굽는 프로세스를 띄운다. 기다리지 않는다.

    사용자의 .hip 은 덮어쓰지 않는다.

    띄운 직후 잡 파일(`houdini_mcp_jobs/<job_id>.json`)을 쓴다.
    """
    scene = require_saved_scene(action)
    hython = paths.require_hfs_bin("hython")
    alf = rop.parm("alfprogress")
    if alf is not None:
        alf.set(1)  # 로그에 ALF_PROGRESS 가 찍혀야 진행률을 읽을 수 있다.

    job_id = f"{PACK}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_io_rop_"))
    # 백그라운드 프로세스는 디스크의 씬을 읽는다. 방금 만든 ROP 이 빠지지 않도록
    # 현재 세션의 사본을 잡 디렉토리에 뜬다(사용자의 .hip 은 저장하지 않는다).
    snapshot = _snapshot_scene(work)
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "rop.log"
    jobs = job_dir()
    jobs.mkdir(parents=True, exist_ok=True)
    job_file = jobs / f"{job_id}.json"

    command = [str(hython), str(script), snapshot.as_posix(), scene, rop.path(), str(job_file)]
    if window is not None:
        command += [f"{value:g}" for value in window]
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
        raise ValueError(f"Could not start {hython}: {exc}") from exc

    job = {
        "job": job_id,
        "pack": PACK,
        "kind": "rop",
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected_outputs,
        "frame_range": list(window) if window is not None else [hou.frame(), hou.frame(), 1.0],
        "started": datetime.now().astimezone().isoformat(timespec="seconds"),
        "progress_regex": PROGRESS_REGEX,
    }
    job_file.write_text(json.dumps(job, indent=1), encoding="utf-8")
    return {
        "started": True,
        "background": True,
        "job": job_id,
        "job_file": job_file.as_posix(),
        "pid": process.pid,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
        "log": log.as_posix(),
        "note": (
            "Cooking in a separate hython process. This call neither waits for completion nor "
            "verifies the result. Follow progress with job_status(job) and check the result "
            "afterwards with probe_file. The process reads a copy of the current scene made in "
            "the job directory; the user's .hip was not saved."
        ),
    }


def expected_outputs(rop: hou.RopNode, parm_name: str, window: tuple[float, float, float] | None, limit: int = 20) -> list[str]:
    """프레임마다 출력 경로를 풀어 본다. 같은 경로면 한 번만 담는다."""
    parm = rop.parm(parm_name)
    if parm is None:
        return []
    if window is None:
        return [parm.eval()]
    start, end, step = window
    seen: list[str] = []
    frame = start
    while frame <= end + 1e-6 and len(seen) < limit:
        value = parm.evalAtFrame(frame)
        if value not in seen:
            seen.append(value)
        frame += step
    return seen
