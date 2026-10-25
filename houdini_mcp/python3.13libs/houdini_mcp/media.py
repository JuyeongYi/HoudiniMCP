"""Helpers for when a tool returns media such as images.

The MCP SDK is imported inside the function. Tool packs must be able to register regardless of whether the SDK
exists - tool packs register at the pythonrc stage, and if the SDK were pulled in then, the whole pack
would fail to register in an environment without the SDK.
"""

from __future__ import annotations

from typing import Any

IMAGE_FORMATS = ("png", "jpg", "jpeg", "exr")


def image_result(data: bytes, image_format: str = "png") -> Any:
    """Wrap bytes as MCP image content.

    If a tool returns this, the model can actually see the picture.

    Args:
        data: Image bytes.
        image_format: Format name without extension. png, jpg, etc.
    """
    from mcp.server.mcpserver.utilities.types import Image

    return Image(data=data, format=image_format)
