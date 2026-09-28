"""houdini_mcp_vex 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 쿡한 결과가 기대한 값인지
검사한다. tests/sop, tests/package_order 와 같은 방식이다 - 시스템 python 으로도
돌아간다.

실행:
    python -m pytest tests/vex -q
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
    """scenario.py 를 이 테스트 전용 이름으로 읽는다.

    팩마다 tests/<팩>/scenario.py 를 두므로 `from scenario import ...` 로 읽으면
    먼저 읽힌 쪽이 sys.modules["scenario"] 를 차지한다(tests/sop 의 같은 주석
    참고 - rig/paths 테스트가 먼저 수집되며 실제로 겪은 문제다).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_vex_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_vex")
"""PYTHONPATH 에 올릴 패키지들. vex 팩은 완전히 독립이라 base 가 필요 없다."""

TIMEOUT = 600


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
        # 시나리오가 한국어 에러 메시지를 찍는다. 로케일 기본 코덱(Windows 한국어
        # 환경은 cp949)으로 읽으면 디코딩에서 깨진다.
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


class VexToolsTest(unittest.TestCase):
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

    def test_every_registered_tool_was_called(self) -> None:
        """등록만 되고 한 번도 불리지 않은 툴이 없어야 한다."""
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/vex/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_pack_no_longer_requires_base(self) -> None:
        """decisions 1: vex 는 base 없이도 등록된다(PACKAGES 에 base 가 없다)."""
        self.assertNotIn("houdini_mcp_base", PACKAGES)

    # ---- reference ------------------------------------------------------

    def test_vex_function_info_exact_match_has_help_summary(self) -> None:
        """vcc 시그니처 + 설치본 도움말 요약·인자 이름(SV-09)."""
        noise = self.result["noise_info"]
        self.assertEqual(noise["signature_count"], 8)
        self.assertIn("noise", noise["summary"].lower())
        self.assertIn("float noise(float pos)", noise["named_usages"])

    def test_vex_function_info_fuzzy_matches_carry_summary(self) -> None:
        matches = self.result["noise_fuzzy"]["matches"]
        self.assertGreater(len(matches), 5)
        self.assertTrue(any("summary" in m for m in matches))

    def test_search_vex_functions_finds_by_purpose(self) -> None:
        names = [r["name"] for r in self.result["search_noise"]["results"]]
        self.assertIn("curlnoise", names)

    def test_expression_function_info_exact_and_search(self) -> None:
        ch = self.result["expr_ch"]
        self.assertEqual(ch["name"], "ch")
        self.assertIn('ch("path")', ch["usages"])
        search = self.result["expr_search"]
        self.assertIn("clamp", [r["name"] for r in search["results"]])

    # ---- validate_vex (wrangle_attribs 흡수, X13) ------------------------

    def test_validate_vex_cross_checks_with_input_path(self) -> None:
        checked = self.result["validate_cross_check"]["cross_check"]
        self.assertEqual(checked["missing"][0]["name"], "nosuch")

    def test_validate_vex_static_analysis_survives_broken_code(self) -> None:
        """컴파일 실패해도 bindings 는 정적 분석으로 나온다(SV-17 opinput 인접 요구사항)."""
        self.assertFalse(self.result["validate_broken_ok"])
        self.assertEqual(self.result["validate_broken_error_line"], 1)

    # ---- create_wrangle / update_wrangle ---------------------------------

    def test_create_wrangle_creates_channel_parm(self) -> None:
        """SV-10: ch() 호출마다 스페어 파라미터가 자동 생성된다."""
        created = self.result["wrangle_created"]["channel_parms"]["created"]
        self.assertEqual(created, ["height"])

    def test_create_wrangle_cross_checks_opinput_binding(self) -> None:
        """두 번째 입력의 opinput1_P 가 그 입력의 어트리뷰트와 대조된다."""
        matched_names = [
            (m.get("binding"), m["found_in"])
            for m in self.result["wrangle_created"]["cross_check"]["matched"]
        ]
        self.assertIn(("opinput1_P", "point"), matched_names)

    def test_create_wrangle_reports_attrib_summary(self) -> None:
        """SV-12: 쓴 어트리뷰트마다 min/max/mean 요약이 붙는다."""
        self.assertEqual(
            set(self.result["wrangle_created"]["attrib_summary_keys"]), {"Cd", "P"}
        )

    def test_create_wrangle_rejects_broken_code_without_creating_node(self) -> None:
        message = self.result["reject_message"]
        self.assertIn("1행", message)
        self.assertTrue(self.result["broken_wrangle_absent"])

    def test_create_wrangle_requires_comment(self) -> None:
        self.assertIn("comment", self.result["comment_required_message"])

    def test_update_wrangle_does_not_recreate_existing_channel_parm(self) -> None:
        """같은 타입의 채널 파라미터가 이미 있으면 다시 만들지 않는다."""
        self.assertEqual(self.result["wrangle_updated"]["channel_parms"]["created"], [])

    def test_diagnose_wrangle_reports_clean_summary(self) -> None:
        self.assertIn("문제 없습니다", self.result["diagnose_summary"])

    def test_list_wrangles_finds_the_created_wrangle(self) -> None:
        self.assertGreaterEqual(self.result["list_wrangles_count"], 1)

    # ---- diagnose_opencl --------------------------------------------------

    def test_diagnose_opencl_catches_default_empty_binding(self) -> None:
        """OpenCL SOP 의 기본 빈 Bindings 항목을 정확히 짚는다(hair.md 실측과 일치)."""
        report = self.result["opencl_empty_bindings"]
        self.assertIn("Binding named ''", report["errors"][0])
        self.assertIn("Bindings", report["summary"])
        self.assertTrue(report["bindings_multiparm"][0]["empty_name"])

    def test_diagnose_opencl_working_kernel_has_no_errors(self) -> None:
        report = self.result["opencl_working"]
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["binds"][0]["name"], "P")


if __name__ == "__main__":
    unittest.main()
