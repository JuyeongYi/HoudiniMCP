"""Unit tests for the registry and docstring parser. Runs with the system python, without Houdini or the mcp SDK.

What is pinned here:

  - docstrings.parse splits the summary (first paragraph), the body minus Args, and per-argument descriptions.
  - @tool puts the whole docstring minus Args into description, and Args into arg_docs.
  - The @undoable marker carries over to ToolSpec.undoable.
  - register_pack leaves only the entry (key, description, static tool list) and does not load tools.
    load/unload loads and unloads, and the limit (HOUDINI_MCP_MAX_PACKAGES), preloading
    (HOUDINI_MCP_PRELOAD - glob, apply_preload in name order) and the always-loaded pack are kept. A broken module is recorded in
    failed.
  - Denial (HOUDINI_MCP_DISABLE_PACKAGES) takes priority over preloading, and tool blocking (DISABLE_TOOLS) and read-only
    (READ_ONLY) apply the same way to the list before loading. Core tools and the always-loaded pack are not blocked.
  - Server instructions carry the actual main thread limit, read-only, and the extra instructions file.
  - tool_schema gives KeyError for an unknown name and the contract keys for a known name.

Run:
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
from houdini_mcp import entries, envflag, pack, policy  # noqa: E402
from houdini_mcp.pack import MAX_ENV, PRELOAD_ENV, register_pack  # noqa: E402
from houdini_mcp.undo import undoable  # noqa: E402

DOC = '''One-line summary.
Continued summary.

Body paragraph. When to use it.

Args:
    path: Node path.
    mode (str): Mode. Spans multiple
        lines.

Returns:
    Result dict.
'''


class DocstringsTest(unittest.TestCase):
    def test_parse_splits_summary_body_and_args(self) -> None:
        parsed = docstrings.parse(DOC)
        self.assertEqual(parsed.summary, "One-line summary. Continued summary.")
        self.assertEqual(parsed.args, {"path": "Node path.", "mode": "Mode. Spans multiple lines."})
        self.assertNotIn("Args:", parsed.description)
        self.assertNotIn("Node path", parsed.description)
        self.assertIn("Body paragraph", parsed.description)
        self.assertIn("Returns:", parsed.description)
        self.assertNotIn("\n\n\n", parsed.description)

    def test_inline_args_word_is_not_a_section(self) -> None:
        doc = "Summary.\n\nArguments go in the Args: section.\n"
        self.assertEqual(docstrings.parse_args(doc), {})
        self.assertIn("Args: section", docstrings.strip_args(doc))

    def test_indented_raw_docstring_is_cleaned(self) -> None:
        def fn(path: str) -> None:
            """Summary.

            Args:
                path: Path.
            """

        self.assertEqual(docstrings.parse(fn.__doc__).args, {"path": "Path."})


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
        self.assertEqual(spec.summary, "One-line summary. Continued summary.")
        self.assertIn("Body paragraph", spec.description)
        self.assertEqual(set(spec.arg_docs), {"path", "mode"})
        self.assertFalse(spec.undoable)

        schema = registry.tool_schema("zz_core_probe")
        self.assertEqual(
            set(schema) >= {"name", "description", "input_schema", "pack"}, True
        )
        props = schema["input_schema"]["properties"]
        self.assertEqual(props["path"]["description"], "Node path.")
        self.assertEqual(schema["input_schema"]["required"], ["path"])

    def test_undoable_marker_reaches_spec(self) -> None:
        def zz_core_undo(path: str) -> None:
            """Summary.

            Args:
                path: Path.
            """

        self._tool(undoable("Core probe")(zz_core_undo))
        self.assertTrue(registry.get_registry().get("zz_core_undo").undoable)

    def test_unknown_tool_raises_keyerror_with_hint(self) -> None:
        with self.assertRaises(KeyError) as ctx:
            registry.tool_schema("zz_no_such_tool")
        self.assertIn("get_entries", str(ctx.exception))


class RegisterPackTest(unittest.TestCase):
    """Put a temporary package on sys.path and look at register_pack's records."""

    TOOLS = ("zz_core_good", "zz_core_write", "zz_core_edit", "zz_core_other")
    ENVS = (
        MAX_ENV, PRELOAD_ENV, policy.DISABLE_PACKAGES_ENV, policy.DISABLE_TOOLS_ENV, policy.READ_ONLY_ENV,
    )

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        pkg = root / "zz_core_pack"
        pkg.mkdir()
        (pkg / "__init__.py").write_text(
            '"""Test pack.\n\nSecond paragraph."""\nTOOL_MODULES = ("good", "bad")\n', encoding="utf-8"
        )
        (pkg / "good.py").write_text(
            textwrap.dedent(
                '''
                from houdini_mcp import tool, undoable

                @tool(affinity="any")
                def zz_core_good(x: int) -> int:
                    """Summary.

                    Args:
                        x: Value.
                    """
                    return x

                @tool(affinity="any", writes=True)
                def zz_core_write(x: int) -> int:
                    """Writes a file."""
                    return x

                @tool(affinity="any")
                @undoable("Core edit")
                def zz_core_edit(x: int) -> int:
                    """Changes the scene."""
                    return x
                '''
            ),
            encoding="utf-8",
        )
        (pkg / "bad.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
        # Second pack, to check name-order preloading and the limit
        other = root / "zz_core_pack2"
        other.mkdir()
        (other / "__init__.py").write_text('"""Second test pack."""\nTOOL_MODULES = ("tools",)\n', encoding="utf-8")
        (other / "tools.py").write_text(
            textwrap.dedent(
                '''
                from houdini_mcp import tool

                @tool(affinity="any")
                def zz_core_other(x: int) -> int:
                    """A tool of another pack."""
                    return x
                '''
            ),
            encoding="utf-8",
        )
        sys.path.insert(0, str(root))
        self.saved_env = {key: os.environ.pop(key, None) for key in self.ENVS}

    def tearDown(self) -> None:
        for name in self.TOOLS:
            registry.get_registry().unregister(name)
            registry._BLOCKED.pop(name, None)
        for pack_name in ("zz_core_pack", "zz_core_pack2"):
            registry._PACKS.pop(pack_name, None)  # so the next test does not inherit it as a 'pack that was loaded'
        for name in [m for m in sys.modules if m.startswith("zz_core_pack")]:
            del sys.modules[name]
        sys.path.remove(self.tmp.name)
        self.tmp.cleanup()
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _status(self, name: str = "zz_core_pack") -> dict:
        return {item["pack"]: item for item in registry.pack_status()}[name]

    # ---- entries, loading, unloading ---------------------------------------------------

    def test_register_only_records_an_entry(self) -> None:
        self.assertEqual(register_pack("zz_core_pack"), [])
        status = self._status()
        self.assertFalse(status["loaded"])
        self.assertEqual(status["key"], "zz_core_pack")
        self.assertEqual(status["modules"], ["good", "bad"])
        # Even before loading, the tool list read from source is visible.
        self.assertEqual(status["tools"], ["zz_core_edit", "zz_core_good", "zz_core_write"])
        self.assertEqual(status["summary"], "Test pack.")
        self.assertIsNone(status["disabled"])
        self.assertNotIn("zz_core_good", registry.get_registry())

    def test_static_index_reads_side_effect_marks(self) -> None:
        register_pack("zz_core_pack")
        tools = {t["name"]: t for t in registry.get_pack("zz_core_pack").tools}
        self.assertTrue(tools["zz_core_write"]["writes"])
        self.assertFalse(tools["zz_core_write"]["undoable"])
        self.assertTrue(tools["zz_core_edit"]["undoable"])
        self.assertFalse(tools["zz_core_good"]["writes"])

    def test_load_unload_and_reload(self) -> None:
        register_pack("zz_core_pack")
        loaded = pack.load("zz_core_pack")
        self.assertEqual(sorted(t["name"] for t in loaded["tools"]), ["zz_core_edit", "zz_core_good", "zz_core_write"])
        self.assertIn("zz_core_good", registry.get_registry())
        status = self._status()
        self.assertTrue(status["loaded"])
        self.assertEqual(status["failed"][0]["module"], "bad")
        self.assertIn("RuntimeError: boom", status["failed"][0]["error"])
        self.assertTrue(pack.load("zz_core_pack")["already_loaded"])

        unloaded = pack.unload("zz_core_pack")
        self.assertEqual(sorted(unloaded["unloaded"]), ["zz_core_edit", "zz_core_good", "zz_core_write"])
        self.assertNotIn("zz_core_good", registry.get_registry())
        pack.load("zz_core_pack")  # when loaded again, restored without import
        self.assertIn("zz_core_good", registry.get_registry())
        pack.unload("zz_core_pack")

    def test_limit_refuses_and_names_loaded_packages(self) -> None:
        register_pack("zz_core_pack")
        os.environ[MAX_ENV] = "0"
        with self.assertRaises(ValueError) as ctx:
            pack.load("zz_core_pack")
        self.assertIn("unload_package", str(ctx.exception))
        self.assertNotIn("zz_core_good", registry.get_registry())

    # ---- preloading (glob, name order, limit) ------------------------------------------

    def test_preload_waits_for_apply_preload(self) -> None:
        os.environ[PRELOAD_ENV] = "zz_core_pack"
        self.assertEqual(register_pack("zz_core_pack"), [])  # at the pythonrc stage only marked
        self.assertEqual(self._status()["loaded"], False)
        self.assertEqual(pack.apply_preload(), ["zz_core_pack"])
        self.assertIn("zz_core_good", registry.get_registry())
        pack.unload("zz_core_pack")

    def test_preload_glob_loads_in_name_order_within_limit(self) -> None:
        os.environ[PRELOAD_ENV] = "zz_core_*"
        os.environ[MAX_ENV] = "1"
        register_pack("zz_core_pack2")  # loaded in name order regardless of registration order
        register_pack("zz_core_pack")
        with self.assertLogs("houdini_mcp.pack", level="WARNING") as logs:
            self.assertEqual(pack.apply_preload(), ["zz_core_pack"])
        self.assertIn("zz_core_pack2", "\n".join(logs.output))  # leaves the pack pushed out by the limit
        self.assertNotIn("zz_core_other", registry.get_registry())
        pack.unload("zz_core_pack")

    def test_preload_matches_the_short_key(self) -> None:
        os.environ[PRELOAD_ENV] = "zz_core_pac?2"
        register_pack("zz_core_pack2")
        self.assertEqual(pack.apply_preload(), ["zz_core_pack2"])
        pack.unload("zz_core_pack2")

    # ---- denial --------------------------------------------------------------

    def test_disabled_package_cannot_be_loaded(self) -> None:
        os.environ[policy.DISABLE_PACKAGES_ENV] = "zz_core_pack"
        os.environ[PRELOAD_ENV] = "zz_core_*"  # denial takes priority over preloading
        self.assertEqual(register_pack("zz_core_pack"), [])
        self.assertEqual(register_pack("zz_core_pack", load=True), [])
        self.assertEqual(pack.apply_preload(), [])
        self.assertIn("HOUDINI_MCP_DISABLE_PACKAGES", self._status()["disabled"])
        with self.assertRaises(ValueError) as ctx:
            pack.load("zz_core_pack")
        self.assertIn("disabled", str(ctx.exception))
        entry = {e["package"]: e for e in entries.get_entries()["entries"]}["zz_core_pack"]
        self.assertIn("disabled", entry)
        self.assertNotIn("tools", entry)  # a pack that cannot be loaded does not list its tools

    def test_always_loaded_ignores_the_deny_pattern(self) -> None:
        os.environ[policy.DISABLE_PACKAGES_ENV] = "zz_*"
        saved = pack.ALWAYS_LOADED
        pack.ALWAYS_LOADED = ("zz_core_pack",)
        try:
            self.assertEqual(sorted(register_pack("zz_core_pack")), ["zz_core_edit", "zz_core_good", "zz_core_write"])
            self.assertIsNone(self._status()["disabled"])
        finally:
            pack.ALWAYS_LOADED = saved

    def test_unmatched_patterns_are_reported(self) -> None:
        os.environ[PRELOAD_ENV] = "zz_core_pack,nosuchpack"
        os.environ[policy.DISABLE_TOOLS_ENV] = "zz_core_nothing*,get_entries"
        register_pack("zz_core_pack")
        warnings = "\n".join(pack.warn_unmatched())
        self.assertIn("nosuchpack", warnings)
        self.assertIn("zz_core_nothing*", warnings)
        self.assertIn("get_entries", warnings)  # warns that core tools cannot be blocked
        self.assertNotIn("'zz_core_pack'", warnings)

    # ---- per-tool blocking and read-only ----------------------------------------------------

    def test_disabled_tools_are_not_registered(self) -> None:
        os.environ[policy.DISABLE_TOOLS_ENV] = "zz_core_wr*"
        register_pack("zz_core_pack")
        self.assertEqual(self._status()["tools"], ["zz_core_edit", "zz_core_good"])
        self.assertEqual(self._status()["disabled_tools"], ["zz_core_write"])
        loaded = pack.load("zz_core_pack")
        self.assertEqual(loaded["disabled_tools"], ["zz_core_write"])
        self.assertNotIn("zz_core_write", registry.get_registry())
        with self.assertRaises(KeyError) as ctx:
            registry.tool_schema("zz_core_write")
        self.assertIn("disabled", str(ctx.exception))
        pack.unload("zz_core_pack")

    def test_read_only_hides_scene_and_file_changes(self) -> None:
        os.environ[policy.READ_ONLY_ENV] = "1"
        register_pack("zz_core_pack")
        self.assertEqual(self._status()["tools"], ["zz_core_good"])  # the list before loading follows the same policy
        pack.load("zz_core_pack")
        self.assertIn("zz_core_good", registry.get_registry())
        self.assertNotIn("zz_core_write", registry.get_registry())
        self.assertNotIn("zz_core_edit", registry.get_registry())
        self.assertIn("read_only", entries.get_entries())
        self.assertIn("get_entries", registry.get_registry())  # core tools stay
        pack.unload("zz_core_pack")

    def test_always_loaded_cannot_be_unloaded(self) -> None:
        saved = pack.ALWAYS_LOADED
        pack.ALWAYS_LOADED = ("zz_core_pack",)
        try:
            self.assertEqual(sorted(register_pack("zz_core_pack")), ["zz_core_edit", "zz_core_good", "zz_core_write"])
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


class InstructionsTest(unittest.TestCase):
    """Server instructions carry the actual limit, read-only, and extra instructions."""

    def setUp(self) -> None:
        self.saved = {k: os.environ.pop(k, None) for k in (policy.READ_ONLY_ENV, "HOUDINI_MCP_EXTRA_INSTRUCTIONS")}

    def tearDown(self) -> None:
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_timeout_is_filled_in(self) -> None:
        from houdini_mcp import mainthread, server

        text = server.build_instructions()
        self.assertNotIn("{timeout}", text)
        self.assertIn(f"{int(mainthread.DEFAULT_TIMEOUT)} seconds", text)

    def test_read_only_and_extra_notes(self) -> None:
        from houdini_mcp import server

        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp) / "studio.md"
            notes.write_text("Cache paths live under $JOB/cache.", encoding="utf-8")
            os.environ[policy.READ_ONLY_ENV] = "1"
            os.environ["HOUDINI_MCP_EXTRA_INSTRUCTIONS"] = str(notes)
            text = server.build_instructions()
        self.assertTrue(text.startswith("This session is READ-ONLY"))
        self.assertIn("Cache paths live under $JOB/cache.", text)

    def test_timeout_env_is_parsed(self) -> None:
        from houdini_mcp import mainthread

        saved = os.environ.get(mainthread.TIMEOUT_ENV)
        try:
            os.environ[mainthread.TIMEOUT_ENV] = "300"
            self.assertEqual(mainthread._timeout_from_env(), 300.0)
            os.environ[mainthread.TIMEOUT_ENV] = "abc"
            self.assertEqual(mainthread._timeout_from_env(), mainthread.FALLBACK_TIMEOUT)
        finally:
            if saved is None:
                os.environ.pop(mainthread.TIMEOUT_ENV, None)
            else:
                os.environ[mainthread.TIMEOUT_ENV] = saved


class PolicyTest(unittest.TestCase):
    def test_glob_is_full_match_on_name_or_key(self) -> None:
        self.assertEqual(policy.first_match(["dop"], "houdini_mcp_dop", "dop"), "dop")
        self.assertIsNone(policy.first_match(["dop"], "houdini_mcp_dop_rbd", "dop_rbd"))
        self.assertEqual(policy.first_match(["dop*"], "houdini_mcp_dop_rbd", "dop_rbd"), "dop*")
        self.assertIsNone(policy.first_match(["SOP"], "houdini_mcp_sop", "sop"))  # case-sensitive

    def test_core_tools_are_never_blocked(self) -> None:
        saved = os.environ.get(policy.DISABLE_TOOLS_ENV)
        os.environ[policy.DISABLE_TOOLS_ENV] = "*"
        try:
            self.assertIsNone(policy.tool_block_reason("get_entries", package="houdini_mcp", undoable=False, writes=False))
            self.assertIsNotNone(policy.tool_block_reason("create_node", package="houdini_mcp_base", undoable=True, writes=False))
        finally:
            if saved is None:
                os.environ.pop(policy.DISABLE_TOOLS_ENV, None)
            else:
                os.environ[policy.DISABLE_TOOLS_ENV] = saved


class EnvFlagTest(unittest.TestCase):
    """On/off environment variables use only 0/1. If unset, the default; other values also give the default, but the server warns at startup."""

    NAMES = ("AUTO_ENABLE_HOUDINI_MCP", "HOUDINI_MCP_READ_ONLY")

    def setUp(self) -> None:
        self.saved = {name: os.environ.pop(name, None) for name in self.NAMES}
        envflag.INVALID.clear()

    def tearDown(self) -> None:
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        envflag.INVALID.clear()

    def test_auto_enable_defaults_on_and_takes_0_or_1(self) -> None:
        from houdini_mcp import server

        self.assertTrue(server.auto_enable())
        os.environ["AUTO_ENABLE_HOUDINI_MCP"] = "0"
        self.assertFalse(server.auto_enable())
        os.environ["AUTO_ENABLE_HOUDINI_MCP"] = "1"
        self.assertTrue(server.auto_enable())
        os.environ["AUTO_ENABLE_HOUDINI_MCP"] = "off"  # only 0 turns it off
        self.assertTrue(server.auto_enable())
        self.assertEqual(envflag.INVALID, {"AUTO_ENABLE_HOUDINI_MCP": "off"})

    def test_read_only_takes_only_1(self) -> None:
        self.assertFalse(policy.read_only())
        os.environ["HOUDINI_MCP_READ_ONLY"] = "1"
        self.assertTrue(policy.read_only())
        os.environ["HOUDINI_MCP_READ_ONLY"] = "true"
        self.assertFalse(policy.read_only())
        self.assertEqual(
            envflag.invalid_messages(),
            ["HOUDINI_MCP_READ_ONLY='true' is not 0 or 1, so the default is used. Set it to 0 or 1."],
        )


if __name__ == "__main__":
    unittest.main()
