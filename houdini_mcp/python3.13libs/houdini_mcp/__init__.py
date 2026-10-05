"""Houdini MCP - the MCP server and tool registry that run inside Houdini.

툴 패키지는 이 모듈에서 `tool` 데코레이터와 레지스트리만 가져다 쓰면 된다.
서버 구현을 알 필요는 없다.

    from houdini_mcp import tool

    @tool()
    def scene_path() -> str:
        "현재 씬 파일 경로."
        import hou
        return hou.hipFile.path()

서버 자체(`houdini_mcp.server`)는 여기서 import 하지 않는다. 툴 패키지가
pythonrc.py 에서 이 모듈을 건드릴 때 MCP SDK 까지 끌려오면, SDK 가 없는 환경에서
툴 등록이 통째로 실패해버린다. 서버는 uiready.py 가 따로 가져간다.
"""

from .mainthread import MainThreadTimeout, run_in_main_thread
from .media import image_result
from .registry import (
    AFFINITY_ANY,
    AFFINITY_MAIN,
    ToolRegistry,
    ToolSpec,
    get_registry,
    pack_status,
    tool,
    tool_schema,
)
from .undo import undoable

__all__ = [
    "AFFINITY_ANY",
    "AFFINITY_MAIN",
    "MainThreadTimeout",
    "ToolRegistry",
    "ToolSpec",
    "get_registry",
    "image_result",
    "pack_status",
    "run_in_main_thread",
    "tool",
    "tool_schema",
    "undoable",
]

__version__ = "0.1.0"

# 코어 툴(get_entries, load_package, unload_package, describe_tool, report_issue)을 등록한다. 팩이
# 하나도 안 올라가 있어도 모델이 무엇을 올릴지 고르고 툴 문제를 알릴 수 있어야 하므로 코어 import 와
# 함께 늘 올라간다.
from . import entries as _entries  # noqa: E402,F401
from . import feedback as _feedback  # noqa: E402,F401
