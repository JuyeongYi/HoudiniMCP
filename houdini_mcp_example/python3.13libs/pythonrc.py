"""Entry point of houdini_mcp_example. Registers the tools in the registry.

pythonrc.py runs for every package on HOUDINI_PATH, and always runs before the server package's
uiready.py. So there is no need to care about load order between packs.

Houdini startup is not blocked even if the server package is missing or broken. In that case only this pack's
tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_example"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not just ImportError. Even if the server package is broken,
    # Houdini must come up normally.
    print(f"[{PACKAGE}] Could not read houdini_mcp, so the tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
