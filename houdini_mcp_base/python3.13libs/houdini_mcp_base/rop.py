"""ROP 으로 굽는다 - 범용 실행 툴 하나와 팩들이 함께 쓰는 헬퍼.

프레임마다 파이썬 루프로 쿡하고 저장하는 대신 ROP 에 맡기면 둘을 얻는다.
프레임 진행과 경로 전개를 Houdini 가 하고, 백그라운드 실행으로 메인 스레드
120초 제한(`MainThreadTimeout`)을 피한다. 남는 ROP 은 씬에 그대로 있어서
사용자가 같은 작업을 버튼으로 다시 돌릴 수 있다.

실측(Houdini 22.0.368):

- `executebackground` 는 hip 을 임시로 저장해 별도 프로세스를 띄운다.
  **저장되지 않은 씬이면 모달 대화상자가 떠 메인 스레드를 막는다.** 그래서
  걸기 전에 저장 상태를 본다.
- `f1`/`f2`/`f3` 에는 기본으로 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지
  않고 값을 넣으면 무시된다.
- `execute` 는 버튼이다. 값을 set 하지 않고 눌러야 한다.
- **`executebackground` 버튼은 누르면 아무 일도 하지 않는다**(22.0.368 실측:
  임시 hip 도, 프로세스도, 에러도 없다). 그래서 백그라운드는 우리가 직접
  `$HFS/bin/hython` 을 띄워 처리한다. 같은 씬을 `hbatch` 로 돌리면 정상으로
  구워지므로 라이선스 문제는 아니다.
- 출력 경로 파라미터에는 **원문**을 건다. 전개판을 넣으면 씬을 옮겼을 때 깨진다.
- 백그라운드 프로세스는 **디스크에 저장된 씬**을 읽는다. 그래서 띄우기 전에
  현재 경로로 저장한다. 저장하지 않으면 방금 만든 ROP 이 빠진다.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import paths

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP 의 프레임 범위 파라미터. 기본값이 식이라 지우고 써야 한다."""


def require_saved_scene(action: str) -> str:
    """백그라운드 실행 전 씬 상태를 본다. 한 번도 저장하지 않은 씬이면 막는다.

    `executebackground` 는 현재 씬을 임시 파일로 저장해 띄우므로 저장하지 않은
    변경도 함께 간다. 다만 한 번도 저장하지 않은 씬에서는 저장 위치를 묻는 모달
    대화상자가 떠 메인 스레드가 멈춘다(실측).
    """
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"씬을 한 번도 저장하지 않아 백그라운드로 돌릴 수 없습니다({action}). "
            f"저장 위치를 묻는 대화상자가 떠 Houdini 가 멈춥니다. save_scene 으로 "
            f"한 번 저장한 뒤 다시 부르세요."
        )
    return path


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다.

    같은 대상을 두 번 구울 때마다 `geometry1`, `geometry2` 가 쌓이지 않게 한다.
    """
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"그런 네트워크가 없습니다: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} 는 {existing.type().name()} 입니다. "
                f"{node_type} 이 아니라서 다시 쓸 수 없습니다. name 을 다른 것으로 주세요."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    rop.moveToGoodPosition()
    return rop


def set_output(rop: hou.RopNode, parm_name: str, file_path: str) -> str:
    """출력 경로를 원문 그대로 건다. 디렉토리는 ROP 의 mkpath 가 만든다."""
    parm = rop.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} 에 {parm_name} 파라미터가 없습니다. ROP 타입을 확인하세요."
        )
    paths.require_resolved(file_path)
    raw = paths.to_parm(file_path)
    parm.set(raw)
    mkpath = rop.parm("mkpath")
    if mkpath is not None:
        mkpath.set(1)
    return raw


def set_range(rop: hou.RopNode, start: float | None, end: float | None, step: float = 1.0) -> dict[str, Any]:
    """프레임 범위를 건다. start 가 없으면 현재 프레임 하나만 굽는다.

    `f1`/`f2`/`f3` 의 기본 식(`$FSTART`/`$FEND`)을 먼저 지운다. 지우지 않으면
    값을 넣어도 식이 이긴다.
    """
    trange = rop.parm("trange")
    if start is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    if end is None:
        end = start
    if end < start:
        raise ValueError(f"end({end:g}) 가 start({start:g}) 보다 앞입니다.")
    if step <= 0:
        raise ValueError(f"step 은 0보다 커야 합니다: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # 기본 식($FSTART 등)을 지운다. 안 지우면 값이 무시된다.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


def press(rop: hou.RopNode, background: bool, action: str) -> dict[str, Any]:
    """ROP 을 실행한다. background 면 hython 프로세스를 띄우고 바로 돌아온다."""
    if background:
        return launch(rop, action)
    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(f"{rop.path()} 실행이 실패했습니다: {exc}") from exc
    return {"started": True, "background": False, "completed": True}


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
"""백그라운드 프로세스가 도는 스크립트. hython 은 `-c` 대신 파일을 받는 편이
따옴표 문제에서 자유롭다."""


def launch(rop: hou.RopNode, action: str, frames: tuple[float, float, float] | None = None) -> dict[str, Any]:
    """현재 씬을 저장하고 hython 으로 ROP 을 굽는 프로세스를 띄운다.

    완료를 기다리지 않는다. 로그 파일 경로를 함께 돌려주므로 끝났는지는 결과
    파일이나 로그로 확인한다.
    """
    scene = require_saved_scene(action)
    hython = paths.require_hfs_bin("hython")
    # 백그라운드 프로세스는 디스크의 씬을 읽는다. 방금 만든 ROP 이 빠지지 않게
    # 현재 경로로 저장한다(경로를 바꾸지 않으므로 사용자의 파일 그대로다).
    if hou.hipFile.hasUnsavedChanges():
        hou.hipFile.save()
    work = Path(tempfile.mkdtemp(prefix="hmcp_rop_"))
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    log = work / "rop.log"
    command = [str(hython), str(script), scene, rop.path()]
    if frames is not None:
        command += [f"{value:g}" for value in frames]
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
    return {
        "started": True,
        "background": True,
        "pid": process.pid,
        "scene": scene,
        "log": log.as_posix(),
        "command": " ".join(command),
        "note": (
            "별도 hython 프로세스에서 굽습니다. 이 호출은 완료를 기다리지 않습니다. "
            "씬은 백그라운드가 읽을 수 있도록 현재 경로에 저장했습니다. 진행은 log 를, "
            "결과는 probe_file 을 보세요."
        ),
    }


OUTPUT_PARMS = ("sopoutput", "dopoutput", "copoutput", "lopoutput", "picture", "filename", "sopoutput1")
"""ROP 타입마다 출력 경로 파라미터 이름이 다르다. 있는 것을 앞에서부터 고른다.

타입마다 툴을 따로 두지 않는 이유다. 누르는 방법은 같고 이 이름만 다르다.
"""

MAX_LISTED_OUTPUTS = 20


def output_parm(rop: hou.RopNode) -> hou.Parm | None:
    for name in OUTPUT_PARMS:
        parm = rop.parm(name)
        if parm is not None:
            return parm
    return None


def expected_outputs(rop: hou.RopNode, start: float, end: float, step: float) -> list[str]:
    """프레임마다 출력 경로를 풀어 본다. 같은 경로면 한 번만 담는다."""
    parm = output_parm(rop)
    if parm is None:
        return []
    seen: list[str] = []
    frame = start
    while frame <= end and len(seen) < MAX_LISTED_OUTPUTS:
        try:
            value = parm.evalAtFrame(frame)
        except hou.OperationFailed:
            break
        if value not in seen:
            seen.append(value)
        frame += step
    return seen


@tool()
@undoable("Run ROP")
def run_rop(
    path: str,
    frame_range: list[float] | None = None,
    background: bool = False,
    output: str | None = None,
) -> dict[str, Any]:
    """ROP 을 실행한다. 타입을 가리지 않는다 - Geometry, Dynamics, Comp, Alembic, 렌더.

    ROP 마다 전용 툴을 두지 않는다. 누르는 방법은 같고 출력 경로 파라미터 이름만
    다르므로(`sopoutput`, `dopoutput`, `copoutput`, `picture` ...) 여기서 골라 쓴다.
    노드를 만들고 파라미터를 거는 것은 `create_node` / `set_parms` 가 한다.

    `background=True` 면 hython 프로세스를 띄우고 바로 돌아온다. 긴 시퀀스를
    앞창에서 돌리면 메인 스레드 120초 제한에 걸리기 때문이다. 백그라운드는 디스크의
    씬을 읽으므로 **현재 경로로 저장한 뒤** 띄운다. 한 번도 저장하지 않은 씬은 거절한다.

    ROP 자체의 `Render in Background` 버튼은 쓰지 않는다. 눌러도 아무 일도 하지
    않는다(22.0.368 실측).

    결과 파일을 검증하려면 포맷에 맞는 툴을 쓴다 - `probe_file`, `image_info`,
    `geometry_stats`.

    Args:
        path: ROP 노드 경로. 예: /out/wall_geo_rop, /stage/usdrender_rop1
        frame_range: [start, end] 또는 [start, end, step]. 생략하면 ROP 에 걸린 범위 그대로.
        background: True 면 별도 프로세스에서 굽고 완료를 기다리지 않는다.
        output: 출력 경로를 덮어쓴다. 원문 그대로 걸린다($HIP 같은 변수 사용 가능).
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    if not isinstance(node, hou.RopNode):
        raise ValueError(
            f"{path} 는 {node.type().name()} 이라 ROP 이 아닙니다. "
            f"/out 이나 /stage 의 출력 노드를 주세요."
        )
    if output:
        parm = output_parm(node)
        if parm is None:
            raise ValueError(
                f"{path} 에서 출력 경로 파라미터를 찾지 못했습니다. "
                f"set_parms 로 직접 거세요."
            )
        set_output(node, parm.name(), output)

    window: dict[str, Any]
    if frame_range:
        start = float(frame_range[0])
        end = float(frame_range[1]) if len(frame_range) > 1 else start
        step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
        window = set_range(node, start, end, step)
    else:
        trange = node.parm("trange")
        ranged = trange is not None and trange.eval() != 0
        start = node.evalParm("f1") if ranged else hou.frame()
        end = node.evalParm("f2") if ranged else hou.frame()
        step = node.evalParm("f3") if ranged else 1.0
        window = {"mode": "range" if ranged else "current_frame", "start": start, "end": end, "step": step}

    job = press(node, background, f"{path} 실행")
    return {
        "rop": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "frames": window,
        "outputs": expected_outputs(node, start, end, step or 1.0),
        "job": job,
    }
