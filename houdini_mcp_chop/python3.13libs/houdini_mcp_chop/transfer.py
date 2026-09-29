"""Move data between CHOPs and parameters: bake to keyframes, export flag, import from parameters.

세 경로가 있고, 셋 다 필요하다.

1. **키프레임으로 굽기** (`export_to_keyframes`) — 트랙 샘플을 읽어 파라미터에
   키로 박는다. CHOP 과 끊어진 사본이라 CHOP 을 지워도 애니메이션이 남는다.
2. **익스포트 플래그** (`set_chop_export`) — CHOP 이 파라미터를 계속 몬다.
   살아 있는 연결이라 CHOP 을 고치면 바로 반영된다.
3. **파라미터 끌어오기** (`import_from_parms`) — 이미 애니메이션된 파라미터를
   CHOP 채널로 가져온다. 여기서부터 필터를 걸고 분석한다.

채널 이름을 손으로 `name<i>` 에 써 넣으면 값이 전부 0 으로 나온다(실측).
`hou.Parm.appendClip` 이 올바른 경로이고, SideFX 자신의 choptoolutils 도
그것을 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _common as c

VERIFY_SAMPLES = 16
"""구운 뒤 CHOP 값과 파라미터 값을 몇 지점에서 맞춰 보는지."""


def channel_parm_path(node: hou.ChopNode, name: str) -> str:
    """CHOP 채널 이름을 파라미터 경로로 푼다. 익스포트 규칙과 같은 꼴을 받는다.

    실측한 규칙은 `/obj/box/tx`, `box:tx`, `box/tx` 셋 다 먹고 `tx` 는 안
    먹는다는 것이다. 상대 이름은 **CHOP 네트워크의 부모**를 기준으로 푼다 —
    /obj/shake_net/lag1 의 `box:tx` 는 /obj/box/tx 다.
    """
    reference = name.replace(":", "/")
    if reference.startswith("/"):
        return reference
    base = node.parent().parent()
    root = "" if base is None or base.path() == "/" else base.path()
    return f"{root}/{reference}"


@tool()
@undoable("Bake CHOP to keyframes")
def export_to_keyframes(
    path: str,
    targets: dict[str, str] | None = None,
    channels: Sequence[str] | None = None,
    interpolation: str = "linear",
    output_index: int = 0,
) -> dict[str, Any]:
    """Bake CHOP channels into parameter keyframes and verify the values match.

    Unlike the export flag, the result is a copy detached from the CHOP: the
    animation survives deleting the CHOP network and can be edited by hand.

    If a channel name already points at a parameter (`/obj/box/tx`, `box:tx`)
    targets can be omitted; otherwise map channel name -> parameter path.

    Check `verified` in the result. If `max_error` is not near 0 the
    interpolation did not follow the source: switch to linear or raise the
    sample rate.

    Args:
        path: CHOP path.
        targets: Channel name -> parameter path, e.g. {"shake": "/obj/cam/tx"}.
        channels: Channels to bake. Defaults to all (or the keys of targets).
        interpolation: constant, linear, cubic, bezier or ease. Default linear.
        output_index: Output number for CHOPs with several outputs.
    """
    if interpolation not in c.INTERPOLATIONS:
        raise ValueError(
            f"interpolation must be one of {', '.join(c.INTERPOLATIONS)}: "
            f"{interpolation!r}"
        )

    node = c.require_chop(path)
    wanted = list(targets) if (targets and channels is None) else channels
    tracks = c.pick_tracks(node, wanted, output_index)
    start, step = c.frame_axis(node, tracks[0].numSamples())

    baked = []
    for track in tracks:
        reference = (targets or {}).get(track.name()) or channel_parm_path(
            node, track.name()
        )
        parm = c.resolve_parm(reference)
        values = c.track_values(track)
        if values.size == 0:
            raise ValueError(
                f"Channel {track.name()!r} has no samples. "
                f"Check with list_channels that the CHOP actually produces values."
            )

        keys = []
        for index in range(values.size):
            key = hou.Keyframe()
            key.setFrame(c.frame_of(index, start, step))
            key.setValue(float(values[index]))
            key.setExpression(f"{interpolation}()", hou.exprLanguage.Hscript)
            keys.append(key)

        try:
            parm.deleteAllKeyframes()
            # setKeyframes 는 한 번의 업데이트로 전체를 건다. setKeyframe 을
            # 샘플마다 부르는 것보다 빠르다고 HOM 문서가 명시한다.
            parm.setKeyframes(keys)
        except hou.PermissionError as exc:
            raise ValueError(
                f"Cannot set keys on {parm.path()}: {exc} "
                f"Unlock the parameter (lock_parm) or the HDA first."
            ) from exc

        # 구운 값이 원본과 맞는지 몇 지점에서 확인한다. 전 샘플을 다시 평가하면
        # 그것 자체가 파이썬 루프라 검증이 굽기보다 비싸진다.
        probe = numpy.linspace(0, values.size - 1, min(VERIFY_SAMPLES, values.size))
        probe = probe.round().astype(numpy.int64)
        errors = [
            abs(parm.evalAtFrame(c.frame_of(index, start, step)) - float(values[index]))
            for index in probe
        ]
        baked.append(
            {
                "channel": track.name(),
                "parm": parm.path(),
                "keyframes": len(parm.keyframes()),
                "frame_range": [
                    c.frame_of(0, start, step),
                    c.frame_of(values.size - 1, start, step),
                ],
                "verified": {
                    "probes": len(errors),
                    "max_error": round(max(errors), 9),
                    "matches": max(errors) < 1e-6,
                },
            }
        )

    mismatched = [entry["channel"] for entry in baked if not entry["verified"]["matches"]]
    return {
        "path": node.path(),
        "interpolation": interpolation,
        "count": len(baked),
        "baked": baked,
        "all_match": not mismatched,
        "mismatched_channels": mismatched,
        "hint": (
            "Baked values differ from the source. Set interpolation to linear "
            "or raise the sample rate with a resample filter."
            if mismatched
            else None
        ),
    }


@tool()
@undoable("Import parameters into CHOP")
def import_from_parms(
    parent: str,
    parms: Sequence[str],
    comment: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Import animated parameters into a Channel CHOP.

    Keyed parameters must be brought into a CHOP before they can be filtered or
    analyzed. Uses `hou.Parm.appendClip`; filling channel names on a Channel
    CHOP by hand yields all-zero values.

    Afterwards analyze with channel_stats or smooth with apply_chop_filter.

    Args:
        parent: CHOP network path, as returned by create_node(node_type="chopnet").
        parms: Parameter paths to import, e.g. ["/obj/cam/tx", "/obj/cam/ty"].
        comment: What is being imported. Write it in English.
        name: Node name. Houdini picks one if omitted.
    """
    if not parms:
        raise ValueError(
            "parms is empty. Pass the parameter paths to import. "
            "list_animated_parms shows which parameters are animated."
        )

    net = c.require_chop_parent(parent)
    resolved = [c.resolve_parm(ref) for ref in parms]
    node = c.build(net, "channel", comment, name)

    # Channel CHOP 은 만들자마자 기본 채널 하나를 갖고 있다. appendClip 이
    # 그 뒤에 붙으므로 미리 비운다.
    node.parm("numchannels").set(0)
    for parm in resolved:
        try:
            parm.appendClip(node, False, False)
        except hou.Error as exc:
            raise ValueError(
                f"Could not import {parm.path()} into a CHOP: {exc} "
                f"String and menu parameters cannot become channels."
            ) from exc

    report = c.node_report(node)
    report["imported"] = [parm.path() for parm in resolved]
    report["static_channels"] = [
        channel["name"]
        for channel in report["channels"]
        if channel.get("std") == 0.0
    ]
    if report["static_channels"]:
        report["hint"] = (
            "Some channels do not change. Those parameters have no animation; "
            "check with list_animated_parms."
        )
    return report


@tool()
@undoable("Set CHOP export")
def set_chop_export(path: str, enable: bool = True) -> dict[str, Any]:
    """Turn a CHOP's export flag on or off; it drives parameters live.

    Unlike baking to keys (export_to_keyframes), editing the CHOP updates the
    parameter immediately. Deleting the CHOP network removes the animation too.

    Everything depends on the channel name pointing at a parameter. Measured rules:

        tx                  does not work - the node is unknown
        camera:tx           works
        camera/tx           works
        /obj/camera/tx      works

    After enabling, `targets` shows whether values were actually applied. A
    channel with `resolved: false` has a name that does not point at a parameter.

    Args:
        path: CHOP path.
        enable: True turns the flag on, False turns it off.
    """
    node = c.require_chop(path)
    tracks = c.cooked_tracks(node)
    node.setExportFlag(bool(enable))

    targets = []
    unresolved = []
    for track in tracks:
        reference = channel_parm_path(node, track.name())
        parm = hou.parm(reference)
        if parm is None:
            unresolved.append(track.name())
            targets.append({"channel": track.name(), "resolved": False})
            continue
        targets.append(
            {
                "channel": track.name(),
                "resolved": True,
                "parm": parm.path(),
                "value": parm.eval(),
            }
        )

    return {
        "path": node.path(),
        "comment": node.comment(),
        "export": node.isExportFlagSet(),
        "count": len(targets),
        "targets": targets,
        "unresolved_channels": unresolved,
        "hint": (
            "Some channel names do not point at a parameter. Rename them with a "
            "rename CHOP to the form /obj/node/parm."
            if unresolved and enable
            else None
        ),
    }
