"""houdini_mcp_dop_rbd entry point. Registers the tools with the registry.

pythonrc.py runs in every package on HOUDINI_PATH, and always runs before the
server package's uiready.py. So the load order between packs does not matter.

A missing or broken server package does not block Houdini startup. In that case
only this pack's tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_dop_rbd"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not just ImportError. Houdini must start normally even
    # if the server package is broken.
    print(f"[{PACKAGE}] could not load houdini_mcp, so no tools are registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
