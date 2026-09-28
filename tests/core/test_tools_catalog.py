"""루트 TOOLS.md(전체 툴 카탈로그)의 회귀 테스트. Houdini 없이 돈다.

`scripts/gen_pack_readmes.py` 는 코드를 import 하지 않고 AST 로 읽으므로 일반 파이썬으로
충분하다. 여기서 못 박는 것:

  - 커밋된 TOOLS.md 가 생성 결과와 같다(툴을 추가·삭제·개명하고 재생성을 잊으면 실패).
  - 툴 이름이 두 번 나오지 않는다(한 개념에 툴 하나 - CLAUDE.md 툴 팩 분리 규칙).
  - 모든 팩이 카탈로그에 실리고, 코어 팩이 먼저, 선택 팩이 맨 뒤다.

실행:
    python -m pytest tests/core/test_tools_catalog.py -q
"""

from __future__ import annotations

import ast
import importlib.util
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _load_generator():
    path = REPO / "scripts" / "gen_pack_readmes.py"
    spec = importlib.util.spec_from_file_location("houdini_mcp_gen_pack_readmes", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module   # dataclass 가 문자열 애너테이션을 풀 때 찾는다
    spec.loader.exec_module(module)
    return module


gen = _load_generator()


class ToolsCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.packs = gen.load_packs()

    def test_catalog_is_fresh(self) -> None:
        current = gen.CATALOG_PATH.read_text(encoding="utf-8") if gen.CATALOG_PATH.exists() else ""
        self.assertTrue(
            current == gen.render_catalog(self.packs),
            "TOOLS.md 가 코드와 어긋났습니다. python scripts/gen_pack_readmes.py 로 다시 생성해 함께 커밋하세요.",
        )

    def test_no_duplicate_tool_names(self) -> None:
        duplicates = gen.duplicate_tools(self.packs)
        self.assertEqual(
            duplicates, {},
            "툴 이름이 여러 번 있습니다. 한 개념에 툴 하나만 남기세요: "
            + "; ".join(f"{name} ({', '.join(where)})" for name, where in duplicates.items()),
        )

    def test_every_pack_listed_in_order(self) -> None:
        text = gen.render_catalog(self.packs)
        headers = [line[3:] for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(sorted(headers), sorted(p.name for p in self.packs))
        self.assertEqual(len(headers), len(set(headers)), "팩이 두 번 실렸습니다")
        self.assertEqual(headers[0], gen.CORE_PACKS[0])
        optional = [p.name for p in self.packs if p.optional]
        if optional:
            self.assertEqual(sorted(headers[-len(optional):]), sorted(optional), "선택 팩은 맨 뒤에 둔다")

    def test_duplicate_detection(self) -> None:
        tool = gen.ToolInfo("same_tool", "", [], False)
        packs = [
            gen.PackInfo(name, [], "", [gen.ModuleInfo("m", "", [tool])], f"{name}.json")
            for name in ("houdini_mcp_a", "houdini_mcp_b")
        ]
        self.assertEqual(gen.duplicate_tools(packs), {"same_tool": ["houdini_mcp_a", "houdini_mcp_b"]})

    def test_literal_alias_and_returns(self) -> None:
        source = (
            "from typing import Literal\n"
            "Owner = Literal['point', 'prim']\n"
            "@tool()\n"
            "def f(owner: Owner = 'point', n: int | None = None):\n"
            "    '''요약.\n\n    Args:\n        owner: 대상.\n        n: 개수.\n\n"
            "    Returns:\n        dict - count 와\n        comment.\n    '''\n"
        )
        (info,) = gen._tools_in(ast.parse(source))
        self.assertEqual(info.args[0].expanded, "Literal['point', 'prim']")
        self.assertEqual(info.args[0].annotation, "Owner")   # README 는 원래 표기를 쓴다
        self.assertEqual(info.returns, "dict - count 와 comment.")


if __name__ == "__main__":
    unittest.main()
