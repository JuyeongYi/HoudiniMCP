"""houdini_mcp_groom entry point. Registers the tools in the registry.

pythonrc.py runs in every package on HOUDINI_PATH and always runs before the server
package's uiready.py. So the load order between packs does not need attention.

Even if the server package is missing or broken, it does not block Houdini startup. In that
case only this pack's tools are missing.
"""

import traceback

PACKAGE = "houdini_mcp_groom"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not only ImportError. Houdini must start normally even if
    # the server package is broken.
    print(f"[{PACKAGE}] could not import houdini_mcp, so the tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
