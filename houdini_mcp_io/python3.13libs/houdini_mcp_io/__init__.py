"""Import/export pack: moves data between the scene and disk (native geometry, USD, Alembic, FBX, glTF, loading files).

    export       native geometry export (Geometry ROP) and format guidance
    usd          USD export. Written with the USD ROP in /stage and reopened with pxr
    interchange  Alembic, FBX and glTF export. Each is written by its own ROP and verified per format
    load         bring files into the scene (`import` is a reserved word, so the module is named load)

    _paths / _rop / _common  helpers without tools. The needed parts were copied from base
                              (packs do not import each other)

This pack departs from the existing implementation at two points.

1. **What writes is a ROP.** It is left in the scene with a name and a comment, so a person can
   run the same output again. Foreground and background use the same ROP; only the way it runs differs.
2. **It does not stop at writing.** The exported file is reopened with a reader that fits the format
   and the point/primitive counts are compared. If they do not match, it says they do not match.
   `hou.Geometry.saveToFile()` and the Geometry ROP accept `.usd` / `.abc` / `.fbx` extensions
   and still write ASCII `.geo` as the content (confirmed by measurement). Without reading it back
   this lie cannot be caught.

Listing the scene's file references, collecting them, replacing paths and judging portability are handled by `deps` /
`portability` of houdini_mcp_base, image contents by `image_info` of houdini_mcp_render, and KineFX
character FBX by houdini_mcp_rig.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by
one in isolation, so a broken module does not stop the other tools from registering.
"""

TOOL_MODULES = (
    "export",
    "usd",
    "interchange",
    "load",
)
