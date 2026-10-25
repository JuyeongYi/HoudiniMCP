"""Minimal example showing how to write a tool pack.

When making a new pack, start by copying this pack. Only four files are needed.

    packages/houdini_mcp_<domain>.json                     package definition
    houdini_mcp_<domain>/python3.13libs/pythonrc.py        registration entry point
    houdini_mcp_<domain>/python3.13libs/houdini_mcp_<domain>/__init__.py
    houdini_mcp_<domain>/python3.13libs/houdini_mcp_<domain>/<module>.py   <- this file

Rules for writing tools:

1. Attach `@tool()`. The name is the function name. The docstring goes to the model as is.
   The first paragraph is a one-line summary (used in the README table), the body after it says when to use it and what to watch out for,
   and the `Args:` section describes each argument - this becomes the argument description in the MCP input schema.
   The Args section is dropped from the tool description (so the same text does not go twice).
2. Add type hints. The MCP input schema is built from the signature. If the values come from a fixed set,
   write `typing.Literal[...]` - it goes out as an enum in the schema and the model can pick.
3. A tool that changes the scene gets `@undoable("English label")` below `@tool()`.
   A tool that creates nodes takes `comment` as an argument without a default.
4. A tool that touches `hou` does not touch affinity. With the default "main",
   the server hands it to the Houdini main thread on its own.
5. Do not import other tool packs. Copy any helpers you need into the pack.
6. A tool that opens Houdini UI does not use a modal window. A window that waits until the user closes it, like `hou.ui.displayMessage`,
   blocks the main thread, and every tool call that arrives in the meantime times out.

For failures, just raise an exception. The message goes to the model as is, so also say
what to fix. It is logged automatically along with which pack it came from.

Tools that return the pack and tool lists are not placed here - the core's get_entries / describe_tool
provide them. A pack is registered as an entry and its tools are loaded at load_package (houdini_mcp.pack).
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool

DialogKind = Literal["info", "warning"]

DIALOG_TITLE = "Houdini MCP"
"""Kept in English because it is a string shown in Houdini."""


@tool()
def hello_houdini(message: str = "Hello, Houdini!", kind: DialogKind = "info") -> dict[str, Any]:
    """Show a small dialog in Houdini (example tool of the example pack).

    Shows the shape of a tool: the docstring is what the model reads, typed arguments
    become the input schema, and a fixed choice set written as Literal goes out as an enum.
    The dialog is non-modal: the call returns at once and the window stays until the user
    closes it. A modal dialog (hou.ui.displayMessage) would block Houdini's main thread, so
    every later tool call would time out until someone clicks OK. Needs a GUI session. The
    text appears in Houdini, so write it in English.

    Args:
        message: Text shown in the dialog, in English.
        kind: Dialog icon: info or warning.
    """
    import hou

    if not message or not message.strip():
        raise ValueError('message is empty. Pass the text to show, e.g. "Hello, Houdini!".')
    if kind not in ("info", "warning"):
        raise ValueError(f"kind must be info or warning: {kind!r}")
    if not hou.isUIAvailable():
        raise ValueError(
            "hello_houdini needs a GUI Houdini session; this one has no UI (hython or batch). "
            "Run it against the MCP server started in the Houdini GUI."
        )
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:  # Houdini before PySide6 ships PySide2
        from PySide2 import QtCore, QtWidgets

    icons = {
        "info": QtWidgets.QMessageBox.Icon.Information,
        "warning": QtWidgets.QMessageBox.Icon.Warning,
    }
    # Parent it to the main window - even if the Python-side reference disappears, Qt holds the window, and it is deleted when closed.
    dialog = QtWidgets.QMessageBox(hou.qt.mainWindow())
    dialog.setWindowTitle(DIALOG_TITLE)
    dialog.setIcon(icons[kind])
    dialog.setText(message.strip())
    dialog.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Ok)
    dialog.setWindowModality(QtCore.Qt.WindowModality.NonModal)
    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()
    return {"shown": True, "title": DIALOG_TITLE, "message": message.strip(), "kind": kind}
