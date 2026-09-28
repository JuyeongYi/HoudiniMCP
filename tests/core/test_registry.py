"""레지스트리·docstring 파서 단위 테스트. Houdini 도 mcp SDK 도 없이 시스템 python 으로 돈다.

여기서 못 박는 것:

  - docstrings.parse 가 요약(첫 문단), Args 를 뺀 본문, 인자별 설명을 나눈다.
  - @tool 이 Args 를 뺀 docstring 전체를 description 으로, Args 를 arg_docs 로 담는다.
  - @undoable 표식이 ToolSpec.undoable 로 이어진다.
  - register_pack 이 pack_status 에 모듈·실패(module, error)를 남기고,
    HOUDINI_MCP_PACKS 로 팩을 거를 수 있다.
  - tool_schema 가 없는 이름에 KeyError 를, 있는 이름에 계약 키를 준다.

실행:
    python -m pytest tests/core -q
"""

from __future__ import annotations

import os
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from typing import Literal

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(sorted(REPO.glob("houdini_mcp/python3.*libs"))[-1]))

from houdini_mcp import docstrings, registry  # noqa: E402
from houdini_mcp.pack import PACKS_ENV, register_pack  # noqa: E402
from houdini_mcp.undo import undoable  # noqa: E402

DOC = '''요약 한 줄.
이어지는 요약.

본문 문단. 언제 쓰는지.

Args:
    path: 노드 경로.
    mode (str): 모드. 여러 줄로
        이어진다.

Returns:
    결과 dict.
'''


class DocstringsTest(unittest.TestCase):
    def test_parse_splits_summary_body_and_args(self) -> None:
        parsed = docstrings.parse(DOC)
        self.assertEqual(parsed.summary, "요약 한 줄. 이어지는 요약.")
        self.assertEqual(parsed.args, {"path": "노드 경로.", "mode": "모드. 여러 줄로 이어진다."})
        self.assertNotIn("Args:", parsed.description)
        self.assertNotIn("노드 경로", parsed.description)
        self.assertIn("본문 문단", parsed.description)
        self.assertIn("Returns:", parsed.description)
        self.assertNotIn("\n\n\n", parsed.description)

    def test_inline_args_word_is_not_a_section(self) -> None:
        doc = "요약.\n\n인자는 Args: 절에 적는다.\n"
        self.assertEqual(docstrings.parse_args(doc), {})
        self.assertIn("Args: 절", docstrings.strip_args(doc))

    def test_indented_raw_docstring_is_cleaned(self) -> None:
        def fn(path: str) -> None:
            """요약.

            Args:
                path: 경로.
            """

        self.assertEqual(docstrings.parse(fn.__doc__).args, {"path": "경로."})


class RegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.names: list[str] = []

    def tearDown(self) -> None:
        for name in self.names:
            registry.get_registry().unregister(name)

    def _tool(self, fn, **kwargs):
        self.names.append(kwargs.get("name") or fn.__name__)
        return registry.tool(**kwargs)(fn)

    def test_tool_keeps_whole_docstring_and_arg_docs(self) -> None:
        def zz_core_probe(path: str, mode: Literal["a", "b"] = "a") -> str:
            return path

        zz_core_probe.__doc__ = DOC
        self._tool(zz_core_probe, affinity="any")
        spec = registry.get_registry().get("zz_core_probe")
        self.assertEqual(spec.summary, "요약 한 줄. 이어지는 요약.")
        self.assertIn("본문 문단", spec.description)
        self.assertEqual(set(spec.arg_docs), {"path", "mode"})
        self.assertFalse(spec.undoable)

        schema = registry.tool_schema("zz_core_probe")
        self.assertEqual(
            set(schema) >= {"name", "description", "input_schema", "pack"}, True
        )
        props = schema["input_schema"]["properties"]
        self.assertEqual(props["path"]["description"], "노드 경로.")
        self.assertEqual(schema["input_schema"]["required"], ["path"])

    def test_undoable_marker_reaches_spec(self) -> None:
        def zz_core_undo(path: str) -> None:
            """요약.

            Args:
                path: 경로.
            """

        self._tool(undoable("Core probe")(zz_core_undo))
        self.assertTrue(registry.get_registry().get("zz_core_undo").undoable)

    def test_unknown_tool_raises_keyerror_with_hint(self) -> None:
        with self.assertRaises(KeyError) as ctx:
            registry.tool_schema("zz_no_such_tool")
        self.assertIn("list_packs", str(ctx.exception))


class RegisterPackTest(unittest.TestCase):
    """임시 패키지를 sys.path 에 올려 register_pack 의 기록을 본다."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        pkg = root / "zz_core_pack"
        pkg.mkdir()
        (pkg / "__init__.py").write_text(
            '"""시험용 팩.\n\n둘째 문단."""\nTOOL_MODULES = ("good", "bad")\n', encoding="utf-8"
        )
        (pkg / "good.py").write_text(
            textwrap.dedent(
                '''
                from houdini_mcp import tool

                @tool(affinity="any")
                def zz_core_good(x: int) -> int:
                    """요약.

                    Args:
                        x: 값.
                    """
                    return x
                '''
            ),
            encoding="utf-8",
        )
        (pkg / "bad.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
        sys.path.insert(0, str(root))
        self.saved_env = os.environ.pop(PACKS_ENV, None)

    def tearDown(self) -> None:
        registry.get_registry().unregister("zz_core_good")
        for name in [m for m in sys.modules if m.startswith("zz_core_pack")]:
            del sys.modules[name]
        sys.path.remove(self.tmp.name)
        self.tmp.cleanup()
        if self.saved_env is not None:
            os.environ[PACKS_ENV] = self.saved_env
        else:
            os.environ.pop(PACKS_ENV, None)

    def _status(self) -> dict:
        return {item["pack"]: item for item in registry.pack_status()}["zz_core_pack"]

    def test_records_modules_tools_and_failures(self) -> None:
        self.assertEqual(register_pack("zz_core_pack"), ["zz_core_good"])
        status = self._status()
        self.assertEqual(status["modules"], ["good", "bad"])
        self.assertEqual(status["tools"], ["zz_core_good"])
        self.assertEqual(len(status["failed"]), 1)
        self.assertEqual(status["failed"][0]["module"], "bad")
        self.assertIn("RuntimeError: boom", status["failed"][0]["error"])
        self.assertEqual(status["summary"], "시험용 팩.")
        self.assertTrue(status["enabled"])

    def test_packs_env_filters(self) -> None:
        os.environ[PACKS_ENV] = "base, sop"
        self.assertEqual(register_pack("zz_core_pack"), [])
        self.assertFalse(self._status()["enabled"])
        os.environ[PACKS_ENV] = "zz_core_pack"
        self.assertEqual(register_pack("zz_core_pack"), ["zz_core_good"])


if __name__ == "__main__":
    unittest.main()
