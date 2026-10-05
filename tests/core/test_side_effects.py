"""부작용 표시 회귀 테스트. Houdini 없이 소스를 AST 로 읽는다.

읽기 전용 세션(HOUDINI_MCP_READ_ONLY)은 `@undoable` 툴과 `@tool(writes=True)` 툴을 올리지 않는다.
그러니 Undo 로 되돌릴 수 없는 일(파일 쓰기·지우기, 프로세스, 씬 파일 열기·저장·비우기, 세션 상태)을
하는 툴에 표시가 빠지면 읽기 전용 세션에서 그대로 보인다. 툴 본문이 그런 호출을 직접 하는데 둘 다
없으면 실패한다.

헬퍼 안에서 하는 호출까지 따라가지는 않는다 - 흔한 진입점(ensure_rop·launch·press, hipFile, shutil,
subprocess, unlink ...)을 툴 본문에서 바로 부르는 경우를 잡는다.

실행:
    python -m pytest tests/core/test_side_effects.py -q
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

SIDE_EFFECT_ATTRS = {
    # 파일
    "unlink", "rmtree", "write_text", "write_bytes", "copy2", "copytree", "saveToFile",
    # 프로세스
    "Popen", "kill", "terminate",
    # 세션·씬 파일
    "installFile", "uninstallFile", "setUpdateMode", "performUndo", "performRedo",
    "setFrameRange", "setPlaybackRange", "cancelCook", "executeGraph",
    # 팩 헬퍼(ROP 만들기·돌리기, 백그라운드 띄우기)
    "ensure_rop", "launch", "press", "_bake_foreground",
}
SIDE_EFFECT_DOTTED = ("hipFile.save", "hipFile.load", "hipFile.clear", "hipFile.merge", "numpy.save", "np.save")

ALLOWED = {
    "viewport_sequence": "캡처는 임시 폴더에 찍는다(CLAUDE.md 의 예외)",
    "list_renderers": "husk --list-renderers 를 읽기만 한다",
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
    """(tool 인지, writes=True 인지, undoable 인지)."""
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
                    continue  # 코어 툴(load_package 등)은 정책 밖이다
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
            "Undo 밖의 부작용이 있는 툴은 @tool(writes=True) 로 표시한다(CLAUDE.md). "
            "읽기만 하는 것이 확실하면 ALLOWED 에 이유와 함께 넣는다.",
        )


if __name__ == "__main__":
    unittest.main()
