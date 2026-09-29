"""툴 호출 로깅·통계 회귀 테스트. Houdini 도 mcp SDK 도 없이 시스템 python 으로 돈다.

여기서 못 박는 것:

  - ENABLE_HOUDINI_MCP_LOG 는 import 시점에 한 번 읽힌다. 꺼져 있으면 adapter 는
    툴 함수를 그대로 돌려주고(비용 0) configure 는 핸들러를 달지 않는다.
  - adapter.bind 가 call / done / failed 를 구조화 필드(event, tool, args, elapsed_ms,
    error)와 함께 남긴다 - scripts/tool_stats.py 가 이 필드에 의존한다.
  - observe.classify 가 SDK 2.x 의 오류 텍스트 형식으로 스키마 거부·미등록 툴을
    가르고, 어댑터가 올린 ToolError 는 거부로 오판하지 않는다.
  - ToolCallObserver 가 거부된 호출을 rejected 로 남긴다.
  - tool_stats.aggregate 가 미호출 툴·거부·개명된 이름을 낸다.

실행:
    python -m pytest tests/logging -q
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# ENABLED 는 import 시점 상수다. 로깅이 켜진 상태의 어댑터를 시험하려면 import 전에 켠다.
os.environ["ENABLE_HOUDINI_MCP_LOG"] = "1"

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "houdini_mcp" / "python3.13libs"))

from houdini_mcp import adapter, logs  # noqa: E402

if not logs.ENABLED:
    # 같은 pytest 프로세스에서 다른 테스트(tests/core 등)가 로깅이 꺼진 채로 먼저 import
    # 했다. ENABLED 는 import 시점 상수이므로 logs 와 그것을 읽는 adapter 를 다시 읽는다.
    import importlib

    logs = importlib.reload(logs)
    adapter = importlib.reload(adapter)

from houdini_mcp.adapter import bind  # noqa: E402
from houdini_mcp.observe import REASON_SCHEMA, REASON_UNKNOWN, ToolCallObserver, classify  # noqa: E402
from houdini_mcp.registry import AFFINITY_ANY, ToolRegistry, ToolSpec  # noqa: E402

SCHEMA_REJECTION = (
    "Error executing tool attrib_stats: 1 validation error for attrib_statsArguments\n"
    "name\n"
    "  Field required [type=missing, input_value={'path': '/obj/x', 'attribute': 'uv'}, input_type=dict]\n"
    "    For further information visit https://errors.pydantic.dev/2.13/v/missing"
)
"""2026-09-22 에 실제로 받은 거부 메시지 형식. SDK 가 형식을 바꾸면 여기서 먼저 깨진다."""


def _load_tool_stats():
    path = REPO / "scripts" / "tool_stats.py"
    spec = importlib.util.spec_from_file_location("hmcp_tool_stats", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses 가 문자열 애너테이션을 풀 때 sys.modules[cls.__module__] 를 찾는다.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _LogDir:
    """임시 로그 디렉토리로 logs 를 다시 설정한다. 끝나면 핸들러를 닫고 원래대로."""

    def __init__(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.saved: str | None = None

    def __enter__(self) -> Path:
        self.saved = os.environ.get("HOUDINI_MCP_LOG_DIR")
        os.environ["HOUDINI_MCP_LOG_DIR"] = self.tmp.name
        logs.configure(force=True)
        return Path(self.tmp.name) / logs.LOG_FILENAME

    def __exit__(self, *_: object) -> None:
        if self.saved is None:
            os.environ.pop("HOUDINI_MCP_LOG_DIR", None)
        else:
            os.environ["HOUDINI_MCP_LOG_DIR"] = self.saved
        # 파일 핸들러를 닫아야 Windows 에서 임시 디렉토리가 지워진다.
        logs.configure(force=True)
        self.tmp.cleanup()


def _lines(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _spec(fn, name: str, package: str = "houdini_mcp_testpack") -> ToolSpec:
    return ToolSpec(name=name, fn=fn, affinity=AFFINITY_ANY, package=package)


def _ok(**_kwargs):
    return "ok"


class GateTest(unittest.TestCase):
    def test_enabled_at_import_selects_the_logged_layer(self) -> None:
        self.assertTrue(logs.ENABLED)
        self.assertIs(adapter.logged, adapter._logged)

    def test_disabled_configure_installs_no_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(logs, "ENABLED", False), \
                mock.patch.dict(os.environ, {"HOUDINI_MCP_LOG_DIR": tmp}):
            try:
                self.assertIsNone(logs.configure(force=True))
                root = logging.getLogger(logs.ROOT_NAME)
                self.assertTrue(all(isinstance(h, logging.NullHandler) for h in root.handlers))
                logs.get_tool_logger("x").info("무시된다")
                self.assertFalse((Path(tmp) / logs.LOG_FILENAME).exists())
            finally:
                logs.configure(force=True)

    def test_unlogged_returns_the_function_itself(self) -> None:
        spec = _spec(_ok, "noop")
        self.assertIs(adapter._unlogged(spec, _ok), _ok)
        with mock.patch.object(adapter, "logged", adapter._unlogged), _LogDir() as log:
            bind(spec)(path="/obj")
            self.assertEqual(_lines(log), [])

    def test_truthy_spellings(self) -> None:
        for value in ("1", "true", "ON", "yes"):
            with mock.patch.dict(os.environ, {logs.ENABLE_ENV: value}):
                self.assertTrue(logs._read_enabled(), value)
        for value in ("0", "", "off"):
            with mock.patch.dict(os.environ, {logs.ENABLE_ENV: value}):
                self.assertFalse(logs._read_enabled(), repr(value))


class AdapterLogTest(unittest.TestCase):
    def test_call_and_done_carry_fields(self) -> None:
        with _LogDir() as log:
            self.assertEqual(bind(_spec(_ok, "node_info"))(path="/obj/geo1", depth=2), "ok")
            events = [d for d in _lines(log) if d.get("tool") == "node_info"]
        self.assertEqual([e["event"] for e in events], ["call", "done"])
        self.assertEqual(events[0]["args"], ["depth", "path"])
        self.assertEqual(events[0]["category"], "tools.houdini_mcp_testpack")
        self.assertEqual(events[0]["msg"], "call node_info")
        self.assertIsInstance(events[1]["elapsed_ms"], int)
        for event in events:
            self.assertNotIn("/obj/geo1", json.dumps(event), "인자 값은 로그에 남기지 않는다")

    def test_failed_records_original_error_type(self) -> None:
        def boom(**_kwargs):
            raise ValueError("'t' is a vector parameter")

        with _LogDir() as log:
            with self.assertRaises(ValueError):
                bind(_spec(boom, "set_parms"))(path="/obj", parms={})
            events = [d for d in _lines(log) if d.get("tool") == "set_parms"]
        self.assertEqual([e["event"] for e in events], ["call", "failed"])
        self.assertEqual(events[1]["error"], "ValueError")
        self.assertEqual(events[1]["level"], "error")
        self.assertIn("Traceback", events[1]["exception"])
        self.assertIsInstance(events[1]["elapsed_ms"], int)

    def test_signature_survives_the_layers(self) -> None:
        import inspect

        def tool(path: str, depth: int = 1) -> str:
            return path

        bound = bind(_spec(tool, "sig"))
        parameters = inspect.signature(bound).parameters
        self.assertEqual(list(parameters), ["path", "depth"])
        self.assertEqual(parameters["depth"].default, 1)
        self.assertIs(inspect.unwrap(bound), tool, "__wrapped__ 사슬이 원래 함수까지 이어진다")


class ClassifyTest(unittest.TestCase):
    def test_schema_rejection_lists_missing_fields(self) -> None:
        self.assertEqual(classify(SCHEMA_REJECTION), (REASON_SCHEMA, ["name"]))

    def test_several_missing_fields(self) -> None:
        text = (
            "Error executing tool image_sequence_report: 3 validation errors for image_sequence_reportArguments\n"
            "path\n  Field required [type=missing]\n"
            "start\n  Field required [type=missing]\n"
            "end\n  Field required [type=missing]\n"
            "    For further information visit https://errors.pydantic.dev/2.13/v/missing"
        )
        self.assertEqual(classify(text), (REASON_SCHEMA, ["path", "start", "end"]))

    def test_unknown_tool(self) -> None:
        self.assertEqual(classify("Unknown tool: judge_render"), (REASON_UNKNOWN, []))

    def test_adapter_tool_error_is_not_a_rejection(self) -> None:
        self.assertIsNone(classify("Error executing tool set_parms: ValueError: 't' is a vector parameter"))
        self.assertIsNone(classify("Error executing tool run_python: MainThreadTimeout: Houdini's main thread did not run 'x' within 120.0 s"))


class ObserverTest(unittest.TestCase):
    @staticmethod
    def _run(observer: ToolCallObserver, ctx: SimpleNamespace, result) -> object:
        async def call_next(_ctx):
            return result

        return asyncio.run(observer(ctx, call_next))

    def test_rejected_call_is_logged_under_its_pack(self) -> None:
        registry = ToolRegistry()
        registry.register(_spec(_ok, "attrib_stats", package="houdini_mcp_base"))
        observer = ToolCallObserver(registry)
        ctx = SimpleNamespace(method="tools/call", params={"name": "attrib_stats", "arguments": {"path": "/obj/x", "attribute": "uv"}})
        result = {"isError": True, "content": [{"type": "text", "text": SCHEMA_REJECTION}]}
        with _LogDir() as log:
            returned = self._run(observer, ctx, result)
            events = _lines(log)
        self.assertIs(returned, result, "미들웨어는 결과를 바꾸지 않는다")
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["event"], "rejected")
        self.assertEqual(event["reason"], REASON_SCHEMA)
        self.assertEqual(event["args"], ["attribute", "path"])
        self.assertEqual(event["missing"], ["name"])
        self.assertEqual(event["category"], "tools.houdini_mcp_base")
        self.assertEqual(event["level"], "warn")

    def test_tool_failures_and_successes_are_left_to_the_adapter(self) -> None:
        observer = ToolCallObserver(ToolRegistry())
        ctx = SimpleNamespace(method="tools/call", params={"name": "set_parms", "arguments": {}})
        failure = {"isError": True, "content": [{"type": "text", "text": "Error executing tool set_parms: ValueError: x"}]}
        success = SimpleNamespace(is_error=False, content=[SimpleNamespace(text="ok")])
        with _LogDir() as log:
            self._run(observer, ctx, failure)
            self._run(observer, ctx, success)
            self._run(observer, SimpleNamespace(method="tools/list", params=None), {"tools": []})
            self.assertEqual(_lines(log), [])


class StatsTest(unittest.TestCase):
    def test_aggregate_reports_never_called_rejected_and_renamed(self) -> None:
        stats_module = _load_tool_stats()
        registered = {"node_info": "houdini_mcp_base", "set_parms": "houdini_mcp_base", "bevel": "houdini_mcp_sop"}
        docs = [
            {"timestamp": "2026-09-22T10:00:00+09:00", "category": "tools.houdini_mcp_base", "event": "call", "tool": "node_info", "args": ["path"]},
            {"timestamp": "2026-09-22T10:00:01+09:00", "category": "tools.houdini_mcp_base", "event": "done", "tool": "node_info", "elapsed_ms": 12},
            {"timestamp": "2026-09-22T10:00:02+09:00", "category": "tools.houdini_mcp_base", "event": "rejected", "tool": "set_parms",
             "reason": "schema", "args": ["values"], "missing": ["parms"]},
            # 구조화 필드가 없는 옛 줄
            {"timestamp": "2026-09-21T10:00:00+09:00", "category": "tools.houdini_mcp_jev_judge", "msg": "call judge_render", "level": "info"},
            {"timestamp": "2026-09-21T10:00:01+09:00", "category": "tools.houdini_mcp_jev_judge", "msg": "failed judge_render", "level": "error",
             "exception": "Traceback ...\nRuntimeError: boom"},
            {"timestamp": "2026-09-21T10:00:02+09:00", "category": "server", "msg": "서버 시작"},
        ]
        events = [stats_module.parse_event(d) for d in docs]
        stats = stats_module.aggregate([e for e in events if e is not None], registered)

        self.assertEqual(stats["totals"], {"registered": 3, "called": 1, "calls": 2, "failed": 1, "rejected": 1})
        self.assertEqual(stats["never_called"]["houdini_mcp_sop"], ["bevel"])
        self.assertEqual(stats["never_called"]["houdini_mcp_base"], [], "거부만 된 툴은 미호출이 아니라 rejected_only 다")
        self.assertEqual(stats["rejected_only"], ["set_parms"])
        self.assertEqual(stats["tools"]["set_parms"]["missing"], {"parms": 1})
        self.assertEqual(stats["tools"]["set_parms"]["sent_args"], {"values": 1})
        self.assertEqual(stats["tools"]["node_info"]["p50_ms"], 12)
        self.assertEqual(stats["unregistered"], ["judge_render"])
        self.assertEqual(stats["tools"]["judge_render"]["errors"], {"RuntimeError": 1})
        self.assertEqual(stats["days"], {"2026-09-21": 1, "2026-09-22": 1})
        # 렌더가 예외 없이 끝나고 핵심 항목을 담는다
        text = stats_module.render(stats, top=5)
        self.assertIn("bevel", text)
        self.assertIn("set_parms", text)
        self.assertIn("judge_render", text)

    def test_inventory_matches_source(self) -> None:
        stats_module = _load_tool_stats()
        tools = stats_module.inventory()
        self.assertIn("node_info", tools)
        self.assertEqual(tools["node_info"], "houdini_mcp_base")
        self.assertGreater(len(tools), 200)


if __name__ == "__main__":
    unittest.main()
