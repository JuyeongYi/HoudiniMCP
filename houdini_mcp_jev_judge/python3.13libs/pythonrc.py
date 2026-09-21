"""houdini_mcp_jev_judge 팩 등록 진입점.

서버 패키지가 없거나 깨져도 Houdini 기동을 막지 않는다.
"""

try:
    from houdini_mcp import get_registry  # noqa: F401
    from houdini_mcp.pack import register_pack

    register_pack("houdini_mcp_jev_judge")
except Exception as exc:  # noqa: BLE001 - 어떤 이유로든 Houdini 를 막지 않는다
    print(f"houdini_mcp_jev_judge: 등록하지 못했습니다 ({exc})")
