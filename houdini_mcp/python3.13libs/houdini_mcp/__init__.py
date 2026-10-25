"""Houdini MCP - the MCP server and tool registry that run inside Houdini.

Tool packages only need to take the `tool` decorator and the registry from this module.
They do not need to know the server implementation.

    from houdini_mcp import tool

    @tool()
    def scene_path() -> str:
        "Current scene file path."
        import hou
        return hou.hipFile.path()

The server itself (`houdini_mcp.server`) is not imported here. If the MCP SDK were dragged in when a
tool package touches this module from pythonrc.py, tool registration would fail wholesale in an
environment without the SDK. The server is picked up separately by uiready.py.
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

# Register the core tools (get_entries, load_package, unload_package, describe_tool, report_issue). Even
# when no pack is loaded, the model must be able to pick what to load and report tool problems, so they
# are loaded together with the core import.
from . import entries as _entries  # noqa: E402,F401
from . import feedback as _feedback  # noqa: E402,F401
