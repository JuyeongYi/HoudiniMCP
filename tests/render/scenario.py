"""houdini_mcp_render 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/chop 과 같은 방식이다.

PYTHONPATH 에는 houdini_mcp(코어)와 houdini_mcp_render 만 올린다. **base 없이도
팩이 돈다**는 것(팩 독립)을 이것으로 못 박는다.

확인하는 것:

  - set_render_settings 가 Karma Render Settings 를 만들고, 스테이지에서 다시 읽은
    해상도·카메라·출력·AOV 가 요청과 같다
  - start_render 가 USD Render ROP 을 씬에 남기고 백그라운드 hython 으로 렌더한다.
    잡 파일 규약을 지키고, 로그에 ALF_PROGRESS 가 찍히고, 결과 EXR 이 생긴다
  - .usd 파일도 USD Render ROP(Render Existing File)으로 렌더된다
  - 사용자 .hip 을 덮어쓰지 않는다
  - cancel_render 가 돌고 있는 렌더를 끊는다
  - image_info 가 통계·AOV·UDIM·용도 판정을 낸다

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

MARKER = "RENDERTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""

RES = (64, 48)
JOB_TIMEOUT = 300.0


def _wait_job(job_file: Path, timeout: float = JOB_TIMEOUT) -> dict:
    """잡 파일에 exit_code 가 찍힐 때까지 기다린다(_reap 스레드가 쓴다)."""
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
    except Exception as exc:  # noqa: BLE001 - 메시지를 검사한다
        return str(exc)
    return ""


def main() -> int:
    import hou
    import OpenImageIO as oiio

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_render"))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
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

    # --- 스테이지 --------------------------------------------------------
    stage = hou.node("/stage")
    ball = stage.createNode("sphere", "ball")
    cam = stage.createNode("camera", "shot_cam")
    cam.setInput(0, ball)
    cam.parm("tz").set(5)
    dome = stage.createNode("domelight::3.0", "key_dome")
    dome.setInput(0, cam)
    dome.setDisplayFlag(True)

    # --- AOV 소스 -------------------------------------------------------
    sources = run("list_aov_sources")
    crypto = run("list_aov_sources", renderer="karma", pattern="crypto")
    out["aov_sources"] = {
        "toggles": [t["name"] for t in sources["toggles"]],
        "render_vars": {r["name"]: r["source_name"] for r in sources["render_vars"]},
        "crypto": [r["name"] for r in crypto["render_vars"]],
    }

    # --- 렌더 설정 쓰기 ---------------------------------------------------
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

    # --- 읽기·점검 --------------------------------------------------------
    read = run("render_settings", path=settings_path)
    out["render_settings"] = {"resolution": read["resolution"], "camera": read["camera"]}
    check = run("validate_render", path=settings_path)
    out["validate"] = {"ok": check["ok"], "errors": check["errors"]}
    renderers = run("list_renderers")
    out["renderers"] = renderers["supported"]

    # --- 백그라운드 렌더 (LOP) ------------------------------------------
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
    # 같은 LOP 으로 다시 걸면 ROP 을 다시 쓴다(쌓이지 않는다).
    out["rop_count_before"] = len([n for n in stage.children() if n.type().name() == "usdrender_rop"])

    # --- 백그라운드 렌더 (.usd 파일) -------------------------------------
    usd_file = tmp / "exported_scene.usda"
    hou.node(settings_path).stage().Flatten().Export(usd_file.as_posix())  # 테스트 입력 준비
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

    # --- 중단 -----------------------------------------------------------
    # ROP 경로를 직접 주는 경우도 여기서 본다.
    long_job = run(
        "start_render",
        target=started["rop"],
        comment="Regression render that gets cancelled",
        frame_range=[1, 2],
        resolution=[1280, 960],
    )
    out["rop_target_source"] = long_job["source"]
    time.sleep(3.0)
    cancelled = run("cancel_render", job=long_job["job"])
    cancel_record = _wait_job(Path(tempfile.gettempdir()) / "houdini_mcp_jobs" / f"{long_job['job']}.json", 60)
    again = call["cancel_render"](job=long_job["job"])
    out["cancel"] = {
        "state": cancelled["state"],
        "record_cancelled": cancel_record.get("cancelled"),
        "exit_code": cancel_record.get("exit_code"),
        "timed_out": cancel_record.get("timed_out", False),
        "again_state": again["state"],
    }
    out["unknown_job_message"] = _message(call["cancel_render"], job="houdini_mcp_render-nope")
    geo_rop = hou.node("/out").createNode("geometry", "regression_geo_out")
    out["wrong_rop_message"] = _message(
        call["start_render"], target=geo_rop.path(), comment="x"
    )

    # --- 결과 이미지 ------------------------------------------------------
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
    # 텍스처 용도 판정용 입력(8비트 1채널 PNG)과 UDIM 타일 둘.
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

    # --- 저장 안 된 씬은 백그라운드로 못 돌린다 ---------------------------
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
