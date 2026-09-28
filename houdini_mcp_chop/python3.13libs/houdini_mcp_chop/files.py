"""채널을 Houdini 포맷 파일로 주고받는다. 자체 JSON 포맷을 만들지 않는다.

**두 포맷은 서로 다른 경로다.** 실측으로 확인했고 교차는 통하지 않는다.

    .clip .bclip .bclip.sc   CHOP 클립.  hou.ChopNode.saveClip / hou.Clip
    .chan .bchan             파라미터 채널. hscript chwrite / chread

`chopnode.saveClip("x.chan")` 은 실패하고, `chwrite ... x.clip` 은
"Unrecognized channel extension" 을 낸다. File CHOP 은 넷 다 읽는다 — 다만
`.chan`/`.bchan` 에는 채널 이름이 없어 `chan0`, `chan1`... 로 붙는다.

`.chan` 은 컬럼 텍스트라 Maya 나 Nuke 가 읽는다. 다른 DCC 와 주고받을 때 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import hou

from houdini_mcp import tool, undoable

from . import _common as c
from . import _paths as paths

CLIP_SUFFIXES = (".clip", ".bclip", ".bclip.sc")
"""CHOP 클립 포맷. saveClip 이 확장자로 포맷을 정한다."""

CHAN_SUFFIXES = (".chan", ".bchan")
"""파라미터 채널 포맷. hscript chwrite/chread 만 다룬다."""


def _suffix_of(path: Path) -> str:
    """`.bclip.sc` 처럼 두 겹인 확장자까지 알아본다."""
    name = path.name.lower()
    for suffix in CLIP_SUFFIXES + CHAN_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return path.suffix.lower()


def _hscript_path(path: Path) -> str:
    """hscript 인자로 넣을 경로. 큰따옴표로 감싸면 공백이 든 경로도 통한다(실측).

    Houdini 는 어느 플랫폼에서든 슬래시 경로를 받는다. hscript 는 역슬래시를
    이스케이프로 읽으므로 여기서만 바꿔 넣는다.
    """
    text = path.as_posix()
    if '"' in text:
        raise ValueError(
            f'경로에 큰따옴표가 들어 있어 hscript 로 넘길 수 없습니다: {text}'
        )
    return f'"{text}"'


def _run_hscript(command: str, what: str) -> str:
    out, err = hou.hscript(command)
    if err.strip():
        raise ValueError(f"{what} 에 실패했습니다: {err.strip()}")
    return out.strip()


@tool()
@undoable("Export channels to file")
def export_channels(
    path: str,
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
    step: float = 1.0,
) -> dict[str, Any]:
    """CHOP 출력을 클립 파일로 쓴다. 채널 이름이 보존된다.

    `/out` 의 channel ROP(`rop_channel_<노드 이름>`)를 만들거나 재사용해서
    굽는다 — 디스크로 나가는 결과물은 ROP으로 만든다는 규칙을 따른다. 같은
    소스를 다시 내보내면 같은 ROP을 다시 쓴다.

    확장자가 포맷을 정한다. `.clip` 은 텍스트, `.bclip` 은 바이너리,
    `.bclip.sc` 는 Blosc 압축이다. **`.chan` 은 여기 쓸 수 없다** — 그것은
    파라미터 채널 포맷이라 export_parm_channels 를 쓴다.

    샘플을 모델에게 전부 보내는 대신 파일로 내보내고 경로만 받을 때 쓴다.

    start_frame/end_frame/step 을 주면 ROP의 f1/f2/f3에 걸어 이 ROP이 어떤
    구간을 의도했는지 씬에 남긴다(나중에 같은 ROP 버튼으로 재현할 수 있다).
    **실측 주의**: channel ROP은 `saveClip`과 똑같이 이 범위로 내용을 자르지
    않는다 — CHOP이 평가한 전체 트랙을 그대로 쓴다(Houdini 22.0.368 실측).
    구간을 실제로 잘라 내보내려면 여전히 apply_chop_filter로 `shift`나 trim
    CHOP을 앞에 달아 소스 자체를 좁힌 뒤 그 노드를 줘야 한다.

    Args:
        path: CHOP 경로.
        file_path: 쓸 파일 경로. .clip / .bclip / .bclip.sc. $HIP 같은 변수를 그대로 쓴다.
        start_frame: ROP에 기록해 둘 구간 시작 프레임. 생략하면 현재 프레임만 누른다.
        end_frame: 구간 끝 프레임(포함). 생략하면 start_frame 과 같다.
        step: 구간을 누를 때의 프레임 간격. 기본 1.
    """
    node = c.require_chop(path)
    paths.require_resolved(file_path)
    target = paths.to_path(file_path)
    suffix = _suffix_of(target)
    if suffix not in CLIP_SUFFIXES:
        extra = (
            " .chan/.bchan 은 파라미터 채널 포맷입니다 — export_parm_channels 를 쓰세요."
            if suffix in CHAN_SUFFIXES
            else ""
        )
        raise ValueError(
            f"클립 확장자는 {', '.join(CLIP_SUFFIXES)} 중 하나여야 합니다: "
            f"{target.name}.{extra}"
        )

    rop_name = f"rop_channel_{node.name()}"
    rop = c.ensure_rop(
        "/out", "channel", rop_name, f"Exports {node.path()} to a CHOP clip file."
    )
    rop.parm("choppath").set(node.path())
    paths.ensure_parent(target)
    rop.parm("chopoutput").set(paths.to_parm(file_path))
    mkpath = rop.parm("mkpath")
    if mkpath is not None:
        mkpath.set(1)
    window = c.set_range(rop, start_frame, end_frame, step)

    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{rop.path()} 실행이 실패했습니다: {exc} "
            f"디렉토리 권한과 CHOP 이 실제로 채널을 내는지 확인하세요."
        ) from exc

    tracks = c.cooked_tracks(node)
    return {
        "path": node.path(),
        "rop": rop.path(),
        "frames": window,
        "file": paths.describe(file_path),
        "format": suffix,
        "bytes": target.stat().st_size if target.exists() else 0,
        "channels": [track.name() for track in tracks],
        "samples": tracks[0].numSamples() if tracks else 0,
        "sample_rate": float(node.sampleRate()),
    }


@tool()
@undoable("Import channel file")
def import_channels(
    parent: str, file_path: str, comment: str, name: str | None = None
) -> dict[str, Any]:
    """채널 파일을 File CHOP 으로 읽어 들이고, 실제로 무엇이 들어왔는지 돌려준다.

    `.clip` / `.bclip` / `.chan` / `.bchan` 을 전부 읽는다. `.chan`/`.bchan`
    은 파일에 채널 이름이 없어 `chan0`, `chan1`... 로 붙는다 — 이름이 필요하면
    rename CHOP 을 뒤에 단다.

    Args:
        parent: CHOP 네트워크 경로.
        file_path: 읽을 파일 경로. $HIP 같은 변수를 그대로 쓴다 - File CHOP 에 원문으로 걸린다.
        comment: 이 채널이 무엇인지. 영어로 적는다.
        name: 노드 이름. 생략하면 Houdini 가 정한다.
    """
    try:
        source = paths.require_file(file_path)
    except ValueError as exc:
        raise ValueError(
            f"{exc} export_channels 나 export_parm_channels 로 먼저 쓰거나 경로를 확인하세요."
        ) from exc

    net = c.require_chop_parent(parent)
    # 파라미터에는 원문을 건다. 씬을 옮겨도 `$HIP` 이 풀린다.
    node = c.build(net, "file", comment, name, {"file": paths.to_parm(file_path)})
    report = c.node_report(node)
    report["file"] = paths.describe(file_path)
    report["format"] = _suffix_of(source)
    if report["format"] in CHAN_SUFFIXES:
        report["hint"] = (
            ".chan/.bchan 에는 채널 이름이 없어 chan0, chan1... 로 붙습니다. "
            "이름이 필요하면 rename CHOP 을 뒤에 다세요."
        )
    return report


@tool()
def export_parm_channels(
    parms: Sequence[str],
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
) -> dict[str, Any]:
    """파라미터 애니메이션을 `.chan` / `.bchan` 으로 쓴다. 다른 DCC 가 읽는다.

    `.chan` 은 프레임마다 한 줄, 채널마다 한 컬럼인 raw 텍스트다. Maya 와
    Nuke 가 이 포맷을 읽으므로 밖으로 내보낼 때 쓴다. CHOP 클립(`.clip`)은
    Houdini 끼리만 통한다.

    컬럼 순서는 준 파라미터 순서 그대로다. 읽을 때 같은 순서로 줘야 한다.

    **ROP 규칙의 예외다.** export_channels 가 쓰는 channel ROP(`chopoutput`
    파라미터)은 .chan/.bchan 을 못 쓴다(실측) — hscript `chwrite` 로 직접
    쓴다. `docs/design/decisions.md` 의 ROP 예외 3종 중 하나다.

    Args:
        parms: 내보낼 파라미터 경로들. 예: ["/obj/cam/tx", "/obj/cam/ty"]
        file_path: 쓸 파일 경로. .chan 또는 .bchan. $HIP 같은 변수를 그대로 쓴다.
        start_frame: 시작 프레임. 생략하면 씬의 전역 시작.
        end_frame: 끝 프레임(포함). 생략하면 씬의 전역 끝.
    """
    if not parms:
        raise ValueError(
            "parms 가 비어 있습니다. 내보낼 파라미터 경로를 주세요. "
            "list_animated_parms 가 어느 파라미터에 애니메이션이 있는지 알려 줍니다."
        )

    paths.require_resolved(file_path)
    target = paths.to_path(file_path)
    if _suffix_of(target) not in CHAN_SUFFIXES:
        raise ValueError(
            f"파라미터 채널 확장자는 {', '.join(CHAN_SUFFIXES)} 중 하나여야 합니다: "
            f"{target.name}. CHOP 출력을 쓰려는 것이면 export_channels 를 쓰세요."
        )

    resolved = [c.resolve_parm(ref) for ref in parms]
    paths.ensure_parent(target)

    playback = hou.playbar.frameRange()
    first = float(playback[0]) if start_frame is None else float(start_frame)
    last = float(playback[1]) if end_frame is None else float(end_frame)
    columns = " ".join(parm.path() for parm in resolved)
    message = _run_hscript(
        f"chwrite -f {first} {last} {columns} {_hscript_path(target)}",
        f"{target} 에 채널 쓰기",
    )

    return {
        "file": paths.describe(file_path),
        "format": _suffix_of(target),
        "bytes": target.stat().st_size if target.exists() else 0,
        "columns": [parm.path() for parm in resolved],
        "frame_range": [first, last],
        "message": message,
        "hint": "읽을 때 import_parm_channels 에 같은 순서로 파라미터를 주세요.",
    }


@tool()
@undoable("Import parameter channels")
def import_parm_channels(
    parms: Sequence[str],
    file_path: str,
    start_frame: float | None = None,
    end_frame: float | None = None,
) -> dict[str, Any]:
    """`.chan` / `.bchan` 을 파라미터 키프레임으로 읽어 넣는다.

    export_parm_channels 의 반대다. 컬럼 순서대로 파라미터에 들어가므로
    **쓸 때와 같은 순서**로 줘야 한다.

    읽은 뒤 각 파라미터의 키 개수와 현재 값을 돌려주므로 실제로 들어왔는지
    바로 알 수 있다.

    Args:
        parms: 받을 파라미터 경로들. 컬럼 순서와 같아야 한다.
        file_path: 읽을 파일 경로. .chan 또는 .bchan. $HIP 같은 변수를 그대로 쓴다.
        start_frame: 넣을 구간 시작 프레임. 생략하면 씬의 전역 시작.
        end_frame: 끝 프레임(포함). 생략하면 씬의 전역 끝.
    """
    source = paths.require_file(file_path)
    if _suffix_of(source) not in CHAN_SUFFIXES:
        raise ValueError(
            f"이 툴은 {', '.join(CHAN_SUFFIXES)} 만 읽습니다: {source.name}. "
            f"클립 파일은 import_channels 로 File CHOP 에 읽으세요."
        )
    if not parms:
        raise ValueError("parms 가 비어 있습니다. 받을 파라미터 경로를 주세요.")

    resolved = [c.resolve_parm(ref) for ref in parms]
    playback = hou.playbar.frameRange()
    first = float(playback[0]) if start_frame is None else float(start_frame)
    last = float(playback[1]) if end_frame is None else float(end_frame)
    columns = " ".join(parm.path() for parm in resolved)
    message = _run_hscript(
        f"chread -f {first} {last} {columns} {_hscript_path(source)}",
        f"{source} 에서 채널 읽기",
    )

    loaded = [
        {
            "parm": parm.path(),
            "keyframes": len(parm.keyframes()),
            "value_at_start": parm.evalAtFrame(first),
            "value_at_end": parm.evalAtFrame(last),
        }
        for parm in resolved
    ]
    empty = [entry["parm"] for entry in loaded if entry["keyframes"] == 0]
    return {
        "file": paths.describe(file_path),
        "format": _suffix_of(source),
        "frame_range": [first, last],
        "count": len(loaded),
        "loaded": loaded,
        "message": message,
        "empty_parms": empty,
        "hint": (
            "키가 들어가지 않은 파라미터가 있습니다. 파일의 컬럼 수와 준 "
            "파라미터 수가 맞는지 확인하세요."
            if empty
            else None
        ),
    }
