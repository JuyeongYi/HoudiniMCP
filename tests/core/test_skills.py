"""Tests for the skills the server serves (houdini_mcp/skills.py). Runs with the system python, without Houdini or the mcp SDK.

What is pinned here:

  - The frontmatter reader accepts exactly the subset described in skills.py and reads it the way a YAML parser does.
  - Manifests: digests and sizes cover the served bytes, text goes out with LF, hidden files stay out.
  - One broken skill does not take the others down, and a denied pack's skills are not served.
  - The skills in this repository: every default pack has one, names are unique, links between their files resolve, and
    every tool, argument or package they name exists (a renamed tool must fail here, not in front of the model).

The protocol side (skills/list, skills/get, resources/read) is in test_tool_docs.py, through the real SDK.

Run:
    python -m pytest tests/core/test_skills.py -q
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(sorted(REPO.glob("houdini_mcp/python3.*libs"))[-1]))

from houdini_mcp import pack, policy, registry, skills  # noqa: E402

try:
    import yaml
except ImportError:
    yaml = None

GOOD = '---\nname: demo-skill\ndescription: "Does a thing: well. Use it \\"now\\"."\n---\n\n# Demo\n'

NOT_TOOLS = {
    # node names used as examples, Houdini node types
    "block_begin", "block_end", "brick_maker", "flag_pin_edge", "kma_pyroshader", "rop_image", "wall_body",
    # fields of tool results
    "all_verified", "attribute_mismatch", "color_reason", "color_warning", "data_type", "existing_normals",
    "missing_channel_parms", "unresolved_channel_refs",
    # report_issue kinds
    "wrong_result", "unclear_doc", "missing_tool",
    # frontmatter fields skills.py refuses (named in pack-skill-authoring)
    "when_to_use",
}
"""Backticked snake_case names in skills that are deliberately not tools or arguments. Keep it short."""

TOKEN = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
LINK = re.compile(r"\]\((?!https?://|#)([^)#]+)")


def _load_generator():
    path = REPO / "scripts" / "gen_pack_readmes.py"
    spec = importlib.util.spec_from_file_location("houdini_mcp_gen_pack_readmes_skills", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FrontmatterTest(unittest.TestCase):
    def test_accepted(self) -> None:
        fields = skills.parse_frontmatter(GOOD)
        self.assertEqual(fields, {"name": "demo-skill", "description": 'Does a thing: well. Use it "now".'})

    def test_refused(self) -> None:
        cases = {
            "no block": "# Demo\n",
            "BOM": "﻿" + GOOD,
            "not closed": "---\nname: demo\n",
            "unknown field": GOOD.replace("description", "when_to_use"),
            "bare description": "---\nname: demo\ndescription: plain text\n---\n",
            "single quotes": "---\nname: demo\ndescription: 'text'\n---\n",
            "block scalar": "---\nname: demo\ndescription: >\n  text\n---\n",
            "missing description": "---\nname: demo\n---\n",
            "twice": GOOD.replace("---\n\n", 'description: "again"\n---\n\n'),
            "empty": '---\nname: demo\ndescription: " "\n---\n',
            "too long": f'---\nname: demo\ndescription: "{"x" * 1025}"\n---\n',
            "upper case": GOOD.replace("demo-skill", "Demo"),
            "double hyphen": GOOD.replace("demo-skill", "demo--skill"),
            "a YAML boolean": GOOD.replace("demo-skill", "true"),
            "a YAML number": GOOD.replace("demo-skill", "123"),
        }
        for label, text in cases.items():
            with self.assertRaises(skills.SkillError, msg=label):
                skills.parse_frontmatter(text)


class ReadTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / skills.SKILLS_DIR
        self.write("demo-skill/SKILL.md", GOOD.encode())

    def write(self, path: str, data: bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def test_manifest(self) -> None:
        self.write("demo-skill/references/more.md", b"one\r\ntwo\r\n")
        self.write("demo-skill/data.bin", b"\xff\xfe\r\n")
        self.write("demo-skill/.hidden", b"x")
        (skill,), problems = skills.read_skills("dop_rbd", self.root)
        self.assertEqual(problems, [])
        entry = skill.entry()
        self.assertEqual(entry["uri"], "skill://dop_rbd/demo-skill/SKILL.md")
        self.assertEqual(entry["frontmatter"]["name"], "demo-skill")
        base = "skill://dop_rbd/demo-skill/"
        served = {"SKILL.md": GOOD.encode(), "references/more.md": b"one\ntwo\n", "data.bin": b"\xff\xfe\r\n"}
        self.assertEqual(
            {item["uri"]: (item["digest"], item["size"]) for item in entry["resources"]},
            {base + path: ("sha256:" + hashlib.sha256(data).hexdigest(), len(data)) for path, data in served.items()},
        )
        more, binary = skill.file("references/more.md"), skill.file("data.bin")
        self.assertEqual((more.content, more.mime_type), ("one\ntwo\n", "text/markdown"))
        self.assertEqual(binary.content, b"\xff\xfe\r\n")

    def test_line_endings_do_not_change_the_digest(self) -> None:
        before = skills.read_skill("sop", self.root / "demo-skill").entry()
        self.write("demo-skill/SKILL.md", GOOD.replace("\n", "\r\n").encode())
        self.assertEqual(skills.read_skill("sop", self.root / "demo-skill").entry(), before)

    def test_a_broken_skill_does_not_hide_the_others(self) -> None:
        self.write("wrong-dir/SKILL.md", GOOD.encode())
        self.write("no-main/notes.md", b"x")
        self.write("stray.md", b"x")
        found, problems = skills.read_skills("sop", self.root)
        self.assertEqual([skill.name for skill in found], ["demo-skill"])
        self.assertEqual(len(problems), 2)
        self.assertIn("must equal the directory name", "\n".join(problems))
        self.assertIn("no SKILL.md", "\n".join(problems))

    def test_missing_directory_is_not_a_problem(self) -> None:
        self.assertEqual(skills.read_skills("sop", self.root / "nothing"), ([], []))


class ServedSkillsTest(unittest.TestCase):
    """Which packs' skills are served."""

    PACKAGE = "houdini_mcp_zzskills"

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        package = Path(temp.name) / self.PACKAGE
        (package / "skills" / "demo-skill").mkdir(parents=True)
        (package / "__init__.py").write_text('"""Demo pack."""\nTOOL_MODULES = ("none",)\n', encoding="utf-8")
        (package / "skills" / "demo-skill" / "SKILL.md").write_bytes(GOOD.encode())
        sys.path.insert(0, temp.name)
        self.addCleanup(sys.path.remove, temp.name)
        self.addCleanup(sys.modules.pop, self.PACKAGE, None)
        self.addCleanup(registry._PACKS.pop, self.PACKAGE, None)
        self.addCleanup(os.environ.pop, policy.DISABLE_PACKAGES_ENV, None)

    def test_served_before_the_pack_is_loaded(self) -> None:
        pack.register_pack(self.PACKAGE)
        self.assertFalse(registry.get_pack(self.PACKAGE).loaded)
        self.assertEqual(pack.skill_uris()["zzskills"], ["skill://zzskills/demo-skill/SKILL.md"])
        self.assertIn("skill://core/houdini-mcp-workflow/SKILL.md", pack.skill_uris()[pack.CORE_KEY])

    def test_denied_pack(self) -> None:
        os.environ[policy.DISABLE_PACKAGES_ENV] = "zzskills"
        pack.register_pack(self.PACKAGE)
        self.assertNotIn("zzskills", pack.skill_uris())

    def test_shown_with_the_package(self) -> None:
        from houdini_mcp import entries

        pack.register_pack(self.PACKAGE)
        listed = {entry["package"]: entry for entry in entries.get_entries()["entries"]}
        self.assertEqual(listed[self.PACKAGE]["skills"], ["skill://zzskills/demo-skill/SKILL.md"])
        self.assertIn("skill://core/houdini-mcp-workflow/SKILL.md", listed["houdini_mcp"]["skills"])
        self.assertEqual(pack.load(self.PACKAGE)["skills"], ["skill://zzskills/demo-skill/SKILL.md"])


class RepositorySkillsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.gen = _load_generator()
        cls.packs = cls.gen.load_packs()
        cls.skills = [skill for item in cls.packs for skill in item.skills]
        cls.markdown = [
            (skill, item) for skill in cls.skills for item in skill.files if item.path.endswith(".md")
        ]

    def test_every_default_pack_has_a_skill(self) -> None:
        missing = [item.name for item in self.packs if not item.optional and not item.skills]
        self.assertEqual(missing, [])

    def test_names_are_unique(self) -> None:
        names = [skill.name for skill in self.skills]
        self.assertEqual(len(names), len(set(names)), sorted(names))

    def test_package_key_is_stated(self) -> None:
        """A skill of a pack that is not always loaded says how to load it."""
        silent = [
            skill.name for skill in self.skills
            if skill.key not in ("core", "base") and f'load_package("{skill.key}")' not in skill.file("SKILL.md").content
        ]
        self.assertEqual(silent, [])

    def test_links_resolve(self) -> None:
        broken = [
            f"{skill.name}/{item.path} -> {target}"
            for skill, item in self.markdown for target in LINK.findall(item.content)
            if skill.file((Path(item.path).parent / target).as_posix()) is None
        ]
        self.assertEqual(broken, [])

    def test_named_tools_exist(self) -> None:
        known = set(NOT_TOOLS)
        for item in self.packs:
            known.add(item.name.removeprefix("houdini_mcp_"))
            for module in item.modules:
                for tool in module.tools:
                    known.add(tool.name)
                    known.update(arg.name for arg in tool.args)
        unknown = [
            f"{skill.name}/{item.path}: {token}"
            for skill, item in self.markdown for token in TOKEN.findall(item.content) if token not in known
        ]
        self.assertEqual(unknown, [], "Fix the name in the skill, or add a non-tool name to NOT_TOOLS.")

    @unittest.skipIf(yaml is None, "PyYAML is not installed")
    def test_frontmatter_equals_a_yaml_parse(self) -> None:
        """The client compares what we send with its own YAML parse of the file, and refuses the skill if they differ."""
        for skill in self.skills:
            text = skill.file("SKILL.md").content
            block = text.split("---\n", 2)[1]
            self.assertEqual(yaml.safe_load(block), skill.frontmatter, skill.name)


if __name__ == "__main__":
    unittest.main()
