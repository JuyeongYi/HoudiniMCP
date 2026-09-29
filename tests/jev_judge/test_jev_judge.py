"""houdini_mcp_jev_judge 게이트 회귀 테스트.

hython 서브프로세스로 scenario.py 를 돌린다. 네트워크와 키가 없어도 돈다 -
막히는지만 본다.

실행:
    python -m pytest tests/jev_judge -q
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
    """scenario.py 를 이 테스트 전용 이름으로 읽는다(tests/paths 의 주석 참고)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_judge_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_base", "houdini_mcp_jev_judge")

TIMEOUT = 300


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    env.pop("HOME", None)
    env.pop("ENABLE_TYPESAFE_API", None)
    env.pop("TYPESAFE_API_KEY", None)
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


class JudgeGateTest(unittest.TestCase):
    result: dict
    errors: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            data = _run_scenario()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = data["results"]
        cls.errors = data["errors"]

    def test_no_check_raised(self) -> None:
        self.assertEqual(self.errors, {})

    def test_tools_register_without_settings(self) -> None:
        """설정이 없어도 툴은 등록된다. 부를 때 막고, 없는 툴로 보이지 않는다."""
        self.assertEqual(
            self.result["registered"],
            ["ask_choice", "ask_noul", "ask_score", "suggest_node_type"],
        )

    def test_disabled_by_default(self) -> None:
        self.assertFalse(self.result["enabled_without_env"])
        self.assertTrue(self.result["enabled_with_flag"])

    def test_every_tool_blocked_without_flag(self) -> None:
        for key in ("ask_noul_blocked", "ask_choice_blocked", "ask_score_blocked",
                    "suggest_blocked"):
            with self.subTest(tool=key):
                self.assertIn("ENABLE_TYPESAFE_API", self.result[key])

    def test_blocked_without_key(self) -> None:
        self.assertIn("TYPESAFE_API_KEY", self.result["blocked_without_key"])

    def test_arguments_validated(self) -> None:
        self.assertIn("state", self.result["empty_state_rejected"])
        self.assertIn("pattern", self.result["unnarrowed_candidates_rejected"])

    def test_question_shape_validated(self) -> None:
        """틀린 질문 모양은 네트워크로 나가기 전에 걸리고, 어느 툴을 쓸지 알려 준다."""
        self.assertIn("question", self.result["empty_question_rejected"])
        self.assertIn("16", self.result["too_many_questions_rejected"])
        self.assertIn("ask_noul", self.result["single_option_rejected"])
        self.assertIn("ask_choice", self.result["single_level_rejected"])
        self.assertIn("description", self.result["unexplained_option_rejected"])


if __name__ == "__main__":
    unittest.main()
