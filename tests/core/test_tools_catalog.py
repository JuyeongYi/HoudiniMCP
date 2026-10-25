"""Regression test for the root TOOLS.md (the full tool catalog). Runs without Houdini.

`scripts/gen_pack_readmes.py` reads code with AST without importing it, so plain Python
is enough. What is pinned here:

  - The committed TOOLS.md equals the generated result (fails if you add, delete or rename a tool and forget to regenerate).
  - No tool name appears twice (one tool per concept - the tool pack separation rule in CLAUDE.md).
  - Every pack is in the catalog, the core pack first and optional packs last.
  - Each pack's committed README.md (English, straight from docstrings) equals the generated result. There are no translations.

Run:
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
    sys.modules[spec.name] = module   # dataclass looks for it when resolving string annotations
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
            "TOOLS.md is out of sync with the code. Regenerate it with python scripts/gen_pack_readmes.py and commit together.",
        )

    def test_no_duplicate_tool_names(self) -> None:
        duplicates = gen.duplicate_tools(self.packs)
        self.assertEqual(
            duplicates, {},
            "Tool names appear more than once. Keep only one tool per concept: "
            + "; ".join(f"{name} ({', '.join(where)})" for name, where in duplicates.items()),
        )

    def test_every_pack_listed_in_order(self) -> None:
        text = gen.render_catalog(self.packs)
        headers = [line[3:] for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(sorted(headers), sorted(p.name for p in self.packs))
        self.assertEqual(len(headers), len(set(headers)), "A pack is listed twice")
        self.assertEqual(headers[0], gen.CORE_PACKS[0])
        optional = [p.name for p in self.packs if p.optional]
        if optional:
            self.assertEqual(sorted(headers[-len(optional):]), sorted(optional), "Optional packs go last")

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
            "    '''Summary.\n\n    Args:\n        owner: Target.\n        n: Count.\n\n"
            "    Returns:\n        dict - count and\n        comment.\n    '''\n"
        )
        (info,) = gen._tools_in(ast.parse(source))
        self.assertEqual(info.args[0].expanded, "Literal['point', 'prim']")
        self.assertEqual(info.args[0].annotation, "Owner")   # the README uses the original notation
        self.assertEqual(info.returns, "dict - count and comment.")


class PackReadmeTest(unittest.TestCase):
    """Each pack has one README, generated from the English docstrings, and it matches the code."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.packs = gen.load_packs()

    def test_readmes_are_fresh(self) -> None:
        stale = []
        for pack in self.packs:
            for target, text in gen.readme_targets(pack):
                current = target.read_text(encoding="utf-8") if target.exists() else None
                if current != text:
                    stale.append(target.relative_to(REPO).as_posix())
        self.assertEqual(stale, [], "README.md is out of sync with the code. Regenerate it with python scripts/gen_pack_readmes.py.")

    def test_no_translated_readmes_left(self) -> None:
        """Make only one README from the English docstrings. If an old translation remains, stale content shows."""
        left = [p.relative_to(REPO).as_posix() for p in REPO.glob("houdini_mcp*/README.en.md")]
        self.assertEqual(left, [])

    def test_readmes_do_not_link_into_docs(self) -> None:
        """docs/ is not committed, so if a generated README links into it, that is a broken link."""
        for pack in self.packs:
            self.assertNotIn("](../docs/", gen.render(pack))


if __name__ == "__main__":
    unittest.main()
