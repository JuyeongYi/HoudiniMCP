"""Regression test for the tool descriptions the model receives (hython).

Launches hython as a subprocess and runs scenario.py. The scenario registers every pack in the repository
and extracts tools/list through the real MCP SDK path. What is pinned here:

  - A tool description is not the first paragraph of the docstring but **the whole docstring minus the Args section**.
  - Every argument of every tool has a description in inputSchema (it comes from the docstring Args section).
  - `typing.Literal` arguments go out as an enum in the schema.
  - registry.pack_status / tool_schema work to the contract agreed with base.
  - The tool names written in the server instructions are actually registered.
  - The packs' skills are served through the Skills extension (the files themselves are checked in test_skills.py).

If another pack is in the middle of filling in its Args sections, the argument description test may fail. The failure message
gives the list of packs, tools and arguments.

Run:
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
    """Read scenario.py under a name dedicated to this test (so it does not mix with other packs' scenario)."""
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
    env.pop("HOME", None)   # keeps Git Bash's HOME from missing the pref directory (see harness)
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
        f"The scenario produced no result (exit {proc.returncode}).\n"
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
        self.assertEqual(wrong, [], "Tools whose description is not the whole docstring (minus the Args section)")

    def test_description_has_no_args_section(self) -> None:
        leaked = [
            name for name, tool in self.result["tools"].items()
            if re.search(r"^Args:\s*$", tool["description"], re.M)
        ]
        self.assertEqual(leaked, [], "The Args section is moved to inputSchema and removed from description")

    def test_every_argument_has_a_description(self) -> None:
        missing = []
        for name, tool in sorted(self.result["tools"].items()):
            for arg, prop in tool["input_schema"].get("properties", {}).items():
                if not str(prop.get("description", "")).strip():
                    missing.append(f"{tool['pack']}.{name}({arg})")
        self.assertEqual(
            missing, [],
            "Arguments with no description in the docstring Args section. Add one line each in the Args: of every tool docstring.",
        )

    def test_literal_becomes_enum(self) -> None:
        kind = self.result["tools"]["hello_houdini"]["input_schema"]["properties"]["kind"]
        self.assertEqual(kind["enum"], ["info", "warning"])
        self.assertEqual(kind["default"], "info")

    def test_only_this_computer_can_call(self) -> None:
        """Blocking external calls (localonly.py): accept only loopback requests, reject other addresses, Hosts and Origins."""
        status = self.result["http"]
        self.assertEqual(status["loopback"], 200)
        self.assertEqual(status["remote_client"], 403)  # LocalOnlyGate
        self.assertEqual(status["evil_host"], 421)  # SDK DNS rebinding protection
        self.assertEqual(status["evil_origin"], 403)  # SDK - the path where a web page calls through the browser

    def test_protocol_2026_07_28(self) -> None:
        """The stateless protocol Claude Code CLI uses: same Host/Origin checks, instructions and list changes still arrive."""
        modern = self.result["modern"]
        self.assertEqual(modern["discover"], 200)
        self.assertEqual(modern["tools_list"], 200)
        self.assertEqual(modern["tools_list_count"], len(self.result["tools"]))
        self.assertEqual(modern["evil_host"], 421)
        self.assertEqual(modern["evil_origin"], 403)
        # There is no initialize any more, so server/discover is the only place the instructions travel.
        self.assertTrue(modern["discover_instructions"])
        self.assertTrue(modern["discover_tools_list_changed"])
        # load_package reaches subscriptions/listen streams through the SDK subscription bus.
        self.assertEqual(modern["bus_events"], ["ToolsListChanged"])

    def test_skills_extension(self) -> None:
        """Skills extension (SEP-2640): declared, listed, and every file matches the manifest the client verifies it against."""
        served = self.result["skills"]
        self.assertEqual(served["capabilities"]["extensions"], {"io.modelcontextprotocol/skills": {}})
        self.assertIn("resources", served["capabilities"])  # the extension requires it
        for envelope in (served["envelope"], served["get_envelope"]):
            self.assertEqual(envelope["resultType"], "complete")
            self.assertIsInstance(envelope["ttlMs"], int)
            self.assertIn(envelope["cacheScope"], ("public", "private"))
        self.assertIn("skill://core/houdini-mcp-workflow/SKILL.md", served["skills"])
        self.assertIn("skill://dop_rbd/rbd-destruction/SKILL.md", served["skills"])
        self.assertTrue(served["get_equals_list"])
        self.assertEqual(served["mismatched_files"], [])
        self.assertEqual(set(served["mime_types"].values()), {"text/markdown"})
        # Clients without the extension find the same files as plain resources.
        self.assertEqual(served["listed_resources"], sorted(served["mime_types"]))

    def test_skills_extension_errors(self) -> None:
        served = self.result["skills"]
        self.assertEqual(served["unknown_codes"], [-32602, -32602])
        self.assertEqual(served["not_a_skill_code"], -32602)
        self.assertEqual(served["escape_code"], -32602)

    def test_unknown_arguments_are_rejected(self) -> None:
        """A wrong argument name does not silently run with the default - the schema also has additionalProperties: false."""
        self.assertIn("nmae", self.result["unknown_argument_error"])
        # Give the list of correct arguments too so the wrong name can be fixed (H10: load_package(key=...)).
        self.assertIn("Valid arguments: name", self.result["unknown_argument_error"])
        loose = [name for name, tool in self.result["tools"].items()
                 if tool["input_schema"].get("additionalProperties") is not False]
        self.assertEqual(loose, [])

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
        self.assertEqual(broken, {}, "Some modules failed to load")

    def test_undoable_is_recorded(self) -> None:
        self.assertTrue(self.result["tools"]["create_node"]["undoable"])
        self.assertFalse(self.result["tools"]["hello_houdini"]["undoable"])  # does not change the scene

    def test_hello_failure_says_what_to_do(self) -> None:
        """hython has no UI - instead of a dialog, it says to call it from a GUI session."""
        self.assertFalse(self.result["ui_available"])
        self.assertIn("needs a GUI Houdini session", self.result["hello_error"])
        self.assertIn("message is empty", self.result["hello_empty_error"])

    def test_instruction_tools_exist(self) -> None:
        """The tool names called by the server instructions must actually be registered."""
        text, names = _instructions()
        for name in names:
            self.assertIn(name, text, f"{name} in INSTRUCTION_TOOLS is not in INSTRUCTIONS")
        missing = sorted(set(names) - set(self.result["tools"]))
        self.assertEqual(missing, [], "Tools written in instructions but not registered")


def _instructions() -> tuple[str, tuple[str, ...]]:
    """Read the server.py INSTRUCTIONS and INSTRUCTION_TOOLS with AST (without importing)."""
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
