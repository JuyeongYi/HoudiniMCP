"""Serve the packs' skills over MCP: the Skills extension (`io.modelcontextprotocol/skills`, SEP-2640).

Three pieces, all read from disk at request time so an edited SKILL.md is served without a restart:

  - `skills/list` and `skills/get` return the entries (frontmatter plus a complete manifest with digests).
  - `resources/read` returns the files. Each file is an ordinary resource, so a client without the extension can
    still list and read them.

Skills do not depend on which packs are loaded. A client lists them when it connects and the extension has no list-changed
notification, and a skill is what tells the model to load its pack. Packs denied by HOUDINI_MCP_DISABLE_PACKAGES are left
out - their tools cannot be loaded, so their skills would only mislead.

`resources/directory/read` is optional and not declared: the manifests already list every file.

The Python SDK has the extension merged but not released (mcp 2.3.0 has no skills module). When a released SDK carries
it, this module is the only one to replace - reading the files is in skills.py.

This module imports the MCP SDK, so it is imported only when the server starts (server.create_mcp_server).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from mcp.server.extension import Extension, MethodBinding
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError
from mcp.server.mcpserver.resources import Resource
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_PARAMS, PaginatedRequestParams, RequestParams

from . import pack
from .logs import fields, get_logger
from .skills import SKILL_FILE, Skill, SkillError, read_skill

_log = get_logger("skills")

EXTENSION_ID = "io.modelcontextprotocol/skills"

CACHE = {"ttlMs": 60_000, "cacheScope": "private"}
"""Freshness hint of the listings. Only a hint: the client verifies every file against the digests."""


class GetSkillParams(RequestParams):
    uri: str


class SkillResource(Resource):
    """One file of a skill. Read from disk on every request, through the same reader as the manifest."""

    skill_key: str
    skill_dir: Path
    file_path: str

    async def read(self) -> str | bytes:
        try:
            item = read_skill(self.skill_key, self.skill_dir).file(self.file_path)
        except (SkillError, OSError) as exc:
            raise ResourceNotFoundError(f"{self.uri} is no longer served: {exc}") from exc
        if item is None:
            raise ResourceNotFoundError(f"{self.uri} is no longer served: the file was removed.")
        _log.info("read %s", self.uri, extra=fields(event="skill", uri=self.uri))
        return item.content


class SkillsExtension(Extension):
    """Lists the skills of the core and of every registered pack. Call attach() after creating the server."""

    identifier = EXTENSION_ID

    def __init__(self) -> None:
        self._server: MCPServer | None = None
        self._published: set[str] = set()

    def methods(self) -> Sequence[MethodBinding]:
        return (
            MethodBinding("skills/list", PaginatedRequestParams, self._list),
            MethodBinding("skills/get", GetSkillParams, self._get),
        )

    def attach(self, server: MCPServer) -> None:
        """Make the skill files readable. Extensions are not handed the server, so it is passed here."""
        self._server = server
        self._current()

    def _current(self) -> list[Skill]:
        """The skills on disk now. Files that appeared since the last call become readable first, so that everything
        a listing names can be read."""
        skills = pack.served_skills()
        for skill in skills:
            for item in skill.files:
                uri = skill.file_uri(item.path)
                if self._server is None or uri in self._published:
                    continue
                is_main = item.path == SKILL_FILE
                self._server.add_resource(
                    SkillResource(
                        uri=uri,
                        name=skill.name if is_main else f"{skill.name}/{item.path}",
                        description=skill.description if is_main else None,
                        mime_type=item.mime_type,
                        skill_key=skill.key,
                        skill_dir=skill.directory,
                        file_path=item.path,
                    )
                )
                self._published.add(uri)
        return skills

    async def _list(self, ctx: Any, params: PaginatedRequestParams) -> dict[str, Any]:
        if params.cursor is not None:
            raise MCPError(code=INVALID_PARAMS, message="skills/list returns everything in one page; unknown cursor")
        return {"resultType": "complete", "skills": [skill.entry() for skill in self._current()], **CACHE}

    async def _get(self, ctx: Any, params: GetSkillParams) -> dict[str, Any]:
        skill = next((skill for skill in self._current() if skill.uri == params.uri), None)
        if skill is None:
            raise MCPError(code=INVALID_PARAMS, message=f"No skill is served at {params.uri}", data={"uri": params.uri})
        return {"resultType": "complete", "skill": skill.entry(), **CACHE}
