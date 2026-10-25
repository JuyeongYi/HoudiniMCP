"""Tool call logging/stats regression test. Runs with the system python, with neither Houdini nor the mcp SDK.

What is pinned down here:

  - ENABLE_HOUDINI_MCP_LOG is read once at import time. When it is off, adapter returns
    the tool function as is (zero cost) and configure attaches no handler.
  - adapter.bind leaves call / done / failed with structured fields (event, tool, args, elapsed_ms,
    error) - scripts/tool_stats.py depends on these fields.
  - observe.classify tells schema rejections and unregistered tools apart from the SDK 2.x error text
    format, and does not misjudge a ToolError raised by the adapter as a rejection.
  - ToolCallObserver records rejected calls as rejected.
  - tool_stats.aggregate yields uncalled tools, rejections and renamed names.
  - report_issue (core) records the model's problem report as event=feedback, the same report only once, and when logging
    is off it says it could not record. tool_stats collects them.

Run:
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

# ENABLED is an import-time constant. To test the adapter with logging on, turn it on before import.
_SAVED_ENABLE = os.environ.get("ENABLE_HOUDINI_MCP_LOG")
os.environ["ENABLE_HOUDINI_MCP_LOG"] = "1"

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "houdini_mcp" / "python3.13libs"))

from houdini_mcp import adapter, logs  # noqa: E402

if not logs.ENABLED:
    # Another test in the same pytest process (tests/core etc.) imported first with logging off.
    # ENABLED is an import-time constant, so reload logs and the adapter that reads it.
    import importlib

    logs = importlib.reload(logs)
    adapter = importlib.reload(adapter)

from houdini_mcp.adapter import bind  # noqa: E402

# It has been read, so restore it right away. If left, the hython scenarios the same pytest process launches later
# (tests/base etc.) inherit this value and write test calls into the user's real usage log (stats get polluted).
if _SAVED_ENABLE is None:
    os.environ.pop("ENABLE_HOUDINI_MCP_LOG", None)
else:
    os.environ["ENABLE_HOUDINI_MCP_LOG"] = _SAVED_ENABLE
from houdini_mcp import envflag, feedback  # noqa: E402
from houdini_mcp.observe import REASON_SCHEMA, REASON_UNKNOWN, ToolCallObserver, classify  # noqa: E402
from houdini_mcp.registry import AFFINITY_ANY, ToolRegistry, ToolSpec  # noqa: E402

SCHEMA_REJECTION = (
    "Error executing tool attrib_stats: 1 validation error for attrib_statsArguments\n"
    "name\n"
    "  Field required [type=missing, input_value={'path': '/obj/x', 'attribute': 'uv'}, input_type=dict]\n"
    "    For further information visit https://errors.pydantic.dev/2.13/v/missing"
)
"""Rejection message format actually received on 2026-09-22. If the SDK changes the format, this breaks first."""


def _load_tool_stats():
    path = REPO / "scripts" / "tool_stats.py"
    spec = importlib.util.spec_from_file_location("hmcp_tool_stats", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses looks up sys.modules[cls.__module__] when resolving string annotations.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _LogDir:
    """Reconfigure logs with a temporary log directory. When done, close the handlers and restore."""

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
        # The file handler must be closed for the temporary directory to be deleted on Windows.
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
                logs.get_tool_logger("x").info("ignored")
                self.assertFalse((Path(tmp) / logs.LOG_FILENAME).exists())
            finally:
                logs.configure(force=True)

    def test_unlogged_returns_the_function_itself(self) -> None:
        spec = _spec(_ok, "noop")
        self.assertIs(adapter._unlogged(spec, _ok), _ok)
        with mock.patch.object(adapter, "logged", adapter._unlogged), _LogDir() as log:
            bind(spec)(path="/obj")
            self.assertEqual(_lines(log), [])

    def test_only_0_and_1_are_flag_values(self) -> None:
        """On/off environment variables use only 0/1 (envflag). Other spellings read as the default (off here) and are recorded in INVALID."""
        with mock.patch.dict(os.environ, {logs.ENABLE_ENV: "1"}):
            self.assertTrue(logs._read_enabled())
        for value in ("0", ""):
            with mock.patch.dict(os.environ, {logs.ENABLE_ENV: value}):
                self.assertFalse(logs._read_enabled(), repr(value))
        for value in ("true", "ON", "yes"):
            envflag.INVALID.clear()
            with mock.patch.dict(os.environ, {logs.ENABLE_ENV: value}):
                self.assertFalse(logs._read_enabled(), value)
            self.assertEqual(envflag.INVALID, {logs.ENABLE_ENV: value})
        envflag.INVALID.clear()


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
            self.assertNotIn("/obj/geo1", json.dumps(event), "argument values are not left in the log")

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

    def test_values_are_logged_only_when_enabled(self) -> None:
        long_code = "x" * 500
        with mock.patch.object(adapter, "LOG_VALUES", True), _LogDir() as log:
            bind(_spec(_ok, "run_python"))(code=long_code, comment="why")
            call = [d for d in _lines(log) if d.get("tool") == "run_python" and d["event"] == "call"][0]
        self.assertEqual(call["values"]["comment"], "why")
        self.assertTrue(call["values"]["code"].endswith("... (500 chars)"))
        self.assertLess(len(call["values"]["code"]), 260)

    def test_activity_wrapper_keeps_the_result(self) -> None:
        spec = ToolSpec(name="activity_probe", fn=_ok, package="houdini_mcp_testpack")  # affinity main
        with mock.patch.object(adapter, "SHOW_ACTIVITY", True):
            self.assertEqual(bind(spec)(path="/obj"), "ok")  # without hou, the status bar is quietly skipped

    def test_signature_survives_the_layers(self) -> None:
        import inspect

        def tool(path: str, depth: int = 1) -> str:
            return path

        bound = bind(_spec(tool, "sig"))
        parameters = inspect.signature(bound).parameters
        self.assertEqual(list(parameters), ["path", "depth"])
        self.assertEqual(parameters["depth"].default, 1)
        self.assertIs(inspect.unwrap(bound), tool, "the __wrapped__ chain leads back to the original function")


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
        self.assertIs(returned, result, "the middleware does not change the result")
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
            # an old line without structured fields
            {"timestamp": "2026-09-21T10:00:00+09:00", "category": "tools.houdini_mcp_jev_judge", "msg": "call judge_render", "level": "info"},
            {"timestamp": "2026-09-21T10:00:01+09:00", "category": "tools.houdini_mcp_jev_judge", "msg": "failed judge_render", "level": "error",
             "exception": "Traceback ...\nRuntimeError: boom"},
            {"timestamp": "2026-09-21T10:00:02+09:00", "category": "server", "msg": "server started"},
        ]
        events = [stats_module.parse_event(d) for d in docs]
        stats = stats_module.aggregate([e for e in events if e is not None], registered)

        self.assertEqual(stats["totals"], {"registered": 3, "called": 1, "calls": 2, "failed": 1, "rejected": 1})
        self.assertEqual(stats["never_called"]["houdini_mcp_sop"], ["bevel"])
        self.assertEqual(stats["never_called"]["houdini_mcp_base"], [], "a tool that was only rejected is rejected_only, not uncalled")
        self.assertEqual(stats["rejected_only"], ["set_parms"])
        self.assertEqual(stats["tools"]["set_parms"]["missing"], {"parms": 1})
        self.assertEqual(stats["tools"]["set_parms"]["sent_args"], {"values": 1})
        self.assertEqual(stats["tools"]["node_info"]["p50_ms"], 12)
        self.assertEqual(stats["unregistered"], ["judge_render"])
        self.assertEqual(stats["tools"]["judge_render"]["errors"], {"RuntimeError": 1})
        self.assertEqual(stats["days"], {"2026-09-21": 1, "2026-09-22": 1})
        # the render ends without an exception and contains the key items
        text = stats_module.render(stats, top=5)
        self.assertIn("bevel", text)
        self.assertIn("set_parms", text)
        self.assertIn("judge_render", text)

    def test_aggregate_collects_feedback_reports(self) -> None:
        stats_module = _load_tool_stats()
        docs = [
            {"timestamp": "2026-10-06T10:00:00+09:00", "category": "feedback", "event": "feedback",
             "kind": "wrong_result", "about": "set_view", "summary": "Ortho view breaks set_view"},
            {"timestamp": "2026-10-06T10:01:00+09:00", "category": "feedback", "event": "feedback",
             "kind": "missing_tool", "about": None, "summary": "No tool to bake a camera"},
        ]
        stats = stats_module.aggregate(
            [e for e in (stats_module.parse_event(d) for d in docs) if e is not None], {"set_view": "houdini_mcp_base"}
        )
        self.assertEqual(stats["totals"]["calls"], 0, "a report does not count as a call")
        feedback_stats = stats["feedback"]
        self.assertEqual(feedback_stats["count"], 2)
        self.assertEqual(feedback_stats["by_kind"], {"wrong_result": 1, "missing_tool": 1})
        self.assertEqual(feedback_stats["by_tool"], {"set_view": 1, "(general)": 1})
        self.assertEqual(feedback_stats["reports"][0]["summary"], "No tool to bake a camera")  # newest first
        text = stats_module.render(stats, top=5)
        self.assertIn("report_issue", text)
        self.assertIn("Ortho view breaks set_view", text)

    def test_inventory_matches_source(self) -> None:
        stats_module = _load_tool_stats()
        tools = stats_module.inventory()
        self.assertIn("node_info", tools)
        self.assertEqual(tools["node_info"], "houdini_mcp_base")
        self.assertGreater(len(tools), 200)


class ReportIssueTest(unittest.TestCase):
    """report_issue - the core tool with which the model reports a problem in a tool itself."""

    def setUp(self) -> None:
        feedback._seen.clear()
        feedback._count = 0

    def test_report_is_logged_as_feedback_event(self) -> None:
        with _LogDir() as log, mock.patch.object(logs, "ENABLED", True):
            # This test process has no packs - use the name of a core tool that is always registered.
            result = feedback.report_issue(
                kind="unclear_doc", tool="describe_tool",
                summary="It did not say which package holds an unloaded tool",
                details="describe_tool('create_attributes') before load_package('sop')",
            )
            lines = [line for line in _lines(log) if line.get("event") == "feedback"]
        self.assertEqual(result, {"recorded": True, "kind": "unclear_doc", "tool": "describe_tool"})
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(line["category"], "feedback")
        self.assertEqual(line["kind"], "unclear_doc")
        self.assertEqual(line["about"], "describe_tool")
        self.assertTrue(line["about_known"])
        self.assertEqual(line["summary"], "It did not say which package holds an unloaded tool")
        self.assertIn("load_package", line["details"])

    def test_same_report_is_stored_once(self) -> None:
        with _LogDir() as log, mock.patch.object(logs, "ENABLED", True):
            first = feedback.report_issue(kind="bug", tool="set_view", summary="Fails on ortho views")
            again = feedback.report_issue(kind="bug", tool="set_view", summary="fails on ortho views ")
            count = sum(1 for line in _lines(log) if line.get("event") == "feedback")
        self.assertTrue(first["recorded"])
        self.assertEqual(again, {"recorded": False, "duplicate": True, "note": "Already reported in this session."})
        self.assertEqual(count, 1)

    def test_unknown_tool_is_noted_but_missing_tool_is_not(self) -> None:
        with _LogDir(), mock.patch.object(logs, "ENABLED", True):
            unknown = feedback.report_issue(kind="bug", tool="no_such_tool_xyz", summary="Something broke")
            missing = feedback.report_issue(kind="missing_tool", tool="bake_camera", summary="Need a camera baker")
        self.assertIn("No tool named 'no_such_tool_xyz'", unknown["note"])
        self.assertNotIn("note", missing)

    def test_empty_summary_says_what_to_write(self) -> None:
        with self.assertRaises(ValueError) as caught:
            feedback.report_issue(kind="bug", summary="   ")
        self.assertIn("one sentence", str(caught.exception))

    def test_logging_off_is_reported_back(self) -> None:
        with mock.patch.object(logs, "ENABLED", False):
            result = feedback.report_issue(kind="unclear_doc", tool="parm_info", summary="Arg names unclear")
        self.assertFalse(result["recorded"])
        self.assertIn("ENABLE_HOUDINI_MCP_LOG", result["reason"])

    def test_long_text_is_clipped(self) -> None:
        with _LogDir(), mock.patch.object(logs, "ENABLED", True):
            result = feedback.report_issue(kind="bug", summary="x" * 500, details="y" * 5000)
        self.assertEqual(result["truncated"], ["summary", "details"])


if __name__ == "__main__":
    unittest.main()
