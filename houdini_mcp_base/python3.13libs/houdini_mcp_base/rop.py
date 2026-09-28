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
- 백그라운드 프로세스는 **디스크의 씬**을 읽는다. 사용자의 씬 파일을 덮어쓰지
  않도록 `hou.hipFile.saveAsBackup()` 으로 스냅샷을 떠서 잡 디렉토리로 옮기고,
  백그라운드 쪽에서 `hou.hipFile.setName(원래 경로)` 로 `$HIP` 을 되돌린다
  (실측: saveAsBackup 은 현재 이름과 "저장 안 됨" 표시를 건드리지 않고, setName
  뒤에는 `$HIP` 이 원래 디렉토리로 풀린다).
- 백그라운드로 띄운 작업은 잡 파일(`<tempdir>/houdini_mcp_jobs/<job>.json`)로 남긴다.
  `job_status` 가 이것을 읽어 진행률·종료 여부·로그 끝을 준다. 규약은 팩끼리
  공유하는 약속이라 다른 팩도 같은 모양으로 쓴다.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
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


SPAWN_SCRIPT = """import json
import sys

import hou

config = json.loads(open(sys.argv[1], encoding="utf-8").read())
hou.hipFile.load(config["snapshot"], suppress_save_prompt=True, ignore_load_warnings=True)
# 스냅샷은 잡 디렉토리에 있다. 원래 이름으로 되돌려야 $HIP 이 사용자의 디렉토리로 풀린다.
hou.hipFile.setName(config["scene"])
node = hou.node(config["rop"])
if node is None:
    raise SystemExit("no such node: " + config["rop"])
if config.get("button"):
    node.parm(config["button"]).pressButton()
else:
    kwargs = {"verbose": True, "ignore_inputs": bool(config.get("ignore_inputs"))}
    if config.get("frames"):
        kwargs["frame_range"] = tuple(config["frames"])
    node.render(**kwargs)
print("done", config["rop"])
"""
"""백그라운드 프로세스가 도는 스크립트. hython 은 `-c` 대신 파일을 받는 편이
따옴표 문제에서 자유롭다. 인자는 JSON 설정 파일 하나다."""

JOB_DIR_NAME = "houdini_mcp_jobs"
"""잡 파일을 모으는 디렉토리 이름. 팩끼리 공유하는 규약이다(`tempfile.gettempdir()` 아래)."""

PROGRESS_REGEX = r"\((\d+) of (\d+)\)"
"""`node.render(verbose=True)` 가 찍는 "(3 of 24)" 에서 진행률을 뽑는 식."""

RUNNING: dict[str, subprocess.Popen] = {}
"""이 세션에서 띄운 프로세스. job_status 가 종료 코드를 읽는다(다른 세션 것은 pid 로만 본다)."""


def job_dir() -> Path:
    directory = Path(tempfile.gettempdir()) / JOB_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_job(record: dict[str, Any]) -> Path:
    """잡 파일을 쓴다. job_status 가 읽는 규약 그대로."""
    target = job_dir() / f"{record['job']}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def snapshot_scene(work: Path) -> tuple[str, Path]:
    """현재 씬을 사용자의 파일을 건드리지 않고 스냅샷으로 뜬다. (원래 경로, 스냅샷).

    saveAsBackup 은 `$HIP/backup/<이름>_bakN.hip` 에 쓴다. 잡 디렉토리로 옮기고,
    이 호출이 backup 디렉토리를 새로 만들었으면 빈 디렉토리도 지운다(GUI 실측:
    지우지 않으면 빈 `$HIP/backup` 이 남는다).
    """
    scene = hou.hipFile.path()
    backup_dir = Path(hou.text.expandString("$HIP")) / "backup"
    existed = backup_dir.exists()
    backup = Path(hou.hipFile.saveAsBackup())
    snapshot = work / f"snapshot{backup.suffix or '.hip'}"
    shutil.move(str(backup), str(snapshot))
    if not existed and backup.parent == backup_dir:
        try:
            backup.parent.rmdir()
        except OSError:
            pass  # 비어 있지 않으면 남긴다.
    return scene, snapshot


def launch(
    rop: hou.Node,
    action: str,
    frames: tuple[float, float, float] | None = None,
    *,
    ignore_inputs: bool = False,
    button: str | None = None,
    pack: str = "houdini_mcp_base",
    kind: str = "rop",
    expected: list[str] | None = None,
) -> dict[str, Any]:
    """현재 씬의 스냅샷을 떠서 hython 으로 ROP 을 굽는 프로세스를 띄운다.

    사용자의 씬 파일은 덮어쓰지 않는다(스냅샷은 잡 디렉토리에 둔다). 완료를
    기다리지 않는다. 잡 파일을 남기므로 `job_status(job)` 로 진행과 결과를 본다.
    button 을 주면 render() 대신 그 버튼을 누른다(File Cache SOP 의 execute).
    """
    require_saved_scene(action)
    hython = paths.require_hfs_bin("hython")
    job_id = f"{pack}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_rop_"))
    scene, snapshot = snapshot_scene(work)
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    config = work / "job_config.json"
    config.write_text(json.dumps({
        "snapshot": snapshot.as_posix(),
        "scene": scene,
        "rop": rop.path(),
        "frames": list(frames) if frames is not None else None,
        "ignore_inputs": ignore_inputs,
        "button": button,
    }), encoding="utf-8")
    log = work / "rop.log"
    command = [str(hython), str(script), str(config)]
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(work),
            # Windows 에서 콘솔 창이 뜨지 않게 한다. 다른 플랫폼에는 없는 플래그다.
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            # POSIX 에서는 새 세션(프로세스 그룹 리더)으로 띄워 cancel_job 이 자식까지
            # killpg 로 끊을 수 있게 한다. Windows 는 taskkill /T 가 트리를 끊는다.
            start_new_session=sys.platform != "win32",
        )
    except OSError as exc:
        raise ValueError(f"{hython} 을 띄우지 못했습니다: {exc}") from exc
    finally:
        # 자식이 핸들을 물려받았으므로 여기서는 닫는다. 안 닫으면 세션 내내 새어 나간다.
        handle.close()
    RUNNING[job_id] = process
    record = {
        "job": job_id,
        "pack": pack,
        "kind": kind,
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected or [],
        "frame_range": list(frames) if frames is not None else None,
        "started": datetime.now().isoformat(timespec="seconds"),
        "started_epoch": time.time(),
        "progress_regex": PROGRESS_REGEX,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
    }
    write_job(record)
    return {
        "started": True,
        "background": True,
        "job": job_id,
        "pid": process.pid,
        "scene": scene,
        "log": log.as_posix(),
        "note": (
            "별도 hython 프로세스에서 굽습니다. 이 호출은 완료를 기다리지 않습니다. "
            "사용자의 씬 파일은 덮어쓰지 않고 스냅샷으로 넘겼습니다. "
            f"job_status(job={job_id!r}) 로 진행률·종료 여부·출력 파일을 보세요."
        ),
    }


OUTPUT_PARMS = (
    "picture",
    "outputimage",
    "vm_picture",
    "sopoutput",
    "dopoutput",
    "copoutput",
    "lopoutput",
    "chopoutput",
    "filename",
    "sopoutput1",
    "vm_uvoutputpicture1",
)
"""ROP 타입마다 출력 경로 파라미터 이름이 다르다(실측: karma/opengl=picture,
Mantra=vm_picture, usdrender=outputimage(+lopoutput), geometry/filmboxfbx=sopoutput,
alembic=filename, dop=dopoutput, comp=copoutput, usd=lopoutput, channel=chopoutput,
baketexture=vm_uvoutputpicture1). 출력을 덮어쓸 때는 있는 것 중 앞의 것을, 결과를
찾을 때는 **값이 있는** 앞의 것을 쓴다 - usdrender 의 lopoutput 은 내부 임시 USD 다.

타입마다 툴을 따로 두지 않는 이유다. 누르는 방법은 같고 이 이름만 다르다.
deps 모듈의 "출력 경로" 판정도 이 목록을 쓴다.
"""

MAX_LISTED_OUTPUTS = 20


def output_parm(rop: hou.RopNode) -> hou.Parm | None:
    """출력 경로를 덮어쓸 파라미터. 있는 것 중 앞의 것."""
    for name in OUTPUT_PARMS:
        parm = rop.parm(name)
        if parm is not None:
            return parm
    return None


def _written_parm(rop: hou.RopNode) -> hou.Parm | None:
    """실제 결과가 나가는 파라미터. 값이 비어 있지 않은 앞의 것."""
    for name in OUTPUT_PARMS:
        parm = rop.parm(name)
        if parm is None:
            continue
        try:
            if parm.evalAsString().strip():
                return parm
        except hou.OperationFailed:
            continue
    return output_parm(rop)


def expected_outputs(rop: hou.RopNode, start: float, end: float, step: float) -> list[str]:
    """프레임마다 출력 경로를 풀어 본다. 같은 경로면 한 번만 담는다."""
    parm = _written_parm(rop)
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


MAX_INSPECTED = 4
"""열어서 내용을 볼 출력 파일 수. 시퀀스 전체를 읽으면 응답이 무거워진다."""

IMAGE_EXTENSIONS = frozenset({".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pic", ".rat", ".hdr", ".tga"})
GEOMETRY_SUFFIXES = (".bgeo.sc", ".bgeo.gz", ".bgeo", ".geo", ".obj", ".ply", ".abc")


def _frame_window(node: hou.RopNode, frame_range: list[float] | None) -> tuple[dict[str, Any], float, float, float]:
    """실행할 프레임 범위. 범위 없이 식($FSTART/$FEND)이 걸린 전체 범위는 거절한다."""
    if frame_range:
        if len(frame_range) not in (1, 2, 3):
            raise ValueError(f"frame_range 는 [start], [start, end], [start, end, step] 중 하나입니다: {frame_range}")
        start = float(frame_range[0])
        end = float(frame_range[1]) if len(frame_range) > 1 else start
        step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
        return set_range(node, start, end, step), start, end, step

    trange = node.parm("trange")
    ranged = trange is not None and trange.eval() != 0
    if not ranged:
        frame = hou.frame()
        return {"mode": "current_frame", "start": frame, "end": frame, "step": 1.0}, frame, frame, 1.0

    driven = []
    for name in ("f1", "f2"):
        parm = node.parm(name)
        if parm is None:
            continue
        try:
            driven.append(f"{name}={parm.expression()}")
        except hou.OperationFailed:
            continue
    if driven:
        raise ValueError(
            f"{node.path()} 의 프레임 범위가 식({', '.join(driven)})으로 씬 전체 범위를 따릅니다. "
            f"긴 범위를 앞창에서 돌리면 Houdini 가 오래 멈춥니다. frame_range 를 주세요 - "
            f"먼저 1~2 프레임으로 시험하고(예: frame_range=[1, 2]), 맞으면 전체 범위를 "
            f"background=True 로 돌리세요."
        )
    start, end = node.evalParm("f1"), node.evalParm("f2")
    step = node.evalParm("f3") if node.parm("f3") is not None else 1.0
    return {"mode": "range", "start": start, "end": end, "step": step}, start, end, step or 1.0


def _is_geometry(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(suffix) for suffix in GEOMETRY_SUFFIXES)


def _inspect_image(path: Path) -> dict[str, Any]:
    import OpenImageIO as oiio

    buf = oiio.ImageBuf(str(path))
    if buf.has_error:
        return {"unreadable": buf.geterror()[:300]}
    spec = buf.spec()
    stats = oiio.ImageBufAlgo.computePixelStats(buf)
    channels = list(spec.channelnames)
    return {
        "resolution": [spec.width, spec.height],
        "channels": channels[:16],
        "channel_count": len(channels),
        "format": str(spec.format),
        "min": [round(float(v), 6) for v in stats.min[:4]],
        "max": [round(float(v), 6) for v in stats.max[:4]],
        "mean": [round(float(v), 6) for v in stats.avg[:4]],
        "nan": int(sum(stats.nancount)),
        "inf": int(sum(stats.infcount)),
        "blank": all(float(v) == 0.0 for v in stats.max[: min(3, len(channels))]),
    }


def _inspect_geometry(path: Path) -> dict[str, Any]:
    geo = hou.Geometry()
    try:
        geo.loadFromFile(str(path))
    except hou.OperationFailed as exc:
        return {"unreadable": str(exc)[:300]}
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "point_attribs": [a.name() for a in geo.pointAttribs()][:30],
    }


def inspect_files(outputs: list[str], inspect: bool) -> list[dict[str, Any]]:
    """출력 파일이 생겼는지 보고, 원하면 열어서 내용을 요약한다(검증용 재독)."""
    report: list[dict[str, Any]] = []
    inspected = 0
    for raw in outputs:
        target = Path(raw)
        entry: dict[str, Any] = {"file": target.as_posix(), "exists": target.is_file()}
        if not entry["exists"]:
            entry["note"] = "이 경로에 파일이 만들어지지 않았습니다."
            report.append(entry)
            continue
        entry["bytes"] = target.stat().st_size
        if inspect and inspected < MAX_INSPECTED:
            try:
                if target.suffix.lower() in IMAGE_EXTENSIONS:
                    entry["image"] = _inspect_image(target)
                    inspected += 1
                elif _is_geometry(target):
                    entry["geometry"] = _inspect_geometry(target)
                    inspected += 1
            except Exception as exc:  # noqa: BLE001 - 요약이 실패해도 파일이 있다는 사실은 준다
                entry["inspect_failed"] = str(exc)[:200]
        report.append(entry)
    return report


@tool()
@undoable("Run ROP")
def run_rop(
    path: str,
    frame_range: list[float] | None = None,
    background: bool = False,
    output: str | None = None,
    inspect_outputs: bool = True,
    ignore_inputs: bool = False,
) -> dict[str, Any]:
    """ROP 을 실행하고, 나온 파일을 열어 확인한다. 타입을 가리지 않는다 - 캐시·렌더·익스포트.

    ROP 마다 전용 툴을 두지 않는다. 누르는 방법은 같고 출력 경로 파라미터 이름만
    다르므로(`sopoutput`, `picture`, `vm_picture`, `outputimage` ...) 여기서 고른다.
    노드를 만들고 파라미터를 거는 것은 `create_node` / `set_parms` 가 한다.
    디스크로 나가는 결과물은 run_python 이 아니라 이 툴(또는 write_cache)로 만든다.

    **프레임 범위**: ROP 의 f1/f2 에는 기본으로 $FSTART/$FEND 식이 걸려 있다. 범위를
    주지 않았는데 식이 걸린 전체 범위 모드면 거절하고 범위를 달라고 한다 - 먼저 1~2
    프레임으로 시험하고, 맞으면 전체를 background 로 돌린다.

    **백그라운드**: `background=True` 면 씬 스냅샷을 hython 프로세스에 넘기고 바로
    돌아온다. 긴 시퀀스를 앞창에서 돌리면 메인 스레드 120초 제한에 걸리기 때문이다.
    사용자의 씬 파일은 덮어쓰지 않는다. 한 번도 저장하지 않은 씬은 거절한다
    (save_scene 으로 먼저 저장). 진행과 결과는 `job_status(job)` 로 본다.
    ROP 자체의 `Render in Background` 버튼은 쓰지 않는다 - 눌러도 아무 일도
    하지 않는다(22.0.368 실측).
    끊으려면 `cancel_job(job)`.

    **Karma 렌더**(usdrender ROP, .usd 파일 직접 렌더)는 houdini_mcp_render 의
    `start_render` 를 쓴다 - 사전 검증(validate_render), samples_percent 로 빠른 시험
    렌더, husk 진행률을 더 한다. 이 툴은 타입을 가리지 않는 범용 실행기다.

    끝나면(포그라운드) 출력 파일이 생겼는지 보고, 이미지는 해상도·채널·픽셀 통계를,
    지오메트리는 점·프림 수를 준다(처음 4개). 까만 이미지는 `blank` 로 드러난다.

    Args:
        path: ROP 노드 경로. 예: /out/wall_geo_rop, /stage/usdrender_rop1
        frame_range: [start, end] 또는 [start, end, step]. 생략하면 ROP 에 걸린 범위.
            ROP 의 f1/f2 파라미터에도 그대로 남아 사람이 같은 범위로 다시 돌릴 수 있다.
        background: True 면 별도 프로세스에서 굽고 완료를 기다리지 않는다.
        output: 출력 경로를 덮어쓴다. 원문 그대로 걸린다($HIP, $F4 같은 변수 사용 가능).
        inspect_outputs: 끝난 뒤 출력 파일을 열어 내용을 요약한다.
        ignore_inputs: True 면 이 ROP 만 돌리고 입력에 이어진 ROP 은 건너뛴다.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}. find_nodes(pattern='**', root='/out') 로 ROP 을 찾으세요.")
    if not isinstance(node, hou.RopNode):
        raise ValueError(
            f"{path} 는 {node.type().name()} 이라 ROP 이 아닙니다. "
            f"/out 이나 /stage 의 출력 노드를 주세요. SOP 을 디스크에 구우려면 write_cache 를 쓰세요."
        )
    if output:
        parm = output_parm(node)
        if parm is None:
            raise ValueError(
                f"{path} 에서 출력 경로 파라미터를 찾지 못했습니다({', '.join(OUTPUT_PARMS)} 중 없음). "
                f"list_parms(path={path!r}, search='output') 로 이름을 찾아 set_parms 로 거세요."
            )
        set_output(node, parm.name(), output)

    window, start, end, step = _frame_window(node, frame_range)
    expected = expected_outputs(node, start, end, step or 1.0)
    result: dict[str, Any] = {
        "rop": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "frames": window,
    }

    if background:
        frames = (start, end, step) if window["mode"] == "range" else None
        result["job"] = launch(
            node, f"{path} 실행", frames, ignore_inputs=ignore_inputs, expected=expected
        )
        result["expected_outputs"] = expected
        return result

    kwargs: dict[str, Any] = {"verbose": False, "ignore_inputs": ignore_inputs}
    if window["mode"] == "range":
        kwargs["frame_range"] = (start, end, step)
    started = time.time()
    try:
        node.render(**kwargs)
    except hou.OperationFailed as exc:
        result["render_failed"] = str(exc).splitlines()[0][:400]
    result["seconds"] = round(time.time() - started, 2)
    errors = [e.strip()[:600] for e in node.errors() if e.strip()][:5]
    warnings = [w.strip()[:600] for w in node.warnings() if w.strip()][:5]
    if errors:
        result["errors"] = errors
    if warnings:
        result["warnings"] = warnings
    result["outputs"] = inspect_files(expected, inspect_outputs)
    if not expected:
        result["next"] = (
            "출력 파라미터를 찾지 못했습니다. list_parms(search='output') 로 이 ROP 의 출력 "
            "경로 파라미터를 확인하세요."
        )
    elif not any(entry["exists"] for entry in result["outputs"]):
        result["warning"] = "출력 파일이 하나도 생기지 않았습니다. errors 와 입력 노드의 node_errors 를 보세요."
    return result
