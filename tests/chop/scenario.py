"""houdini_mcp_chop regression scenario. Runs inside hython.

`hou` is not available to a plain system python import, so the test launches this file as a
hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/sop.

What is checked here is not "a node was created" but **whether the analysis is right**.
Signals with known answers are fed in.

  - A channel with a deliberate spike at frame 60 -> does find_spikes pick frame 60
    (and does it not flag the floating-point error of a linear ramp as a spike)
  - A sine wave of exactly one period -> does check_loop judge it loopable
  - A sawtooth -> first and last values are equal but the slope breaks, so does it judge not loopable
  - A random channel -> does it judge not loopable
  - A constant CHOP -> is the still range the whole range
  - lag filter -> does the standard deviation shrink / limit filter -> is the range clipped
  - Are values baked to keys and round-tripped through channel files the same as the original

**Every registered tool is called, none left out.** Tools that were not called are reported
as `uncalled` and the test fails. If a tool is added and forgotten in the scenario, it would
quietly ship unverified - this is meant to prevent that.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import tempfile
import traceback
import wave
from pathlib import Path

MARKER = "CHOPTEST_JSON:"
"""Only the single line with this prefix is read by the test, because it is mixed with Houdini's own output."""

FIRST, LAST = 1, 121
"""Frame range for verification. 121 samples, so a 5-second period runs exactly once at 24fps."""

SPIKE_FRAME = 60
"""The frame where a spike is deliberately inserted. find_spikes must pick out this number."""


def make_wav(path: Path, seconds: float = 0.5, rate: int = 22050) -> None:
    """Sine tone for verification. The first half is silent, so the envelope has one peak."""
    count = int(rate * seconds)
    frames = b"".join(
        struct.pack(
            "<h",
            0 if index < count // 2 else int(20000 * math.sin(2 * math.pi * 440 * index / rate)),
        )
        for index in range(count)
    )
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frames)


def make_aiff(path: Path, seconds: float = 0.25, rate: int = 22050) -> None:
    """16bit mono PCM AIFF. Python 3.13 has no `aifc`, so the chunks are written directly."""
    count = int(rate * seconds)
    data = b"".join(
        struct.pack(">h", int(20000 * math.sin(2 * math.pi * 440 * index / rate)))
        for index in range(count)
    )
    # The sample rate is an 80bit IEEE extended: exponent (bias 16383) + explicit 1-bit mantissa.
    exponent = int(math.floor(math.log2(rate)))
    mantissa = int(rate * (1 << 63) / (1 << exponent))
    comm = struct.pack(">hLh", 1, count, 16) + struct.pack(">HQ", 16383 + exponent, mantissa)
    ssnd = struct.pack(">LL", 0, 0) + data
    body = (
        b"AIFF"
        + b"COMM" + struct.pack(">L", len(comm)) + comm
        + b"SSND" + struct.pack(">L", len(ssnd)) + ssnd
    )
    path.write_bytes(b"FORM" + struct.pack(">L", len(body)) + body)


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack
    from houdini_mcp_chop import _common as chop_common

    registered = set(register_pack("houdini_mcp_chop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """Call one tool and record that it was called.

        The tools use `name` as an argument themselves, so this parameter has to be tool_name.
        """
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # The test needs to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def build_chop(parent_path, node_type, comment, name=None, parms=None, inputs=()):
        """Creating CHOP networks/nodes is now the job of create_node in houdini_mcp_base
        (D8/D9). This scenario does not put base on PYTHONPATH (pack-independence
        regression test, see PACKAGES), so it builds directly with the same
        `_common.build`/`_common.node_report` that the chop pack uses internally - it does not
        call a registered tool, so it is not counted in `called`.
        """
        parent = hou.node(parent_path)
        upstream = [chop_common.require_chop(path) for path in inputs]
        node = chop_common.build(parent, node_type, comment, name, parms, upstream)
        return chop_common.node_report(node)

    hou.playbar.setFrameRange(FIRST, LAST)
    hou.playbar.setPlaybackRange(FIRST, LAST)

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp())

    # --- Network -----------------------------------------------------------
    # create_chop_network was removed (D8) - it is the job of base's create_node(node_type=
    # "chopnet"). Here it is built directly with the raw hou API.
    chopnet = hou.node("/obj").createNode("chopnet", node_name="regression_chops")
    chop_common.set_comment(chopnet, "Regression CHOP network")
    chopnet.moveToGoodPosition()
    net_path = chopnet.path()
    start, end = hou.playbar.frameRange()
    out["network"] = {
        "fps": float(hou.fps()),
        "frame_range": [float(start), float(end)],
        "expected_samples": int(round(end - start)) + 1,
    }

    # --- Random channel: must not be a loop ----------------------------------
    # create_chop_node was also removed (D9) - build_chop takes its place.
    noise = build_chop(
        net_path,
        "noise",
        "Handheld camera shake",
        "handheld_shake",
        parms={"channelname": "shake", "amp": 0.5},
    )
    out["noise"] = {
        "samples": noise["samples"],
        "channels": [ch["name"] for ch in noise["channels"]],
        "sample_rate": noise["sample_rate"],
    }

    listed = run("list_channels", path=noise["path"])
    out["list_channels"] = {
        "count": listed["count"],
        "frame_range": listed["frame_range"],
        "frame_step": listed["frame_step"],
    }

    stats = run("channel_stats", path=noise["path"])
    shake = stats["channels"][0]
    out["noise_stats"] = {
        "std": shake["stats"]["std"],
        "sparkline_points": len(shake["sparkline"]),
        "non_finite": shake["non_finite"]["count"],
        "loops": shake["loop"]["loops"],
    }

    window = run(
        "channel_samples",
        path=noise["path"],
        channel="shake",
        start_frame=10,
        end_frame=20,
    )
    out["channel_samples"] = {
        "returned": window["returned"],
        "downsampled": window["downsampled"],
        "frame_range": window["frame_range"],
    }
    capped = run("channel_samples", path=noise["path"], channel="shake", max_points=10)
    out["channel_samples_capped"] = {
        "returned": capped["returned"],
        "downsampled": capped["downsampled"],
        "total": capped["total_samples"],
    }

    lagged = run(
        "apply_chop_filter",
        path=noise["path"],
        filter="lag",
        comment="Soften handheld shake",
        name="lag_shake",
        strength=0.3,
    )
    out["lag"] = {
        "type": lagged["type"],
        "comparison": lagged["comparison"],
    }

    out["noise_loop"] = run(
        "channel_stats", path=noise["path"], sections=["loop"]
    )["loops"]

    # The limit filter must clip values. Does the range actually narrow after clipping.
    clamped = run(
        "apply_chop_filter",
        path=noise["path"],
        filter="limit",
        comment="Clamp shake to a safe range",
        name="clamp_shake",
        parms={"type": 1, "min": -0.1, "max": 0.1},
    )
    out["limit"] = {
        "range_before": clamped["comparison"][0]["range_before"],
        "range_after": clamped["comparison"][0]["range_after"],
    }

    # Giving strength to a filter that has no strength must tell what to do.
    try:
        call["apply_chop_filter"](
            path=noise["path"], filter="limit", comment="bad", strength=1.0
        )
        out["no_strength_message"] = ""
    except Exception as exc:
        out["no_strength_message"] = str(exc)
    try:
        call["apply_chop_filter"](path=noise["path"], filter="smoooth", comment="bad")
        out["bad_filter_message"] = ""
    except Exception as exc:
        out["bad_filter_message"] = str(exc)

    # --- Sine wave of exactly one period: must be a loop ---------------------
    # 121 samples at 24fps -> 5.0 s. With period 5, the first and last samples have the same phase.
    sine = build_chop(
        net_path,
        "wave",
        "One full cycle for loop check",
        "loop_cycle",
        parms={"channelname": "cycle", "wavetype": 1, "period": 5.0, "amp": 1.0},
    )
    out["sine"] = {"samples": sine["samples"], "std": sine["channels"][0]["std"]}
    sine_loop = run("channel_stats", path=sine["path"], sections=["loop"])
    out["sine_loop"] = {
        "loops": sine_loop["loops"],
        "channel": sine_loop["channels"][0]["loop"],
    }

    # In the sawtooth, the first and last values are both 0, so **by value alone it looks like a loop.**
    # But it falls from 1 -> 0 at the end, so joining it jumps at that spot.
    # This is where it is decided whether the slope term really works.
    # (A triangle wave goes 0 -> 1 -> -1 -> 0 in Houdini, so it truly joins - measured)
    saw = build_chop(
        net_path,
        "wave",
        "Sawtooth that pops at the seam",
        "sawtooth_seam",
        parms={"channelname": "seam", "wavetype": 4, "period": 5.0, "amp": 1.0},
    )
    out["saw_loop"] = run(
        "channel_stats", path=saw["path"], sections=["loop"]
    )["channels"][0]["loop"]

    # --- Still channel: the whole range must be still ------------------------
    still = build_chop(
        net_path,
        "constant",
        "Flat reference channel",
        "flat_reference",
        # A constant CHOP defaults to a single sample. Turn single off to get the whole range.
        parms={"value0": 2.5, "single": 0},
    )
    still_stats = run("channel_stats", path=still["path"])
    out["still"] = {
        "samples": still_stats["channels"][0]["samples"],
        "std": still_stats["channels"][0]["stats"]["std"],
        "fraction": still_stats["channels"][0]["still"]["sample_fraction"],
        "ranges": still_stats["channels"][0]["still"]["ranges"],
    }

    # --- Multiple inputs: merge combines two channels -------------------------
    merged = build_chop(
        net_path,
        "merge",
        "Combine shake and cycle",
        "combine_motion",
        inputs=[noise["path"], sine["path"]],
    )
    out["merge"] = {
        "channels": [ch["name"] for ch in merged["channels"]],
        "channel_count": merged["channel_count"],
    }

    # --- Deliberately inserted spike: find_spikes must pick that frame --------
    rig = hou.node("/obj").createNode("geo", node_name="spike_rig")
    ramp = rig.parm("tx")
    keys = []
    for frame in range(FIRST, LAST + 1):
        key = hou.Keyframe()
        key.setFrame(float(frame))
        key.setValue(50.0 if frame == SPIKE_FRAME else frame * 0.1)
        key.setExpression("linear()", hou.exprLanguage.Hscript)
        keys.append(key)
    ramp.setKeyframes(keys)
    rig.parm("ty").setExpression("sin($F*4)*2")

    grabbed = run(
        "import_from_parms",
        parent=net_path,
        parms=["/obj/spike_rig/tx", "/obj/spike_rig/ty"],
        comment="Pull rig animation for analysis",
        name="grab_rig_anim",
    )
    out["import_from_parms"] = {
        "channels": [ch["name"] for ch in grabbed["channels"]],
        "samples": grabbed["samples"],
        "static": grabbed["static_channels"],
    }

    spikes = run("channel_stats", path=grabbed["path"], sections=["spikes"])
    out["spikes"] = {
        "total": spikes["total_spikes"],
        "channels": [
            {"name": ch["name"], "frames": ch["spikes"]["frames"]}
            for ch in spikes["channels"]
        ],
    }

    # --- CHOP -> parameter -------------------------------------------------
    hou.node("/obj").createNode("geo", node_name="bake_target")
    baked = run(
        "export_to_keyframes",
        path=sine["path"],
        targets={"cycle": "/obj/bake_target/ty"},
    )
    out["export_to_keyframes"] = {
        "count": baked["count"],
        "all_match": baked["all_match"],
        "keyframes": baked["baked"][0]["keyframes"],
        "max_error": baked["baked"][0]["verified"]["max_error"],
    }

    exported = run("set_chop_export", path=grabbed["path"], enable=True)
    out["set_chop_export"] = {
        "export": exported["export"],
        "unresolved": exported["unresolved_channels"],
        "targets": [t["parm"] for t in exported["targets"] if t["resolved"]],
    }
    run("set_chop_export", path=grabbed["path"], enable=False)

    # --- Bake a parameter's expression to keys -----------------------------
    drift = hou.node("/obj").createNode("geo", node_name="drift_box")
    drift.parm("tx").setExpression("$F*0.25")
    drift.parm("rz").setExpression("sin($F*0.2)*30")
    oven = run(
        "bake_channels",
        parms=["/obj/drift_box/tx", "/obj/drift_box/rz"],
        start_frame=FIRST,
        end_frame=LAST,
    )
    out["bake_channels"] = {
        "all_match": oven["all_match"],
        "keyframes": [entry["keyframes"] for entry in oven["baked"]],
        "max_error": [entry["verified"]["max_error"] for entry in oven["baked"]],
        "expressions": [entry["expression_before"] for entry in oven["baked"]],
    }

    # --- File I/O ----------------------------------------------------------
    # export_channels bakes through a channel ROP (A6). Exporting the same source twice
    # must reuse the same ROP (ensure_rop) - check that the rop path is the same.
    clip_file = tmp / "cycle.bclip"
    written = run(
        "export_channels",
        path=sine["path"],
        file_path=str(clip_file),
        start_frame=FIRST,
        end_frame=LAST,
    )
    clip_file_again = tmp / "cycle_again.bclip"
    written_again = run(
        "export_channels", path=sine["path"], file_path=str(clip_file_again)
    )
    out["export_channels"] = {
        "format": written["format"],
        "bytes": written["bytes"],
        "channels": written["channels"],
        "rop": written["rop"],
        "frames": written["frames"],
        "rop_reused": written["rop"] == written_again["rop"],
    }

    reread = run(
        "import_channels",
        parent=net_path,
        file_path=str(clip_file),
        comment="Read the cycle clip back",
        name="reread_cycle",
    )
    out["import_channels"] = {
        "channels": [ch["name"] for ch in reread["channels"]],
        "samples": reread["samples"],
        "first": reread["channels"][0]["first"],
    }

    chan_file = tmp / "rig.chan"
    parm_written = run(
        "export_parm_channels",
        parms=["/obj/drift_box/tx", "/obj/drift_box/rz"],
        file_path=str(chan_file),
        start_frame=FIRST,
        end_frame=LAST,
    )
    out["export_parm_channels"] = {
        "format": parm_written["format"],
        "bytes": parm_written["bytes"],
        "columns": parm_written["columns"],
    }

    sink = hou.node("/obj").createNode("geo", node_name="chan_sink")
    parm_read = run(
        "import_parm_channels",
        parms=["/obj/chan_sink/tx", "/obj/chan_sink/rz"],
        file_path=str(chan_file),
        start_frame=FIRST,
        end_frame=LAST,
    )
    out["import_parm_channels"] = {
        "keyframes": [entry["keyframes"] for entry in parm_read["loaded"]],
        "empty": parm_read["empty_parms"],
        "tx_at_60": sink.parm("tx").evalAtFrame(60),
        "source_tx_at_60": drift.parm("tx").evalAtFrame(60),
    }

    # --- Audio ---------------------------------------------------------------
    # load_audio was removed (D10) - import_channels detects audio by extension and
    # does the same analysis.
    wav = tmp / "tone.wav"
    make_wav(wav)
    audio = run(
        "import_channels",
        parent=net_path,
        file_path=str(wav),
        comment="Drive animation from tone",
        name="tone_source",
    )
    out["audio"] = {
        "sample_rate": audio["sample_rate"],
        "duration": audio["duration_seconds"],
        "channel_count": audio["channel_count"],
        "peak": audio["channels"][0]["peak"],
        "envelope_points": len(audio["channels"][0]["envelope"]),
        "envelope_head": audio["channels"][0]["envelope"][:4],
        "envelope_tail": audio["channels"][0]["envelope"][-4:],
        "has_hint": audio["hint"] is not None,
    }

    aiff = tmp / "tone.aiff"
    make_aiff(aiff)
    aiff_audio = run(
        "import_channels",
        parent=net_path,
        file_path=str(aiff),
        comment="AIFF tone is analysed like wav",
        name="tone_aiff",
    )
    out["aiff"] = {
        "format": aiff_audio["format"],
        "sample_rate": aiff_audio["sample_rate"],
        "duration": aiff_audio["duration_seconds"],
        "peak": aiff_audio["channels"][0]["peak"],
    }

    # --- Do failure messages say what to do next ------------------------------
    try:
        call["list_channels"](path="/obj/spike_rig")
        out["not_a_chop_message"] = ""
    except Exception as exc:
        out["not_a_chop_message"] = str(exc)
    try:
        call["export_channels"](path=sine["path"], file_path=str(tmp / "x.chan"))
        out["wrong_format_message"] = ""
    except Exception as exc:
        out["wrong_format_message"] = str(exc)

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
