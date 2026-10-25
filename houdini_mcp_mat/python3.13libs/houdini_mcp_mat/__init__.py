"""Material and look-dev tools: create, texture, assign, validate and save shaders.

Goes beyond creating and wiring nodes: results are checked with the specialist
libraries bundled with Houdini 22 (MaterialX validation, OIIO texture inspection,
UsdShade binding queries, OCIO colour spaces).

    MaterialX 1.39.5   shader graph validation and the preset storage format
    OpenImageIO 2.5    open files before attaching textures to check resolution, channels and usage
    pxr (OpenUSD)      real binding queries through UsdShade
    PyOpenColorIO 2.5  colorspace list from the OCIO config

    build      material authoring (wiring shaders, port lookup and graph structure are base tools)
    query      material lookup and MaterialX validation
    assign     material assignment and checking the actual binding (SOP attribute / LOP UsdShade)
    texture    texture attachment (including normal map and displacement wiring) and OIIO inspection
    color      OCIO colorspace lookup and assignment
    preset     save/load as MaterialX documents

Boundary with `houdini_mcp_lop`: **the material itself is this pack, the stage in general is lop.**
This pack touches USD only for UsdShade (materials and bindings). Prim queries,
layer stacks, composition, lights and variants are handled by the lop pack.

No module is imported here. register_pack reads TOOL_MODULES and loads them one by one in
isolation, so even if one module is broken the remaining tools still get registered.
"""

TOOL_MODULES = (
    "build",
    "query",
    "assign",
    "texture",
    "color",
    "preset",
)
