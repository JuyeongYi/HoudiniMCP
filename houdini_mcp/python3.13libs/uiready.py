"""Start the MCP server after the Houdini UI is ready.

This file is the entry point of the server package. Why uiready.py was chosen:

  - It runs for every package on HOUDINI_PATH (not just one winning, like 123.py).
  - It runs after all tool packages' pythonrc.py have finished. Houdini guarantees the
    stage boundary, so at this point every tool is already registered in the registry.
  - The UI is fully up, so hdefereval's event loop can be trusted.

If AUTO_ENABLE_HOUDINI_MCP=0 the server is not started. In that case turn it on with the button
of the "Houdini MCP" shelf (houdini_mcp.shelf).

The basis is fixed in the measurement tests of tests/package_order.
"""

import traceback

INSTALL_CMD = '"$HFS/bin/hython" -m pip install -r requirements.txt'


def _sdk_hint() -> str:
    """Build a notice matching the reason the SDK import failed.

    Not installed at all and a version mismatch call for different actions. Since FastMCP became
    MCPServer in 2.0, the import fails the same way even if 1.x is installed.
    """
    try:
        from importlib.metadata import version

        installed = version("mcp")
    except Exception:  # noqa: BLE001 - when it is not installed at all
        return (
            f"Could not find the MCP SDK, so the server is not started. Install it into "
            f"Houdini's Python:  {INSTALL_CMD}"
        )
    return (
        f"The server cannot be started with the installed mcp {installed}. 2.2 or later is required "
        f"(FastMCP became MCPServer in 2.0). Update it:  {INSTALL_CMD}"
    )


def _main() -> None:
    try:
        from houdini_mcp.logs import configure, get_logger
    except Exception:
        # If even the logger cannot be obtained, the package path itself is wrong.
        print("[houdini_mcp] Could not load the package. Check the hpath setting.")
        traceback.print_exc()
        return

    log_path = configure()
    log = get_logger("startup")
    if log_path is not None:
        log.info("Log file: %s", log_path)

    # Pack registration (pythonrc) is done. Apply HOUDINI_MCP_PRELOAD in name order and warn about
    # patterns that match nothing. This is done even when the server is not auto-started - turning it on from the shelf
    # must start with the same tool list.
    try:
        from houdini_mcp import pack

        pack.apply_preload()
        pack.warn_unmatched()
    except Exception:
        log.exception("Could not preload. Packs can be loaded with load_package.")

    try:
        from houdini_mcp import server
    except ImportError:
        log.error("%s", _sdk_hint())
        log.debug("%s", traceback.format_exc())
        return

    if not server.auto_enable():
        log.info(
            "%s=0, so the server is not started automatically. Turn it on with the button of the Houdini MCP shelf.",
            server.AUTO_ENABLE_ENV,
        )
        return

    try:
        server.start()
    except Exception:
        # A server failure must not block Houdini startup.
        log.exception("Failed to start the server. Houdini can still be used.")


_main()
