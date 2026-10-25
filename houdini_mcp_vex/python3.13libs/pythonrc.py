"""houdini_mcp_vex entry point. Registers the tools in the registry.

pythonrc.py runs in every package on HOUDINI_PATH, and always runs before the server
package's uiready.py. So the load order between packs does not matter.

It does not block Houdini startup even if the server package is missing or broken. In that
case only this pack's tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_vex"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not only ImportError. Houdini must start normally even if
    # the server package is broken.
    print(f"[{PACKAGE}] Could not load houdini_mcp; tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
