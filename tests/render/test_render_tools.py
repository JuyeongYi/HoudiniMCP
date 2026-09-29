"""houdini_mcp_render 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 결과가 맞는지 검사한다.
tests/chop 과 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 팩이 houdini_mcp_base 없이 돈다(팩 독립)
  - set_render_settings 가 쓴 해상도·카메라·출력·AOV 가 스테이지에서 다시 읽힌다
  - start_render 가 USD Render ROP 을 씬에 남기고 백그라운드 hython 으로 렌더한다.
    잡 파일 규약을 지키고, 로그에 ALF_PROGRESS 가 찍히고, 사용자 .hip 을 건드리지 않는다
  - .usd 파일도 같은 ROP(Render Existing File)으로 렌더된다
  - start_render 가 target 에 기존 ROP 경로를 직접 받고, 잡 파일에 cancel_job 이
    필요로 하는 pid/pack/kind 를 남긴다(잡 취소 자체는 D6 이후 base 의 cancel_job 이
    한다 - render 자체 cancel_render 는 삭제됐다)
  - image_info 가 통계·AOV·UDIM·용도 판정을 낸다
  - 실패 메시지가 다음에 무엇을 할지 알려 준다

백그라운드 렌더를 세 번 띄우므로 1~2분 걸린다.

실행:
    python -m pytest tests/render -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """시나리오를 고유한 모듈 이름으로 읽는다(팩마다 scenario.py 가 있어 이름이 겹친다)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_render_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER
RES = list(_scenario.RES)

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_render")
"""PYTHONPATH 에 올릴 패키지들. base 를 일부러 빼서 팩 독립을 확인한다."""

TIMEOUT = 900

REMOVED_TOOLS = ("render_rop", "render_status", "render_log", "list_aovs", "cancel_render")
"""다른 팩으로 흡수됐거나(base run_rop / job_status / cancel_job) image_info 로 합친 툴."""


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # Git Bash 의 HOME 이 남아 있으면 pref 디렉토리가 빗나간다(harness 주석 참고).
    env.pop("HOME", None)
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
    existing = env.get("PYTHONPATH")
    if existing:
        lib_dirs.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(lib_dirs)

    proc = subprocess.run(
        [str(hython_path(hfs)), str(Path(__file__).with_name("scenario.py"))],
        env=env,
        capture_output=True,
        text=True,
        # 시나리오가 한국어 메시지를 찍는다. 로케일 기본 코덱(cp949)으로 읽으면 깨진다.
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    for line in proc.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line[len(MARKER):])
    raise AssertionError(
        f"시나리오가 결과를 내지 않았습니다 (exit {proc.returncode}).\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )


class RenderToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    # ---- 등록 ------------------------------------------------------------

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/render/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in (
            "render_settings",      # settings
            "set_render_settings",  # configure
            "validate_render",      # check
            "start_render",         # run
            "image_info",           # result
        ):
            self.assertIn(expected, names)

    def test_absorbed_tools_are_gone(self) -> None:
        for name in REMOVED_TOOLS:
            self.assertNotIn(name, self.result["registered"])

    def test_pack_runs_without_base(self) -> None:
        self.assertFalse(self.result["base_loaded"])

    # ---- 렌더 설정 --------------------------------------------------------

    def test_aov_sources_come_from_the_install(self) -> None:
        sources = self.result["aov_sources"]
        self.assertIn("combineddiffuse", sources["toggles"])
        self.assertIn("hitP", sources["toggles"])
        self.assertNotIn("beautyperlpe", sources["toggles"])
        self.assertEqual(sources["render_vars"]["P"], "ray:hitP")
        self.assertEqual(sources["crypto"], ["CryptoObject", "CryptoMaterial"])

    def test_set_render_settings_creates_and_verifies(self) -> None:
        created = self.result["set_created"]
        self.assertTrue(created["created"])
        self.assertTrue(created["verified"], created["mismatches"])
        self.assertEqual(created["resolution"], RES)
        self.assertEqual(created["camera"], ["/cameras/shot_cam"])
        self.assertTrue(created["display"])
        self.assertEqual(created["comment"], "Regression preview settings")
        self.assertIn("combineddiffuse", created["vars"])
        self.assertIn("P", created["vars"])

    def test_set_render_settings_modifies_in_place(self) -> None:
        modified = self.result["set_modified"]
        self.assertFalse(modified["created"])
        self.assertTrue(modified["verified"])
        self.assertEqual(modified["samples"], 3)

    def test_render_settings_reads_what_was_written(self) -> None:
        self.assertEqual(self.result["render_settings"]["resolution"], RES)
        self.assertTrue(self.result["validate"]["ok"], self.result["validate"]["errors"])
        self.assertIn("BRAY_HdKarma", self.result["renderers"])

    # ---- 백그라운드 렌더 ----------------------------------------------------

    def test_start_render_leaves_a_rop_and_renders_in_background(self) -> None:
        lop = self.result["start_lop"]
        self.assertEqual(lop["rop_type"], "usdrender_rop")
        self.assertEqual(lop["rop_comment"], "Regression beauty render")
        self.assertEqual(lop["rop_loppath"], "/stage/preview_settings")
        self.assertEqual(lop["files"], ["beauty.0001.exr", "beauty.0002.exr"], lop["log_tail"])
        self.assertEqual(len(lop["expected"]), 2)
        self.assertTrue(lop["alf_in_log"], lop["log_tail"])
        self.assertTrue(lop["done_in_log"], lop["log_tail"])
        # 범위를 건 ROP: 식이 지워지고 범위 모드다.
        self.assertEqual(lop["trange"], 1)
        self.assertTrue(lop["f1_expr"])

    def test_job_file_follows_the_contract(self) -> None:
        lop = self.result["start_lop"]
        for key in (
            "job", "pack", "kind", "node", "pid", "log", "expected_outputs",
            "frame_range", "started", "progress_regex",
        ):
            self.assertIn(key, lop["record_keys"])
        record = lop["record"]
        self.assertEqual(record["pack"], "houdini_mcp_render")
        self.assertEqual(record["kind"], "render")
        self.assertEqual(record["exit_code"], 0)
        self.assertTrue(lop["job"].startswith("houdini_mcp_render-"))

    def test_user_scene_is_not_overwritten(self) -> None:
        self.assertTrue(self.result["start_lop"]["hip_untouched"])
        self.assertFalse(self.result["start_lop"]["backup_dir_left"])

    def test_usd_file_renders_through_the_rop(self) -> None:
        from_file = self.result["start_file"]
        self.assertEqual(from_file["source"], "usd_file")
        self.assertEqual(from_file["render_existing"], 1)
        self.assertEqual(from_file["exit_code"], 0)
        self.assertEqual(from_file["files"], ["fromfile.0001.exr"])

    def test_start_render_accepts_an_existing_rop_target(self) -> None:
        # cancel_render 는 삭제됐다(D6) - base 의 cancel_job(job) 이 대신한다.
        # 여기서는 target 에 usdrender_rop 경로를 직접 줬을 때 source 가 잡히고,
        # cancel_job 이 필요로 하는 필드(pid/pack/kind)가 잡 파일에 남는지만 본다.
        self.assertEqual(self.result["rop_target_source"], "rop")
        record = self.result["rop_target_record"]
        self.assertIsInstance(record["pid"], int)
        self.assertEqual(record["pack"], "houdini_mcp_render")
        self.assertEqual(record["kind"], "render")
        self.assertEqual(record["exit_code"], 0)

    # ---- 결과 이미지 ------------------------------------------------------

    def test_image_info_reports_stats_and_aovs(self) -> None:
        info = self.result["image_info"]
        self.assertEqual(info["resolution"], RES)
        self.assertTrue(info["has_stats"])
        self.assertEqual(info["aov_count"], 3)
        self.assertFalse(info["header_has_stats"])
        self.assertEqual(info["header_aovs"], ["C", "combineddiffuse", "P"])

    def test_image_info_judges_texture_usage(self) -> None:
        warnings = " ".join(self.result["usage_normal"])
        self.assertIn("1 channel", warnings)
        self.assertIn("8-bit", warnings)

    def test_image_info_counts_udim_tiles(self) -> None:
        udim = self.result["udim"]
        self.assertEqual(udim["tile_count"], 2)
        self.assertEqual(udim["tiles"], ["tex.1001.png", "tex.1002.png"])

    def test_other_result_tools(self) -> None:
        self.assertEqual(self.result["preview_type"], "Image")
        self.assertTrue(self.result["compare_identical"])
        self.assertEqual(self.result["sequence"], {"missing": [], "black": []})

    # ---- 실패 메시지 ------------------------------------------------------

    def test_failure_messages_say_what_to_do(self) -> None:
        self.assertIn("list_aov_sources", self.result["bad_aov_message"])
        self.assertIn("/cameras/shot_cam", self.result["bad_camera_message"])
        self.assertIn("run_rop", self.result["wrong_rop_message"])
        self.assertIn("save_scene", self.result["unsaved_message"])


if __name__ == "__main__":
    unittest.main()
