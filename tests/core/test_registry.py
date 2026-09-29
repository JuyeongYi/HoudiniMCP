"""레지스트리·docstring 파서 단위 테스트. Houdini 도 mcp SDK 도 없이 시스템 python 으로 돈다.

여기서 못 박는 것:

  - docstrings.parse 가 요약(첫 문단), Args 를 뺀 본문, 인자별 설명을 나눈다.
  - @tool 이 Args 를 뺀 docstring 전체를 description 으로, Args 를 arg_docs 로 담는다.
  - @undoable 표식이 ToolSpec.undoable 로 이어진다.
  - register_pack 은 엔트리(키·설명·정적 툴 목록)만 남기고 툴을 올리지 않는다.
    load/unload 로 올리고 내리며, 상한(HOUDINI_MCP_MAX_PACKAGES)과 미리 올리기
    (HOUDINI_MCP_PRELOAD), 상시 로드 팩을 지킨다. 깨진 모듈은 failed 에 남는다.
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
from houdini_mcp import pack  # noqa: E402
from houdini_mcp.pack import MAX_ENV, PRELOAD_ENV, register_pack  # noqa: E402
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
        self.assertIn("get_entries", str(ctx.exception))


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
        self.saved_env = {key: os.environ.pop(key, None) for key in (MAX_ENV, PRELOAD_ENV)}

    def tearDown(self) -> None:
        registry.get_registry().unregister("zz_core_good")
        registry._PACKS.pop("zz_core_pack", None)  # 다음 테스트가 '올라가 있던 팩' 으로 이어받지 않게
        for name in [m for m in sys.modules if m.startswith("zz_core_pack")]:
            del sys.modules[name]
        sys.path.remove(self.tmp.name)
        self.tmp.cleanup()
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _status(self) -> dict:
        return {item["pack"]: item for item in registry.pack_status()}["zz_core_pack"]

    def test_register_only_records_an_entry(self) -> None:
        self.assertEqual(register_pack("zz_core_pack"), [])
        status = self._status()
        self.assertFalse(status["loaded"])
        self.assertEqual(status["key"], "zz_core_pack")
        self.assertEqual(status["modules"], ["good", "bad"])
        # 올리기 전에도 소스에서 읽은 툴 목록이 보인다.
        self.assertEqual(status["tools"], ["zz_core_good"])
        self.assertEqual(status["summary"], "시험용 팩.")
        self.assertNotIn("zz_core_good", registry.get_registry())

    def test_load_unload_and_reload(self) -> None:
        register_pack("zz_core_pack")
        loaded = pack.load("zz_core_pack")
        self.assertEqual([t["name"] for t in loaded["tools"]], ["zz_core_good"])
        self.assertIn("zz_core_good", registry.get_registry())
        status = self._status()
        self.assertTrue(status["loaded"])
        self.assertEqual(status["failed"][0]["module"], "bad")
        self.assertIn("RuntimeError: boom", status["failed"][0]["error"])
        self.assertTrue(pack.load("zz_core_pack")["already_loaded"])

        unloaded = pack.unload("zz_core_pack")
        self.assertEqual(unloaded["unloaded"], ["zz_core_good"])
        self.assertNotIn("zz_core_good", registry.get_registry())
        pack.load("zz_core_pack")  # 다시 올릴 때는 import 없이 되돌린다
        self.assertIn("zz_core_good", registry.get_registry())
        pack.unload("zz_core_pack")

    def test_limit_refuses_and_names_loaded_packages(self) -> None:
        register_pack("zz_core_pack")
        os.environ[MAX_ENV] = "0"
        with self.assertRaises(ValueError) as ctx:
            pack.load("zz_core_pack")
        self.assertIn("unload_package", str(ctx.exception))
        self.assertNotIn("zz_core_good", registry.get_registry())

    def test_preload_env_loads_at_registration(self) -> None:
        os.environ[PRELOAD_ENV] = "zz_core_pack"
        self.assertEqual(register_pack("zz_core_pack"), ["zz_core_good"])
        pack.unload("zz_core_pack")

    def test_always_loaded_cannot_be_unloaded(self) -> None:
        saved = pack.ALWAYS_LOADED
        pack.ALWAYS_LOADED = ("zz_core_pack",)
        try:
            self.assertEqual(register_pack("zz_core_pack"), ["zz_core_good"])
            with self.assertRaises(ValueError) as ctx:
                pack.unload("zz_core_pack")
            self.assertIn("always loaded", str(ctx.exception))
        finally:
            pack.ALWAYS_LOADED = saved

    def test_unknown_package_lists_keys(self) -> None:
        register_pack("zz_core_pack")
        with self.assertRaises(ValueError) as ctx:
            pack.load("zz_core_pak")
        self.assertIn("zz_core_pack", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
