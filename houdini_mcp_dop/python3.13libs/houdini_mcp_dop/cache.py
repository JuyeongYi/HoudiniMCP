"""시뮬 결과를 .sim 파일로 굽고, 되읽고, 상태를 보는 툴.

DOP 캐시는 SOP 캐시와 다르다. 지오메트리 한 프레임이 아니라 **시뮬 상태 전체**
(오브젝트, 필드, 컨스트레인트, 솔버 내부 상태)를 담는다. 그래서 파일 하나에서
이어서 풀 수 있다.

디스크 출력은 저장소 규칙대로 ROP 으로 한다: `/out` 의 Dynamics ROP(`dop`).
포그라운드와 백그라운드가 **같은 ROP** 을 쓰고 실행 방식만 다르다. 씬에 ROP 이
남으므로 사람이 나중에 버튼 하나로 같은 굽기를 다시 돌릴 수 있다.

실측(Houdini 22.0.368):

- Output DOP 의 `execute` 는 자기 f1/f2 를 무시하고 플레이바 범위를 굽는다(1~5 를
  넣었더니 240 프레임). 쓰지 않는다.
- Dynamics ROP 은 자기 f1/f2 를 지키고 **프레임마다 파일 하나**를 쓴다(substep=2 로
  3~7 → 5개). `$SF` 는 시뮬 프레임이라 5, 7, 9 ... 로 매겨지므로 파일 이름을
  계산해 맞히지 않고 디렉토리를 훑는다.
- 포그라운드 굽기의 프레임별 리포트는 `addRenderEventCallback` 의 PostFrame 에서
  모은다. 씬의 postframe 스크립트 파라미터는 건드리지 않는다.
- 되읽기는 File DOP(`file`)을 read 모드로 체인 끝에 둔다. File DOP 의 `mode` 는
  토큰을 받지 않는 정수 메뉴라(`set('read')` 가 TypeError) 인덱스로 건다.
"""

from __future__ import annotations

import time
from pathlib import PurePosixPath
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths, _rop
from ._common import create_in, described, require_comment, require_dopnet, set_menu
from ._state import frame_record, summarize

CACHE_NODE = "sim_cache"
"""되읽기용 File DOP 의 이름. load_sim_cache 가 이 이름으로 찾고 만든다."""


def _rop_name(net: hou.Node) -> str:
    return f"{net.name()}_sim_rop"


def _written(pattern: str) -> list[dict[str, Any]]:
    """패턴에 맞는 파일을 디스크에서 찾는다. $SF 번호를 계산해 맞히지 않는다."""
    return [{"path": f.as_posix(), "bytes": f.stat().st_size} for f in _paths.resolve_files(pattern)]


def _mode_token(node: hou.DopNode) -> str:
    """File DOP 의 mode 를 사람이 읽는 토큰으로. 순서 메뉴라 eval 은 정수다."""
    parm = node.parm("mode")
    items = parm.parmTemplate().menuItems()
    index = int(parm.eval())
    return items[index] if 0 <= index < len(items) else str(index)


def _sim_rops(net: hou.Node) -> list[hou.RopNode]:
    """이 dopnet 을 굽는 Dynamics ROP 들(/out 전체에서)."""
    found = []
    rop_type = hou.nodeType(hou.ropNodeTypeCategory(), "dop")
    for node in rop_type.instances() if rop_type else ():
        target = hou.node(node.parm("doppath").evalAsString()) if node.parm("doppath") else None
        if target is not None and target.path() == net.path():
            found.append(node)
    return found


def _bake_foreground(driver: hou.RopNode, net: hou.Node, deep: bool, speed_limit: float) -> dict[str, Any]:
    """ROP 을 앞창에서 굽고 PostFrame 마다 시뮬 상태를 기록한다."""
    records: list[dict[str, Any]] = []
    began = {"t": time.perf_counter()}

    def on_event(node: hou.RopNode, event: Any, when: float) -> None:
        if event == hou.ropRenderEventType.PreFrame:
            began["t"] = time.perf_counter()
        elif event == hou.ropRenderEventType.PostFrame:
            elapsed = time.perf_counter() - began["t"]
            frame = int(round(hou.timeToFrame(when)))
            records.append(frame_record(net, frame, elapsed, list(net.errors()), deep, speed_limit))

    original = hou.frame()
    driver.addRenderEventCallback(on_event)
    try:
        _rop.render_foreground(driver)
    finally:
        driver.removeRenderEventCallback(on_event)
        hou.setFrame(original)
    return summarize(records)


@tool()
@undoable("Write simulation cache")
def write_sim_cache(
    dopnet: str,
    directory: str,
    start: int,
    end: int,
    comment: str,
    filename: str | None = None,
    compress: bool = True,
    deep_fields: bool = False,
    speed_limit: float = 1.0e5,
    background: bool = False,
) -> dict[str, Any]:
    """시뮬을 /out 의 Dynamics ROP 으로 프레임 범위만큼 .sim 파일로 굽는다.

    ROP 은 `<dopnet 이름>_sim_rop` 으로 만들거나 다시 쓰고 씬에 남긴다. 굽기 전에
    시뮬을 초기화하므로(initsim) 메모리에 남아 있던 옛 결과가 섞이지 않는다.

    - 앞창(background=False): ROP 을 돌리며 프레임마다 쿡 시간·메모리·발산 징후를
      `test_simulation` 과 같은 모양으로 모아 돌려준다. 20분을 구운 뒤에 프레임 3에서
      터졌다는 걸 아는 일이 없어야 한다. 메인 스레드 120초 제한이 있으니 긴 범위는
      먼저 짧게 시험한다.
    - 백그라운드(background=True): 같은 ROP 을 별도 hython 프로세스에서 굽고 바로
      돌아온다. **사용자의 .hip 은 저장하지 않는다** - 지금 세션의 스냅숏(사본)을
      떠서 그 프로세스에 읽히고, 저장하지 않은 변경도 이 세션에는 그대로 남는다.
      스냅숏을 뜨려면 씬이 한 번은 저장된 경로를 가지고 있어야 하므로(디스크에
      쓴 적 없는 씬은 스냅숏이 안 된다) 한 번도 저장하지 않은 씬은 거절한다. 진행은
      잡 파일 규약으로 `job_status(job)` 가 본다. 프레임별 리포트는 없다.

    구운 캐시를 시뮬에 다시 물리려면 `load_sim_cache` 를 쓴다.

    Args:
        dopnet: DOP 네트워크 경로.
        directory: .sim 파일을 담을 디렉토리. $HIP 같은 변수를 그대로 쓴다 - ROP 에
            원문으로 걸려 씬을 옮겨도 풀린다. 없으면 ROP 이 만든다.
        start: 시작 프레임.
        end: 끝 프레임. 처음에는 start 와 가깝게 1~2 프레임으로 시험한다.
        comment: ROP 에 달 코멘트. 필수. 씬에 저장되므로 영어로.
            예: "Bake tower collapse, frames 1-120".
        filename: 파일 이름 패턴. 생략하면 "<dopnet 이름>.$SF.sim". 프레임 자리에
            $SF(시뮬 프레임)나 $F 를 넣어야 한다.
        compress: .sim 파일을 압축할지. 끄면 커지지만 읽기가 조금 빠르다.
        deep_fields: 앞창 리포트에 필드 히스토그램까지 넣을지.
        speed_limit: 앞창 리포트에서 점·강체 속도가 이 값을 넘으면 발산으로 표시한다.
        background: True 면 별도 프로세스에서 굽고 완료를 기다리지 않는다.
    """
    net = require_dopnet(dopnet)
    require_comment(comment)
    if end < start:
        raise ValueError(f"end({end}) 가 start({start}) 보다 앞섭니다. 시뮬은 앞으로만 굽습니다.")
    _paths.require_resolved(directory)

    pattern = _paths.to_parm(filename or f"{net.name()}.$SF.sim")
    if not _paths.FRAME_TOKENS.search(pattern):
        raise ValueError(
            f"filename 에 프레임 번호 자리가 없습니다: {pattern!r}. "
            f"'{net.name()}.$SF.sim' 처럼 $SF 를 넣으세요. 없으면 한 파일만 덮어씁니다."
        )
    full_pattern = str(PurePosixPath(_paths.to_parm(directory)) / pattern)

    driver, made = _rop.ensure_rop("/out", "dop", _rop_name(net), comment.strip())
    driver.parm("doppath").set(net.path())
    _rop.set_output(driver, "dopoutput", full_pattern)
    driver.parm("initsim").set(1)  # 굽기 전에 시뮬을 초기화한다. 앞선 캐시가 섞이지 않게.
    if driver.parm("compresssims") is not None:
        driver.parm("compresssims").set(1 if compress else 0)
    if driver.parm("alfprogress") is not None:
        driver.parm("alfprogress").set(1)  # 백그라운드 로그에 ALF_PROGRESS 가 찍히게.
    window = _rop.set_range(driver, float(start), float(end), 1.0)
    created = [described(driver, "Dynamics ROP that bakes the simulation to .sim files")] if made else []

    base: dict[str, Any] = {
        "dopnet": net.path(),
        "rop": driver.path(),
        "created": created,
        "directory": _paths.describe(directory),
        "pattern": full_pattern,
        "range": [start, end],
        "frames": window,
    }

    if background:
        job = _rop.launch(
            driver, f"{net.path()} 시뮬 캐시", "sim",
            (float(start), float(end), 1.0), [full_pattern],
        )
        return {
            **base,
            "job": job,
            "next_steps": [
                f"job_status('{job['job']}') 로 진행을 봅니다",
                f"끝나면 sim_cache_status('{net.path()}') 로 파일 수를, "
                f"load_sim_cache('{net.path()}', ...) 로 되읽기를 겁니다",
            ],
        }

    report = _bake_foreground(driver, net, deep_fields, speed_limit)
    written = _written(full_pattern)
    total_bytes = sum(entry["bytes"] for entry in written)
    expected = end - start + 1
    result: dict[str, Any] = {
        **base,
        "frames_baked": len(report["frames"]),
        "files_written": len(written),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 3),
        "files": written[:5] + ([{"more": len(written) - 5}] if len(written) > 5 else []),
        "summary": report["summary"],
        "first_error_frame": report["first_error_frame"],
        "first_errors": report["first_errors"],
    }
    if len(written) < expected:
        result["warning"] = (
            f"{expected} 프레임을 구웠는데 이 패턴의 파일은 {len(written)} 개뿐입니다. "
            f"first_error_frame 과 디스크 공간을 확인하세요."
        )
    result["next_steps"] = [
        f"load_sim_cache('{net.path()}', '<comment>') 로 구운 캐시를 시뮬에 다시 물립니다",
        f"sim_cache_status('{net.path()}') 로 어떤 파일이 디스크에 있는지 봅니다",
    ]
    return result


@tool()
@undoable("Load simulation cache")
def load_sim_cache(
    dopnet: str,
    comment: str,
    pattern: str | None = None,
    enable: bool = True,
) -> dict[str, Any]:
    """구운 .sim 캐시를 시뮬에 되읽게 하거나(enable=True) 되읽기를 끈다(enable=False).

    체인 끝에 File DOP(`sim_cache`)을 두고 read 모드로 건다. 있으면 다시 쓴다.
    그러면 플레이바를 움직일 때 시뮬을 다시 풀지 않고 파일을 읽는다. 끄면 mode 를
    none 으로 돌려 다시 푼다. File DOP 의 mode 는 토큰을 받지 않는 메뉴라 이 툴이
    인덱스로 건다 - set_parms 로 'read' 를 걸면 실패한다.

    Args:
        dopnet: DOP 네트워크 경로.
        comment: File DOP 에 달 코멘트. 필수. 영어로. 예: "Read baked tower collapse".
        pattern: 읽을 파일 패턴. 생략하면 이 dopnet 의 Dynamics ROP(write_sim_cache 가
            만든 것)의 dopoutput 원문을 쓴다. 예: $HIP/sim/tower.$SF.sim.
        enable: False 면 읽기를 끄고(mode=none) 시뮬을 다시 풀게 한다.
    """
    net = require_dopnet(dopnet)
    require_comment(comment)
    node = net.node(CACHE_NODE)
    created: list[dict[str, Any]] = []

    if not enable:
        if node is None:
            raise ValueError(f"{net.path()} 에 {CACHE_NODE} File DOP 이 없어 끌 것이 없습니다.")
        set_menu(node, "mode", "none")
        node.setComment(comment.strip())
        net.parm("resimulate").pressButton()
        return {"dopnet": net.path(), "cache_node": node.path(), "mode": "none", "created": created}

    if pattern is None:
        rops = _sim_rops(net)
        if not rops:
            raise ValueError(
                f"{net.path()} 를 굽는 Dynamics ROP 이 없어 패턴을 모릅니다. write_sim_cache 로 "
                f"먼저 굽거나 pattern 에 .sim 파일 패턴을 주세요."
            )
        pattern = rops[0].parm("dopoutput").unexpandedString()
    files = _written(pattern)
    if not files:
        raise ValueError(
            f"{pattern} 에 맞는 .sim 파일이 없습니다. 백그라운드로 굽는 중이면 job_status 로 "
            f"끝났는지 보고, 아니면 sim_cache_status 로 경로를 확인하세요."
        )

    if node is None:
        output = net.displayNode()
        upstream = output.inputs() if output is not None else ()
        tail = upstream[0] if upstream and upstream[0] is not None else None
        if tail is None:
            raise ValueError(f"{net.path()} 의 출력에 입력이 없습니다. 시뮬 체인을 먼저 만드세요.")
        node = create_in(net, "file", CACHE_NODE, comment)
        node.setFirstInput(tail)
        output.setInput(0, node)
        created.append(described(node, "Reads the baked .sim files instead of solving"))
        net.layoutChildren()
    else:
        node.setComment(comment.strip())
    node.parm("file").set(_paths.to_parm(pattern))
    set_menu(node, "mode", "read")
    net.parm("resimulate").pressButton()
    return {
        "dopnet": net.path(),
        "cache_node": node.path(),
        "mode": _mode_token(node),
        "pattern": _paths.to_parm(pattern),
        "files_on_disk": len(files),
        "created": created,
        "next_steps": [
            f"step_simulation('{net.path()}', 3) 로 캐시에서 읽히는지 봅니다 — 쿡 시간이 짧아야 합니다",
            f"다시 풀려면 load_sim_cache('{net.path()}', '<comment>', enable=False)",
        ],
    }


@tool()
def sim_cache_status(dopnet: str, start: int | None = None, end: int | None = None) -> dict[str, Any]:
    """이 시뮬의 캐시 상태 — 메모리 캐시, Dynamics ROP 출력, File DOP 의 .sim 파일.

    - **메모리 캐시**: dopnet 의 cacheenabled / cachemaxsize / cachetodisk 와 지금
      쓰는 바이트. 상한에 닿으면 앞 프레임부터 버려진다.
    - **디스크 캐시**: 이 dopnet 을 굽는 /out 의 Dynamics ROP 과 dopnet 안 File DOP 이
      가리키는 패턴에서 프레임 변수를 와일드카드로 바꿔 디렉토리를 훑는다. `$SF` 가
      시뮬 프레임이라 파일 이름을 계산해 맞히지 않는다(실측).

    Args:
        dopnet: DOP 네트워크 경로.
        start: 확인할 시작 프레임. 생략하면 플레이바 시작.
        end: 확인할 끝 프레임. 생략하면 플레이바 끝.
    """
    net = require_dopnet(dopnet)
    playbar = [int(v) for v in hou.playbar.frameRange()]
    first = playbar[0] if start is None else start
    last = playbar[1] if end is None else end
    if last < first:
        raise ValueError(f"end({last}) 가 start({first}) 보다 앞섭니다.")

    memory: dict[str, Any] = {
        "enabled": bool(net.evalParm("cacheenabled")),
        "max_size_mb": int(net.evalParm("cachemaxsize")),
        "to_disk": bool(net.evalParm("cachetodisk")),
        "compressed": bool(net.evalParm("compresssims")),
        "cache_substeps": bool(net.evalParm("cachesubsteps")),
        "used_bytes": int(net.simulation().memoryUsage()),
    }
    memory["used_mb"] = round(memory["used_bytes"] / (1024 * 1024), 3)
    memory["fraction_of_limit"] = (
        round(memory["used_mb"] / memory["max_size_mb"], 4) if memory["max_size_mb"] else None
    )

    expected = last - first + 1
    disk = []
    sources: list[tuple[hou.Node, str, str | None]] = [
        (rop, rop.parm("dopoutput").unexpandedString(), None) for rop in _sim_rops(net)
    ]
    sources += [
        (node, node.parm("file").unexpandedString(), _mode_token(node))
        for node in net.children()
        if isinstance(node, hou.DopNode) and node.type().name() == "file"
    ]
    for node, pattern, mode in sources:
        files = _written(pattern)
        total = sum(entry["bytes"] for entry in files)
        entry: dict[str, Any] = {
            "node": node.path(),
            "type": node.type().name(),
            "comment": node.comment(),
            "pattern": pattern,
            "files_on_disk": len(files),
            "expected_for_range": expected,
            "total_bytes": total,
            "total_mb": round(total / (1024 * 1024), 3),
            "sample": [f["path"] for f in files[:3]],
        }
        if mode is not None:
            entry["mode"] = mode
        if isinstance(node, hou.RopNode) and node.parm("f1") is not None:
            entry["rop_range"] = [node.evalParm("f1"), node.evalParm("f2")]
        if len(files) != expected:
            entry["note"] = (
                f"확인한 범위({first}~{last})는 {expected} 프레임인데 파일은 {len(files)} 개입니다. "
                f"다른 범위를 구웠거나, 아직 굽는 중이거나(job_status), File DOP 이 서브스텝마다 쓴 것입니다."
            )
        disk.append(entry)

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "checked_range": [first, last],
        "memory_cache": memory,
        "disk_caches": disk,
    }
    if not disk:
        result["hint"] = f"{net.path()} 에는 디스크 캐시가 없습니다. write_sim_cache 로 구우면 생깁니다."
    return result
