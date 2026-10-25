"""Regression test for side-effect marks. Reads the source with AST, without Houdini.

A read-only session (HOUDINI_MCP_READ_ONLY) does not load `@undoable` tools and `@tool(writes=True)` tools.
So if the mark is missing on a tool that does something Undo cannot revert (writing/deleting files, processes, opening/saving/clearing scene files, session state),
it stays visible in a read-only session. Fails if a tool body makes such a call directly and has neither
mark.

It does not follow calls made inside helpers - it catches the case where common entry points (ensure_rop, launch, press, hipFile, shutil,
subprocess, unlink ...) are called directly in the tool body.

Run:
    python -m pytest tests/core/test_side_effects.py -q
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SIDE_EFFECT_ATTRS = {
    # files
    "unlink", "rmtree", "write_text", "write_bytes", "copy2", "copytree", "saveToFile",
    # processes
    "Popen", "kill", "terminate",
    # session / scene files
    "installFile", "uninstallFile", "setUpdateMode", "performUndo", "performRedo",
    "setFrameRange", "setPlaybackRange", "cancelCook", "executeGraph",
    # pack helpers (creating and running ROPs, launching in the background)
    "ensure_rop", "launch", "press", "_bake_foreground",
}
SIDE_EFFECT_DOTTED = ("hipFile.save", "hipFile.load", "hipFile.clear", "hipFile.merge", "numpy.save", "np.save")

ALLOWED = {
    "viewport_sequence": "Captures go to a temp folder (an exception in CLAUDE.md)",
    "list_renderers": "It only reads husk --list-renderers",
}


def _dotted(node: ast.expr) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _decorators(fn: ast.FunctionDef) -> tuple[bool, bool, bool]:
    """(whether it is a tool, whether writes=True, whether undoable)."""
    is_tool = writes = undo = False
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        label = getattr(target, "id", getattr(target, "attr", None))
        if label == "tool":
            is_tool = True
            if isinstance(dec, ast.Call):
                writes = any(kw.arg == "writes" and getattr(kw.value, "value", False) for kw in dec.keywords)
        elif label == "undoable":
            undo = True
    return is_tool, writes, undo


class SideEffectMarkTest(unittest.TestCase):
    def test_tools_with_side_effects_are_marked(self) -> None:
        unmarked = []
        for path in sorted(REPO.glob("houdini_mcp*/python3.*libs/houdini_mcp*/*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for fn in tree.body:
                if not isinstance(fn, ast.FunctionDef):
                    continue
                is_tool, writes, undo = _decorators(fn)
                if not is_tool or writes or undo or fn.name in ALLOWED:
                    continue
                if path.parent.name == "houdini_mcp":
                    continue  # core tools (load_package, etc.) are outside the policy
                hits = set()
                for call in ast.walk(fn):
                    if not isinstance(call, ast.Call):
                        continue
                    name = _dotted(call.func)
                    last = name.rsplit(".", 1)[-1]
                    if last in SIDE_EFFECT_ATTRS or name.endswith(SIDE_EFFECT_DOTTED):
                        hits.add(name)
                if hits:
                    unmarked.append(f"{path.relative_to(REPO).as_posix()}::{fn.name} calls {sorted(hits)}")
        self.assertEqual(
            unmarked, [],
            "A tool with side effects outside Undo is marked @tool(writes=True) (CLAUDE.md). "
            "If it is certain to only read, put it in ALLOWED with the reason.",
        )


if __name__ == "__main__":
    unittest.main()
