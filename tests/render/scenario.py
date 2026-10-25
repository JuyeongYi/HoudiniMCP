"""houdini_mcp_render regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this file as
a hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/chop.

Only houdini_mcp (the core) and houdini_mcp_render are put on PYTHONPATH. This pins down that **the pack
runs without base** (pack independence).

What is checked:

    - set_render_settings creates a Karma Render Settings, and the resolution, camera, output and AOVs
        read back from the stage match the request
    - start_render leaves the USD Render ROP in the scene and renders with a background hython.
        It keeps the job file convention, ALF_PROGRESS is printed in the log, and the result EXR appears
    - a .usd file is also rendered by a USD Render ROP (Render Existing File)
    - the user's .hip is not overwritten
    - start_render takes a usdrender_rop path directly as target (cancelling the job itself is done by base's
        cancel_job(job) - after the D6 audit render's own cancel_render was removed. render only takes care of
        leaving pid/pack/kind in the job file)
    - image_info produces statistics, AOVs, UDIM and usage judgments

**Every registered tool is called, without exception.** Tools that were not called are reported as
`uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

MARKER = "RENDERTEST_JSON:"
"""Only the one line with this prefix is read by the test. Because it is mixed with Houdini's own output."""

RES = (64, 48)
JOB_TIMEOUT = 300.0


def _wait_job(job_file: Path, timeout: float = JOB_TIMEOUT) -> dict:
    """Wait until exit_code is stamped in the job file (written by the _reap thread)."""
    deadline = time.time() + timeout
    record: dict = {}
    while time.time() < deadline:
        try:
            record = json.loads(job_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            record = {}
        if "exit_code" in record:
            return record
        time.sleep(1.0)
    record["timed_out"] = True
    return record


def _message(fn, **kwargs) -> str:
    try:
        fn(**kwargs)
    except Exception as exc:  # noqa: BLE001 - we inspect the message
        return str(exc)
    return ""


def main() -> int:
    import hou
    import OpenImageIO as oiio

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_render", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # the test must know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    out["base_loaded"] = "houdini_mcp_base" in sys.modules
    tmp = Path(tempfile.mkdtemp(prefix="hmcp_render_test_"))
    out_dir = tmp / "render"

    hou.playbar.setFrameRange(1, 2)
    hou.setFrame(1)
    hip = tmp / "scene.hip"
    hou.hipFile.save(hip.as_posix())

    # --- stage --------------------------------------------------------
    stage = hou.node("/stage")
    ball = stage.createNode("sphere", "ball")
    cam = stage.createNode("camera", "shot_cam")
    cam.setInput(0, ball)
    cam.parm("tz").set(5)
    dome = stage.createNode("domelight::3.0", "key_dome")
    dome.setInput(0, cam)
    dome.setDisplayFlag(True)

    # --- AOV sources -------------------------------------------------------
    sources = run("list_aov_sources")
    crypto = run("list_aov_sources", renderer="karma", pattern="crypto")
    out["aov_sources"] = {
        "toggles": [t["name"] for t in sources["toggles"]],
        "render_vars": {r["name"]: r["source_name"] for r in sources["render_vars"]},
        "crypto": [r["name"] for r in crypto["render_vars"]],
    }

    # --- writing render settings ---------------------------------------------------
    picture = (out_dir / "beauty.$F4.exr").as_posix()
    created = run(
        "set_render_settings",
        lop=dome.path(),
        comment="Regression preview settings",
        camera="/cameras/shot_cam",
        resolution=list(RES),
        samples=2,
        output=picture,
        aovs=["combineddiffuse", "P"],
        name="preview_settings",
    )
    out["set_created"] = {
        "node": created["node"],
        "created": created["created"],
        "verified": created["verified"],
        "mismatches": created.get("mismatches", []),
        "resolution": created["settings"]["resolution"],
        "camera": created["settings"]["camera"],
        "display": hou.node(created["node"]).isDisplayFlagSet(),
        "comment": created["comment"],
        "vars": [
            v["prim"].rsplit("/", 1)[-1]
            for p in created["settings"]["products"] for v in p["vars"]
        ],
    }
    settings_path = created["node"]
    modified = run(
        "set_render_settings",
        lop=settings_path,
        comment="Regression preview settings, 3 spp",
        samples=3,
    )
    out["set_modified"] = {
        "created": modified["created"],
        "verified": modified["verified"],
        "samples": modified["settings"].get("samplesperpixel"),
    }
    out["bad_aov_message"] = _message(
        call["set_render_settings"], lop=settings_path, comment="x", aovs=["not_an_aov"]
    )
    out["bad_camera_message"] = _message(
        call["set_render_settings"], lop=settings_path, comment="x", camera="/cameras/nope"
    )

    # --- reading and checking --------------------------------------------------------
    read = run("render_settings", path=settings_path)
    out["render_settings"] = {"resolution": read["resolution"], "camera": read["camera"]}
    check = run("validate_render", path=settings_path)
    out["validate"] = {"ok": check["ok"], "errors": check["errors"]}
    renderers = run("list_renderers")
    out["renderers"] = renderers["supported"]

    # --- background render (LOP) ------------------------------------------
    hip_mtime = hip.stat().st_mtime
    started = run(
        "start_render",
        target=settings_path,
        comment="Regression beauty render",
        frame_range=[1, 2],
        samples_percent=50,
        rop_name="render_preview",
    )
    job_record = _wait_job(Path(tempfile.gettempdir()) / "houdini_mcp_jobs" / f"{started['job']}.json")
    log_text = Path(job_record["log"]).read_text(encoding="utf-8", errors="replace")
    rop = hou.node(started["rop"])
    out["start_lop"] = {
        "job": started["job"],
        "rop_type": started["rop_type"],
        "rop_comment": rop.comment() if rop else None,
        "rop_loppath": rop.evalParm("loppath") if rop else None,
        "frame_range": started["frame_range"],
        "expected": started["expected_outputs"],
        "record_keys": sorted(job_record),
        "record": {k: job_record.get(k) for k in ("pack", "kind", "node", "frame_range", "progress_regex", "exit_code")},
        "alf_in_log": "ALF_PROGRESS" in log_text,
        "done_in_log": "HMCP_DONE" in log_text,
        "log_tail": log_text[-1500:],
        "files": sorted(p.name for p in out_dir.glob("beauty.*.exr")),
        "hip_untouched": hip.stat().st_mtime == hip_mtime,
        "backup_dir_left": (tmp / "backup").exists(),
        "trange": rop.evalParm("trange") if rop else None,
        "f1_expr": rop.parm("f1").keyframes() == () if rop else None,
    }
    # Launching again with the same LOP reuses the ROP (they do not pile up).
    out["rop_count_before"] = len([n for n in stage.children() if n.type().name() == "usdrender_rop"])

    # --- background render (.usd file) -------------------------------------
    usd_file = tmp / "exported_scene.usda"
    hou.node(settings_path).stage().Flatten().Export(usd_file.as_posix())  # prepare the test input
    from_file = run(
        "start_render",
        target=usd_file.as_posix(),
        comment="Regression render of an exported USD file",
        output=(out_dir / "fromfile.$F4.exr").as_posix(),
    )
    file_record = _wait_job(Path(tempfile.gettempdir()) / "houdini_mcp_jobs" / f"{from_file['job']}.json")
    file_rop = hou.node(from_file["rop"])
    out["start_file"] = {
        "source": from_file["source"],
        "render_existing": file_rop.evalParm("dorenderexisting"),
        "rop_name": file_rop.name(),
        "exit_code": file_record.get("exit_code"),
        "files": sorted(p.name for p in out_dir.glob("fromfile.*.exr")),
        "expected": from_file["expected_outputs"],
    }

    # --- when the ROP path is given directly ------------------------------------------
    # cancel_render was removed (D6 - base's cancel_job(job) takes its place). Cancelling the job
    # itself is covered by the base pack test; here we only check that when an existing ROP path is given directly as target,
    # source is picked up as "rop" and the job file keeps the fields (pid/pack/kind) that cancel_job
    # needs.
    rop_target_job = run(
        "start_render",
        target=started["rop"],
        comment="Regression render targeting an existing ROP directly",
        frame_range=[1, 1],
    )
    out["rop_target_source"] = rop_target_job["source"]
    rop_target_record = _wait_job(
        Path(tempfile.gettempdir()) / "houdini_mcp_jobs" / f"{rop_target_job['job']}.json"
    )
    out["rop_target_record"] = {
        k: rop_target_record.get(k) for k in ("pid", "pack", "kind", "exit_code")
    }
    geo_rop = hou.node("/out").createNode("geometry", "regression_geo_out")
    out["wrong_rop_message"] = _message(
        call["start_render"], target=geo_rop.path(), comment="x"
    )

    # --- result images ------------------------------------------------------
    first = (out_dir / "beauty.0001.exr").as_posix()
    info = run("image_info", path=first)
    header = run("image_info", path=(out_dir / "beauty.$F4.exr").as_posix(), frame=2, stats=False)
    out["image_info"] = {
        "resolution": info["resolution"] if info else None,
        "has_stats": bool(info and info.get("stats")),
        "diagnosis": info.get("diagnosis") if info else None,
        "aov_count": len(info["aovs"]) if info else 0,
        "header_has_stats": "stats" in (header or {}),
        "header_aovs": [a["name"] for a in (header or {}).get("aovs", [])],
    }
    # Input for the texture usage judgment (8-bit 1-channel PNG) and two UDIM tiles.
    spec = oiio.ImageSpec(16, 16, 1, "uint8")
    for name in ("mask.png", "tex.1001.png", "tex.1002.png"):
        buf = oiio.ImageBuf(spec)
        oiio.ImageBufAlgo.fill(buf, (0.5,))
        buf.write(str(tmp / name))
    normal = run("image_info", path=(tmp / "mask.png").as_posix(), usage="normal")
    udim = run("image_info", path=(tmp / "tex.<UDIM>.png").as_posix(), usage="color", stats=False)
    out["usage_normal"] = normal.get("usage_warnings") if normal else None
    out["udim"] = {
        "tile_count": udim.get("tile_count") if udim else None,
        "tiles": udim.get("tiles") if udim else None,
        "warnings": udim.get("usage_warnings") if udim else None,
    }
    preview = run("image_preview", path=first, width=32)
    out["preview_type"] = type(preview).__name__
    cmp_result = run("compare_images", a=first, b=first)
    out["compare_identical"] = cmp_result["identical"] if cmp_result else None
    seq = run("image_sequence_report", path=(out_dir / "beauty.$F4.exr").as_posix(), start=1, end=2)
    out["sequence"] = {
        "missing": seq["missing_frames"] if seq else None,
        "black": seq["black_frames"] if seq else None,
    }

    # --- a scene that is not saved cannot run in the background ---------------------------
    hou.hipFile.clear(suppress_save_prompt=True)
    out["unsaved_message"] = _message(
        call["start_render"], target=usd_file.as_posix(), comment="x"
    )

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
