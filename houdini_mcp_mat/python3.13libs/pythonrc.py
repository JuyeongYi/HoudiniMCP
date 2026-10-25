"""houdini_mcp_mat entry point. Registers the tools in the registry.

Even if the server package is missing or broken, it does not block Houdini startup. In that case only this pack's
tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_mat"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not only ImportError. Houdini must still start normally
    # even when the server package is broken.
    print(f"[{PACKAGE}] could not read houdini_mcp, so the tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
