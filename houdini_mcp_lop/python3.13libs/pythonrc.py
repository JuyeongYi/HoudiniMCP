"""houdini_mcp_lop entry point. Registers the tools in the registry.

Does not block Houdini startup even if the server package is missing or broken. In that case only
this pack's tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_lop"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not just ImportError. Even if the server package is broken,
    # Houdini must still start normally.
    print(f"[{PACKAGE}] Could not read houdini_mcp, so the tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
