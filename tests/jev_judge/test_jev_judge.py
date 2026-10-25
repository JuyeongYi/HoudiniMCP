"""houdini_mcp_jev_judge gate regression test.

Runs scenario.py in a hython subprocess. It runs even without network and key -
it only checks that it is blocked.

Run:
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
    """Load scenario.py under a name dedicated to this test (see the comment in tests/paths)."""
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
        f"The scenario produced no result (exit {proc.returncode}).\n"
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
        """Tools are registered even without settings. It blocks when called, and does not look like a missing tool."""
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
        """A wrong question shape is caught before going out to the network, and says which tool to use."""
        self.assertIn("question", self.result["empty_question_rejected"])
        self.assertIn("16", self.result["too_many_questions_rejected"])
        self.assertIn("ask_noul", self.result["single_option_rejected"])
        self.assertIn("ask_choice", self.result["single_level_rejected"])
        self.assertIn("description", self.result["unexplained_option_rejected"])


if __name__ == "__main__":
    unittest.main()
