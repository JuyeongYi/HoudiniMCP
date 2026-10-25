"""Entry point of houdini_mcp_base. Registers its tools in the registry.

pythonrc.py runs in every package on HOUDINI_PATH, and always runs before the
uiready.py of the server package. So there is no need to worry about load order between packs.

It does not block Houdini startup even if the server package is missing or broken. In that case only
this pack's tools drop out.
"""

import traceback

PACKAGE = "houdini_mcp_base"

try:
    from houdini_mcp.pack import register_pack
except Exception:
    # Catch anything, not just ImportError. Houdini must start normally even if
    # the server package is broken.
    print(f"[{PACKAGE}] could not load houdini_mcp; tools are not registered.")
    traceback.print_exc()
else:
    register_pack(PACKAGE)
