"""houdini_mcp_top 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, **결과가 정답과 맞는지**
검사한다. tests/chop 과 같은 방식이다 - 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 같은 에러로 죽은 워크아이템을 failed_work_items 가 한 원인으로 묶고, 종료 코드와
    로그 꼬리(실제 stderr)를 준다는 것
  - in-process 스크립트 예외는 워크아이템 없이 노드 에러로 잡힌다는 것
  - work_item_info 가 어트리뷰트 값과 출력 파일을 그대로 준다는 것
  - generate / dirty / cancel / 세션 비동기 쿡이 상태 개수에 맞게 반영된다는 것
  - 백그라운드 쿡이 잡 파일 규약대로 파일을 쓰고 같은 모양의 요약을 남긴다는 것
  - 실패 메시지가 다음에 무엇을 할지 알려 준다는 것

실행:
    python -m pytest tests/top -q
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
    """시나리오를 고유한 모듈 이름으로 읽는다(tests/chop 주석 참고 - 이름 충돌 방지)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_top_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_top")
"""PYTHONPATH 에 올릴 패키지들. TOP 팩은 다른 툴 팩 없이 돈다(팩 독립)."""

TIMEOUT = 900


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
        # 시나리오가 한국어 에러 메시지를 찍는다. 로케일 기본 코덱으로 읽으면 깨진다.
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


class TopToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in ("cook_top", "failed_work_items", "list_schedulers"):
            self.assertIn(expected, names)

    def test_every_tool_called(self) -> None:
        self.assertEqual(self.result["uncalled"], [])

    def test_generate_then_cook(self) -> None:
        self.assertEqual(self.result["generate"], {"uncooked": 3})
        cooked = self.result["cook_summarize"]
        self.assertEqual(cooked["totals"], {"cooked_success": 3})
        self.assertEqual(cooked["progress"], 100.0)
        self.assertFalse(cooked["has_next"])

    def test_work_item_info_reads_attributes_and_outputs(self) -> None:
        info = self.result["work_item_info"]
        self.assertEqual(info["state"], "cooked_success")
        self.assertEqual(info["square"], 4)
        self.assertEqual(info["label_text"], "item2")
        self.assertEqual(len(info["outputs"]), 1)
        self.assertTrue(info["outputs"][0].endswith("summary_2.json"))
        self.assertEqual(info["dependencies"], ["seed_items_3"])

    def test_failed_items_grouped_with_real_stderr(self) -> None:
        report = self.result["failed_work_items"]
        self.assertEqual(report["failed_count"], len(_scenario.FAILING))
        self.assertEqual(report["group_count"], 1)
        self.assertEqual(report["count"], len(_scenario.FAILING))
        self.assertEqual(report["indexes"], list(_scenario.FAILING))
        self.assertEqual(report["exit_code"], _scenario.EXIT_CODE)
        self.assertIn(_scenario.ERROR_TEXT, report["cause"])
        self.assertIn(_scenario.ERROR_TEXT, report["log_tail"])
        self.assertTrue(report["log_exists"])
        self.assertTrue(report["command_has_script"])
        self.assertIn("share one cause", report["common_cause"])
        self.assertIn("failed_work_items", self.result["cook_run_jobs"]["next"])

    def test_lookup_by_id(self) -> None:
        by_id = self.result["work_item_by_id"]
        self.assertEqual(by_id["state"], "cooked_fail")
        self.assertEqual(by_id["exit_code"], _scenario.EXIT_CODE)
        self.assertIn(by_id["index"], _scenario.FAILING)

    def test_status_counts_whole_network(self) -> None:
        status = self.result["top_status"]
        self.assertTrue(status["is_network"])
        # seed 3 + summarize 3 + run_jobs 5 (broken_script 는 예외로 항목이 지워진다)
        self.assertEqual(status["total"], 11)
        self.assertEqual(status["failed"], 2)
        self.assertEqual(status["nodes"], ["broken_script", "run_jobs", "seed_items", "summarize"])
        self.assertTrue(status["comment_key"])

    def test_locked_rop_hda_counted_once(self) -> None:
        # ropgeometry 는 안에 ropfetch1 을 품는다 - 네트워크가 그것까지 세면 두 배가 된다.
        rop = self.result["rop_hda"]
        self.assertEqual(rop["node_total"], 1)
        self.assertEqual(rop["network_total"], rop["node_total"])
        self.assertEqual(rop["network_rows"], ["write_box"])

    def test_in_process_exception_is_node_error(self) -> None:
        broken = self.result["broken"]
        self.assertEqual(broken["failed_count"], 0)
        self.assertEqual(broken["node_errors"], ["/obj/pdg_regression/broken_script"])
        self.assertTrue(broken["mentions"])

    def test_scheduler_slots(self) -> None:
        before = self.result["schedulers_before"]
        self.assertEqual(before["types"], ["localscheduler"])
        self.assertEqual(before["default"], "/obj/pdg_regression/localscheduler")
        after = self.result["schedulers_after"]
        self.assertTrue(after["default"])
        self.assertTrue(after["has_parms"])
        self.assertGreaterEqual(after["slots"], 1)

    def test_dirty_cancel_async(self) -> None:
        self.assertEqual(self.result["dirty_total"], 0)
        self.assertFalse(self.result["cancel_idle"]["was_cooking"])
        self.assertTrue(self.result["cancel_idle"]["note"])
        self.assertEqual(self.result["async_how"], "session_async")
        self.assertEqual(self.result["async_totals"], {"cooked_success": 3})

    def test_background_leaves_user_hip_alone(self) -> None:
        """백그라운드 실행은 사본을 읽힌다. 사용자 .hip 을 저장하지 않는다."""
        state = self.result["hip_untouched"]
        before, after = state["before"], state["after"]
        self.assertTrue(before["unsaved"], "시나리오가 세션을 더럽히지 못했습니다")
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["digest"], before["digest"])
        self.assertEqual(after["mtime_ns"], before["mtime_ns"])
        self.assertTrue(after["unsaved"], "\"저장 안 됨\" 상태가 사라졌습니다 - 씬이 저장됐습니다")
        self.assertFalse(after["backup_dir"], "$HIP/backup 사본이 사용자 폴더에 남았습니다")

    def test_background_job_contract(self) -> None:
        job_file = self.result["job_file"]
        self.assertTrue(job_file["exists"])
        self.assertTrue(job_file["prefix"])
        self.assertEqual(job_file["kind"], "top")
        self.assertEqual(job_file["pack"], "houdini_mcp_top")
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, job_file["keys"])
        background = self.result["background"]
        self.assertTrue(background["finished"], background["log_tail"])
        self.assertIsNone(background["error"], background["log_tail"])
        self.assertEqual(background["failed"], 2)
        self.assertEqual(background["progress"], 100.0)
        self.assertEqual(self.result["background_failures"], {"failed_count": 2, "group_count": 1})
        # base 의 job_status 가 요약을 실어 줄 수 있도록 레코드에 summary 경로가 있다.
        self.assertEqual(self.result["summary_path_field"], {"present": True, "readable": True})

    def test_schedulers_skip_locked_hda_internals(self) -> None:
        listed = self.result["hda_schedulers"]
        if listed is None:
            self.skipTest("labs::archive_project 가 없는 설치본")
        self.assertEqual(listed, ["/obj/sched_regression/localscheduler"])

    def test_background_status_and_cancel_live_in_base(self) -> None:
        """D5·D6: 백그라운드 상태·취소는 base 의 job_status / cancel_job 이 맡는다."""
        self.assertFalse(self.result["cook_top_has_job_arg"])
        self.assertFalse(self.result["top_status_has_job_arg"])
        self.assertIn("cancel_job", self.result["background_cancel_message"])

    def test_background_failures_honour_limit_and_tail(self) -> None:
        self.assertEqual(self.result["background_trimmed"], {"groups": 0, "groups_omitted": 1})
        self.assertLessEqual(self.result["background_tail_lines"], 2)

    def test_dead_job_without_summary_is_finished(self) -> None:
        dead = self.result["dead_job"]
        self.assertTrue(dead["finished"])
        self.assertIn("process exited without summary", dead["error"])
        self.assertIn("License not available", dead["log_tail"])
        self.assertIn("process exited without summary", dead["failures_error"])
        self.assertTrue(dead["failures_finished"])
        if sys.platform == "win32":
            self.assertTrue(self.result["reused_pid_finished"])

    def test_error_messages_say_what_to_do(self) -> None:
        messages = self.result["messages"]
        self.assertIn("pdg_regression", messages["not_top"])
        self.assertIn("list_schedulers", messages["scheduler"])
        self.assertIn("[0, 1, 2]", messages["bad_index"])
        self.assertIn("index=3", messages["both_missing"])
        self.assertIn("job", messages["no_target"])
        self.assertIn("cook_top(background=True)", messages["bad_job"])


if __name__ == "__main__":
    unittest.main()
