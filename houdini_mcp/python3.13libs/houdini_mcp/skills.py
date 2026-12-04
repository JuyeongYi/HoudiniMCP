"""Read skills (SKILL.md and its supporting files) from disk into the form the MCP Skills extension serves.

A pack keeps its skills next to its tool modules, and the core keeps its own the same way:

    houdini_mcp_sop/python3.13libs/houdini_mcp_sop/skills/sop-procedural-modeling/SKILL.md

They sit inside the Python package, not at the pack root, so Houdini does not scan them through HOUDINI_PATH and a pack
finds them from its own `__file__` (no path to configure).

Format rules come from the Agent Skills specification (https://agentskills.io/specification). The directory name is the
skill name, and only the standard fields name, description, license and compatibility are used. When a skill applies is
part of the description - `when_to_use` is a Claude Code field, not a standard one.

Frontmatter is a strict subset of YAML: one `key: "double-quoted string"` per line (`name` may be bare). Houdini's Python
has no YAML parser (measured, 22.0.368), and the client compares the frontmatter this module sends with its own YAML parse
of the file, so anything two parsers could read differently is refused instead of guessed at.

Served bytes: text files go out with LF line endings whatever the checkout has, so a skill has the same digest on every
platform and an approval the user gave it stays valid.

This module imports nothing but the standard library (not even relative imports). The README generator
(scripts/gen_pack_readmes.py) reads it by path alone, without Houdini.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKILLS_DIR = "skills"
SKILL_FILE = "SKILL.md"
URI_SCHEME = "skill"

NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
"""A skill name. Narrower than the specification (no leading digit) so a bare name is always a YAML string."""

YAML_WORDS = frozenset({"true", "false", "yes", "no", "on", "off", "null", "y", "n"})
"""Bare words some YAML parsers read as something other than a string."""

FIELD_LIMITS = {"name": 64, "description": 1024, "license": 500, "compatibility": 500}
"""Allowed fields and their maximum length (license has no limit in the specification; it is meant to be short)."""

MAX_FILES = 512
MAX_BYTES = 16 * 1024 * 1024
"""Per-skill limits of the Skills extension. A client may refuse anything larger."""


class SkillError(ValueError):
    """A skill that cannot be served. The message says which file and what to change."""


@dataclass(frozen=True)
class SkillFile:
    path: str
    """Path inside the skill directory, `/`-separated (it becomes part of the URI)."""

    data: bytes
    """The bytes the client receives (LF line endings for text)."""

    is_text: bool

    @property
    def digest(self) -> str:
        return "sha256:" + hashlib.sha256(self.data).hexdigest()

    @property
    def content(self) -> str | bytes:
        return self.data.decode("utf-8") if self.is_text else self.data

    @property
    def mime_type(self) -> str:
        # mimetypes asks the Windows registry, which may not know .md - the one type that matters here.
        if self.path.lower().endswith(".md"):
            return "text/markdown"
        guessed, _ = mimetypes.guess_type(self.path)
        return guessed or ("text/plain" if self.is_text else "application/octet-stream")


@dataclass(frozen=True)
class Skill:
    key: str
    """Pack key (sop, dop_rbd ...) or `core`. The URI prefix, so names cannot collide between packs."""

    directory: Path
    frontmatter: dict[str, str]
    files: tuple[SkillFile, ...]

    @property
    def name(self) -> str:
        return self.frontmatter["name"]

    @property
    def description(self) -> str:
        return self.frontmatter["description"]

    @property
    def uri(self) -> str:
        return self.file_uri(SKILL_FILE)

    def file_uri(self, path: str) -> str:
        return f"{URI_SCHEME}://{self.key}/{self.name}/{path}"

    def file(self, path: str) -> SkillFile | None:
        return next((item for item in self.files if item.path == path), None)

    def entry(self) -> dict[str, Any]:
        """The `Skill` object of skills/list and skills/get."""
        return {
            "uri": self.uri,
            "frontmatter": dict(self.frontmatter),
            "resources": [
                {"uri": self.file_uri(item.path), "digest": item.digest, "size": len(item.data)}
                for item in self.files
            ],
        }


def parse_frontmatter(text: str) -> dict[str, str]:
    """Frontmatter of a SKILL.md (LF line endings). SkillError if it is not the subset described above."""
    lines = text.split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        raise SkillError("must start with a frontmatter block between two '---' lines (no BOM before it)")
    fields: dict[str, str] = {}
    for line in lines[1 : lines.index("---", 1)]:
        key, sep, raw = line.partition(": ")
        if not sep or key not in FIELD_LIMITS:
            raise SkillError(f"frontmatter line {line!r}: use one of {', '.join(FIELD_LIMITS)} as `key: \"value\"`")
        if key in fields:
            raise SkillError(f"frontmatter field {key!r} appears twice")
        value = _scalar(key, raw.strip())
        if not value.strip() or len(value) > FIELD_LIMITS[key]:
            raise SkillError(f"frontmatter field {key!r} must have 1 to {FIELD_LIMITS[key]} characters, has {len(value)}")
        fields[key] = value
    for required in ("name", "description"):
        if required not in fields:
            raise SkillError(f"frontmatter has no {required!r}")
    if not NAME.fullmatch(fields["name"]):
        raise SkillError(f"name {fields['name']!r} must be lowercase words joined by single hyphens")
    return fields


def _scalar(key: str, raw: str) -> str:
    if raw.startswith('"'):
        try:
            return json.loads(raw)  # a JSON string is a valid YAML double-quoted string with the same value
        except ValueError as exc:
            raise SkillError(f"frontmatter field {key!r} is not a valid double-quoted string: {exc}") from None
    if key == "name" and NAME.fullmatch(raw) and raw not in YAML_WORDS:
        return raw
    raise SkillError(f"frontmatter field {key!r} must be a double-quoted string on one line")


def _read_file(path: Path, root: Path) -> SkillFile:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return SkillFile(path.relative_to(root).as_posix(), data, is_text=False)
    return SkillFile(path.relative_to(root).as_posix(), text.replace("\r\n", "\n").encode("utf-8"), is_text=True)


def _is_hidden(path: Path, root: Path) -> bool:
    return any(part.startswith((".", "__pycache__")) for part in path.relative_to(root).parts)


def read_skill(key: str, directory: Path) -> Skill:
    """Read one skill directory. SkillError if it cannot be served."""
    main = directory / SKILL_FILE
    if not main.is_file():
        raise SkillError(f"{directory}: no {SKILL_FILE}")
    paths = sorted(p for p in directory.rglob("*") if p.is_file() and not _is_hidden(p, directory))
    files = tuple(_read_file(path, directory) for path in paths)
    size = sum(len(item.data) for item in files)
    if len(files) > MAX_FILES or size > MAX_BYTES:
        raise SkillError(f"{directory}: {len(files)} files, {size} bytes - the limit is {MAX_FILES} files, {MAX_BYTES} bytes")
    content = next(item for item in files if item.path == SKILL_FILE)
    if not content.is_text:
        raise SkillError(f"{main}: not UTF-8")
    try:
        frontmatter = parse_frontmatter(str(content.content))
    except SkillError as exc:
        raise SkillError(f"{main}: {exc}") from None
    if frontmatter["name"] != directory.name:
        raise SkillError(f"{main}: name {frontmatter['name']!r} must equal the directory name {directory.name!r}")
    return Skill(key, directory, frontmatter, files)


def read_skills(key: str, root: Path) -> tuple[list[Skill], list[str]]:
    """Every skill under a pack's `skills` directory, and the problems of those that cannot be served.

    One broken skill does not take the others down - the same isolation as tool modules.
    """
    if not root.is_dir():
        return [], []
    skills: list[Skill] = []
    problems: list[str] = []
    for directory in sorted(p for p in root.iterdir() if p.is_dir() and not _is_hidden(p, root)):
        try:
            skills.append(read_skill(key, directory))
        except (SkillError, OSError) as exc:
            problems.append(str(exc))
    return skills, problems
