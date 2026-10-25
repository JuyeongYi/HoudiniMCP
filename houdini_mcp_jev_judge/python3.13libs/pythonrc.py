"""houdini_mcp_jev_judge pack registration entry point.

Even if the server package is missing or broken, it does not block Houdini startup.
"""

try:
    from houdini_mcp import get_registry  # noqa: F401
    from houdini_mcp.pack import register_pack

    register_pack("houdini_mcp_jev_judge")
except Exception as exc:  # noqa: BLE001 - never block Houdini, whatever the reason
    print(f"houdini_mcp_jev_judge: could not register ({exc})")
