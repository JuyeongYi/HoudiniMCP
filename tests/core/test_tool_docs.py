"""모델이 받는 툴 설명의 회귀 테스트 (hython).

hython 을 서브프로세스로 띄워 scenario.py 를 돌린다. 시나리오는 저장소의 모든 팩을
등록하고 실제 MCP SDK 경로로 tools/list 를 뽑는다. 여기서 못 박는 것:

  - 툴 description 은 docstring 첫 문단이 아니라 **Args 절을 뺀 docstring 전체**다.
  - 모든 툴의 모든 인자가 inputSchema 에 description 을 갖는다(docstring Args 절에서 온다).
  - `typing.Literal` 인자는 스키마에 enum 으로 나간다.
  - registry.pack_status / tool_schema 가 base 와 맞춘 계약대로 돈다.
  - 서버 instructions 에 적힌 툴 이름이 실제로 등록돼 있다.

다른 팩이 Args 절을 채우는 중이면 인자 설명 테스트가 실패할 수 있다. 실패 메시지가
팩·툴·인자 목록을 준다.

실행:
    python -m pytest tests/core -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
TIMEOUT = 600


def _load_scenario():
    """scenario.py 를 이 테스트 전용 이름으로 읽는다(다른 팩의 scenario 와 섞이지 않게)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_core_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)
    env = dict(os.environ)
    env.pop("HOME", None)   # Git Bash 의 HOME 이 pref 디렉토리를 빗나가게 한다(harness 참고)
    env.pop("HOUDINI_MCP_PACKS", None)
    lib_dirs = [str(p) for p in sorted(REPO.glob(f"houdini_mcp*/python{tag}libs"))]
    if env.get("PYTHONPATH"):
        lib_dirs.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(lib_dirs)
    proc = subprocess.run(
        [str(hython_path(hfs)), str(Path(__file__).with_name("scenario.py")), str(REPO)],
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


class ToolDocsTest(unittest.TestCase):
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

    def test_every_example_tool_was_called(self) -> None:
        self.assertEqual(self.result["example_uncalled"], [])

    def test_description_is_whole_docstring_without_args(self) -> None:
        wrong = [
            name for name, tool in self.result["tools"].items()
            if tool["description"] != tool["expected_description"]
        ]
        self.assertEqual(wrong, [], "description 이 docstring 전체(Args 절 제외)가 아닌 툴")

    def test_description_has_no_args_section(self) -> None:
        leaked = [
            name for name, tool in self.result["tools"].items()
            if re.search(r"^Args:\s*$", tool["description"], re.M)
        ]
        self.assertEqual(leaked, [], "Args 절은 inputSchema 로 옮기고 description 에서 뺀다")

    def test_every_argument_has_a_description(self) -> None:
        missing = []
        for name, tool in sorted(self.result["tools"].items()):
            for arg, prop in tool["input_schema"].get("properties", {}).items():
                if not str(prop.get("description", "")).strip():
                    missing.append(f"{tool['pack']}.{name}({arg})")
        self.assertEqual(
            missing, [],
            "docstring Args 절에 설명이 없는 인자입니다. 각 툴 docstring 의 Args: 에 한 줄씩 적으세요.",
        )

    def test_literal_becomes_enum(self) -> None:
        kind = self.result["tools"]["hello_houdini"]["input_schema"]["properties"]["kind"]
        self.assertEqual(kind["enum"], ["info", "warning"])
        self.assertEqual(kind["default"], "info")

    def test_tool_schema_matches_server(self) -> None:
        differ = [name for name, same in self.result["tool_schema_matches"].items() if not same]
        self.assertEqual(differ, [])

    def test_unknown_tool_suggests_get_entries(self) -> None:
        self.assertIn("get_entries", self.result["unknown_tool_message"])

    def test_pack_status_contract(self) -> None:
        packs = {item["pack"]: item for item in self.result["packs"]}
        self.assertIn("houdini_mcp_example", packs)
        for item in packs.values():
            for key, kind in (("pack", str), ("modules", list), ("tools", list), ("failed", list)):
                self.assertIsInstance(item[key], kind, f"{item['pack']}.{key}")
            for failure in item["failed"]:
                self.assertEqual(set(failure), {"module", "error"})
        example = packs["houdini_mcp_example"]
        self.assertEqual(example["modules"], ["tools"])
        self.assertEqual(example["tools"], ["hello_houdini"])
        self.assertEqual(example["failed"], [])
        broken = {name: item["failed"] for name, item in packs.items() if item["failed"]}
        self.assertEqual(broken, {}, "로드에 실패한 모듈이 있습니다")

    def test_undoable_is_recorded(self) -> None:
        self.assertTrue(self.result["tools"]["create_node"]["undoable"])
        self.assertFalse(self.result["tools"]["hello_houdini"]["undoable"])  # 씬을 바꾸지 않는다

    def test_hello_failure_says_what_to_do(self) -> None:
        """hython 에는 UI 가 없다 - 다이얼로그 대신 GUI 세션에서 부르라고 알린다."""
        self.assertFalse(self.result["ui_available"])
        self.assertIn("needs a GUI Houdini session", self.result["hello_error"])
        self.assertIn("message is empty", self.result["hello_empty_error"])

    def test_instruction_tools_exist(self) -> None:
        """서버 instructions 가 부르는 툴 이름이 실제로 등록돼 있어야 한다."""
        text, names = _instructions()
        for name in names:
            self.assertIn(name, text, f"INSTRUCTION_TOOLS 의 {name} 이 INSTRUCTIONS 에 없다")
        missing = sorted(set(names) - set(self.result["tools"]))
        self.assertEqual(missing, [], "instructions 에 적었지만 등록되지 않은 툴")


def _instructions() -> tuple[str, tuple[str, ...]]:
    """server.py 의 INSTRUCTIONS 와 INSTRUCTION_TOOLS 를 AST 로 읽는다(import 하지 않는다)."""
    import ast

    libs = sorted(REPO.glob("houdini_mcp/python3.*libs"))[-1]
    tree = ast.parse((libs / "houdini_mcp" / "server.py").read_text(encoding="utf-8"))
    found: dict[str, object] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if getattr(target, "id", "") in ("INSTRUCTIONS", "INSTRUCTION_TOOLS"):
                    found[target.id] = ast.literal_eval(node.value)
    return str(found["INSTRUCTIONS"]), tuple(found["INSTRUCTION_TOOLS"])


if __name__ == "__main__":
    unittest.main()
