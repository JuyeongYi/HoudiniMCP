"""Unit tests for the code execution policy (HOUDINI_MCP_ALLOW_CODE) and codeguard. Runs with the system python, without Houdini.

What is pinned here:

  - @tool(code=True) tools are not loaded in a session with code execution off or in a read-only session. The list
    before loading (a static index read from source) also reads the code mark.
  - Turning code execution off puts a notice at the very front of the instructions.
  - codeguard detection: script parameters (editorlang, language menu counterpart - including prefixed counterparts, command line names,
    script/callback/interpreter name segments), language selection parameters (regardless of the value's type), backticks, expressions (whole Python,
    HScript's executing functions and the eval bypass).
  - When the policy is on (default), check_* blocks nothing.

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

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(sorted(REPO.glob("houdini_mcp/python3.*libs"))[-1]))

from houdini_mcp import codeguard, pack, policy, registry  # noqa: E402


class _Template:
    def __init__(self, tags: dict[str, str]) -> None:
        self._tags = tags

    def tags(self) -> dict[str, str]:
        return self._tags


class _Parm:
    """A hou.Parm imitated only as far as codeguard looks."""

    def __init__(self, name: str, tags: dict[str, str] | None = None, siblings: dict | None = None,
                 items: tuple[str, ...] = ()) -> None:
        self._name = name
        self._template = _Template(tags or {})
        self._node = _Node(siblings or {})
        self._items = items

    def name(self) -> str:
        return self._name

    def path(self) -> str:
        return f"/obj/geo/node/{self._name}"

    def parmTemplate(self) -> _Template:  # noqa: N802 - hou name as is
        return self._template

    def node(self) -> _Node:
        return self._node

    def menuItems(self) -> tuple[str, ...]:  # noqa: N802
        return self._items


class _Menu:
    def __init__(self, items: tuple[str, ...]) -> None:
        self._items = items

    def menuItems(self) -> tuple[str, ...]:  # noqa: N802
        return self._items


class _Node:
    def __init__(self, siblings: dict) -> None:
        self._siblings = siblings

    def parm(self, name: str):
        return self._siblings.get(name)


class _EnvCase(unittest.TestCase):
    ENVS = (policy.ALLOW_CODE_ENV, policy.READ_ONLY_ENV)

    def setUp(self) -> None:
        self.saved = {key: os.environ.pop(key, None) for key in self.ENVS}

    def tearDown(self) -> None:
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class CodeToolPolicyTest(_EnvCase):
    SOURCE = textwrap.dedent(
        '''
        from houdini_mcp import tool

        @tool(affinity="any", code=True)
        def zz_code_runner(code: str) -> str:
            """Runs code."""
            return code
        '''
    )

    def _register(self) -> bool:
        namespace: dict = {}
        exec(compile(self.SOURCE, "zz_code_module", "exec"), namespace)  # noqa: S102 - test module
        try:
            return "zz_code_runner" in registry.get_registry()
        finally:
            registry.get_registry().unregister("zz_code_runner")
            registry._BLOCKED.pop("zz_code_runner", None)

    def test_code_tools_follow_the_policy(self) -> None:
        self.assertTrue(self._register())
        os.environ[policy.ALLOW_CODE_ENV] = "0"
        self.assertFalse(self._register())

    def test_read_only_hides_code_tools(self) -> None:
        os.environ[policy.READ_ONLY_ENV] = "1"
        self.assertFalse(self._register())

    def test_static_index_reads_the_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / "zz_code_static.py"
            module.write_text(self.SOURCE, encoding="utf-8")
            sys.path.insert(0, tmp)
            try:
                tools = pack._static_index(["zz_code_static"])
            finally:
                sys.path.remove(tmp)
        self.assertEqual(tools[0]["name"], "zz_code_runner")
        self.assertTrue(tools[0]["code"])
        self.assertFalse(tools[0]["writes"])

    def test_instructions_say_code_is_off(self) -> None:
        from houdini_mcp import server

        os.environ[policy.ALLOW_CODE_ENV] = "0"
        self.assertTrue(server.build_instructions().startswith("Running code is switched off"))
        os.environ[policy.ALLOW_CODE_ENV] = "1"
        self.assertNotIn("Running code is switched off", server.build_instructions())


class CodeguardTest(_EnvCase):
    def test_script_parms(self) -> None:
        self.assertIn("python", codeguard.script_parm_reason(_Parm("python", {"editorlang": "python"})))
        self.assertIsNone(codeguard.script_parm_reason(_Parm("snippet", {"editorlang": "VEX"})))
        rop_script = _Parm("prerender", siblings={"lprerender": _Menu(("hscript", "python"))})
        self.assertIn("script", codeguard.script_parm_reason(rop_script))
        for name in ("cmd", "command", "pdg_command", "linuxcommand", "soho_pipecmd", "commandprefix",
                     "hqueue_preshell", "startupcmdline"):
            self.assertIsNotNone(codeguard.script_parm_reason(_Parm(name)), name)
        for name in ("pickscript", "l_pickscript", "menuscript", "callback", "fld_callback", "vm_tilecallback",
                     "scriptfile", "pythonexe", "pythonargs", "deadline_prejobscript", "deadline_pre_task_script",
                     "luascript", "scripton"):
            self.assertIsNotNone(codeguard.script_parm_reason(_Parm(name)), name)
        for name in ("group", "file", "command_control", "shop_materialpath_shell", "vm_dcmdepthplanes",
                     "description", "descriptivelabel", "transitiondescription", "vexscript", "cvexscript"):
            self.assertIsNone(codeguard.script_parm_reason(_Parm(name)), name)
        # Prefixed counterpart: dopio_prerender <-> dopio_lprerender (Object/guidesim)
        prefixed = _Parm("dopio_prerender", siblings={"dopio_lprerender": _Menu(("hscript", "python"))})
        self.assertIsNotNone(codeguard.script_parm_reason(prefixed))

    def test_language_selectors(self) -> None:
        selector = _Parm("lprerender", items=("hscript", "python"))
        self.assertIn("Python", codeguard.parm_value_reason(selector, "python"))
        self.assertIsNotNone(codeguard.parm_value_reason(selector, 1))  # also changes through the menu index
        self.assertIsNone(codeguard.parm_value_reason(_Parm("class", items=("point", "prim")), 1))

    def test_values(self) -> None:
        plain = _Parm("group")
        self.assertIsNone(codeguard.parm_value_reason(plain, "0-10"))
        self.assertIn("backticks", codeguard.parm_value_reason(plain, '`system("x")`'))
        self.assertIsNone(codeguard.parm_value_reason(_Parm("python", {"editorlang": "python"}), 3))

    def test_expressions(self) -> None:
        self.assertIsNone(codeguard.expression_reason('ch("../tx") * 2 + $F', "hscript"))
        self.assertIn("Python", codeguard.expression_reason("hou.frame()", "python"))
        for expression in ('system("rm x")', 'run("unix ls")', 'pythonexprs("1")', 'evals("sys"+"tem(1)")',
                           "systemES ('x')", 'executee("opls")'):
            self.assertIsNotNone(codeguard.expression_reason(expression, "hscript"), expression)
        self.assertIsNone(codeguard.expression_reason('chs("runtime")', "hscript"))

    def test_checks_follow_the_policy(self) -> None:
        script = _Parm("python", {"editorlang": "python"})
        codeguard.check_parm_value(script, "import os")
        codeguard.check_expression("/obj/x/tx", "hou.frame()", "python")
        codeguard.check_text("The path", "`x`")
        codeguard.check_code("The callback", "it is a script")
        os.environ[policy.ALLOW_CODE_ENV] = "0"
        with self.assertRaises(ValueError) as ctx:
            codeguard.check_parm_value(script, "import os")
        self.assertIn(policy.ALLOW_CODE_ENV, str(ctx.exception))
        with self.assertRaises(ValueError):
            codeguard.check_expression("/obj/x/tx", 'system("x")', "hscript")
        with self.assertRaises(ValueError):
            codeguard.check_text("The path", "$HIP/`x`.bgeo")
        with self.assertRaises(ValueError):
            codeguard.check_code("The callback", "it is a script")
        codeguard.check_text("The path", "$HIP/geo/a.bgeo")


if __name__ == "__main__":
    unittest.main()
