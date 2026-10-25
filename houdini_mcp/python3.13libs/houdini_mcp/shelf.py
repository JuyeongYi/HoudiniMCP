"""Functions called by the buttons of the "Houdini MCP" shelf. See houdini_mcp/toolbar/houdini_mcp.shelf.

A window for people who turned off auto start with AUTO_ENABLE_HOUDINI_MCP=0 to turn the server on and off only when needed.
Results are reported with the status bar and dialogs - the person who pressed a shelf button is not watching the log file.
These strings appear in the Houdini UI, so they are written in English (CLAUDE.md).

Not an MCP tool (the core owns no tools). It is called by a person, not through the registry.
"""

from __future__ import annotations

import hou

INSTALL_CMD = '"$HFS/bin/hython" -m pip install -r requirements.txt'
TITLE = "Houdini MCP"


def _notify(message: str, severity: hou.severityType = hou.severityType.Message) -> None:
    hou.ui.setStatusMessage(f"{TITLE}: {message}", severity=severity)


def _server_module():
    """The server module. If the SDK is missing or the version does not match, show an install notice and return None."""
    try:
        from houdini_mcp import server
    except ImportError as exc:
        hou.ui.displayMessage(
            "Cannot start the MCP server: install the MCP SDK (mcp 2.2 or later) "
            "into Houdini's Python.",
            details=f"{INSTALL_CMD}\n\n{exc}",
            severity=hou.severityType.Error,
            title=TITLE,
        )
        return None
    return server


def start() -> None:
    """Turn the server on. If already on, only report the address."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if instance.is_running:
        _notify(f"already running - {instance.url}")
        return
    try:
        instance.start()
    except Exception as exc:  # noqa: BLE001 - if the button ends with an exception, the person cannot see the cause
        hou.ui.displayMessage(
            "Failed to start the MCP server.",
            details=repr(exc),
            severity=hou.severityType.Error,
            title=TITLE,
        )
        return
    if instance.is_running:
        _notify(f"server started - {instance.url}")
    else:
        # If another Houdini is using the port, start() only leaves a warning and returns.
        _notify(
            f"server not started - port {instance.port} is used by another process. "
            f"Restart Houdini with a different HOUDINI_MCP_PORT.",
            hou.severityType.Warning,
        )


def stop() -> None:
    """Turn the server off."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if not instance.is_running:
        _notify("server is not running.")
        return
    if instance.stop():
        _notify("server stopped.")
    else:
        _notify("server thread did not stop in time; restart Houdini.", hou.severityType.Warning)


def toggle() -> None:
    """Turn it on if off; if on, show the address and ask whether to turn it off."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if not instance.is_running:
        start()
        return
    choice = hou.ui.displayMessage(
        f"The MCP server is running.\n{instance.url}",
        buttons=("Stop", "Close"),
        default_choice=1,
        close_choice=1,
        title=TITLE,
    )
    if choice == 0:
        stop()
