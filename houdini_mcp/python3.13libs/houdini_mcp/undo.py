"""Decorator that wraps scene-changing tools in a Houdini Undo group.

One tool call must be one Undo. That way the user can revert
what the model did with a single Ctrl+Z. This holds even if the tool creates nodes, sets parameters
and connects them.

    from houdini_mcp import tool, undoable

    @tool()
    @undoable("Create node")
    def create_node(...):
        ...

Decorator order matters. `@undoable` must be below (applied first) so that what is
registered in the registry is the function wrapped for Undo.
"""

from __future__ import annotations

import functools
from typing import Any, Callable, TypeVar

from .registry import UNDO_MARKER

F = TypeVar("F", bound=Callable[..., Any])

LABEL_PREFIX = "MCP: "
"""Prefix to tell what the model did apart from what a person did in the Undo history."""


def undoable(label: str | None = None) -> Callable[[F], F]:
    """Bundle one tool call into one Undo.

    The group is closed even on an exception. Changes made up to that point remain, so to revert
    the user can just press Undo.

    Args:
        label: Name shown in the Undo history. It appears in the Houdini UI as is, so write it in English.
            If omitted, the function name is used.
    """

    def decorate(fn: F) -> F:
        name = label or fn.__name__

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            import hou

            with hou.undos.group(f"{LABEL_PREFIX}{name}"):
                return fn(*args, **kwargs)

        # The registry knows which tools "change the scene" by this marker (undoable in describe_tool).
        setattr(wrapper, UNDO_MARKER, name)
        return wrapper  # type: ignore[return-value]

    return decorate
