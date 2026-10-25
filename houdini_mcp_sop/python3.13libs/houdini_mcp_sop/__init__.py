"""SOP tool pack: merge and copy to points, loop blocks, attributes with explicit type
info, and checks (mesh validity, UV quality, before/after cook reports, nearest/ray/volume
queries). Single-node edits such as bevel, extrude, transform, boolean or UV projection
need no tool here: use create_node + set_parms (base).

Context-independent queries (`geometry_stats`, `list_attributes`, `attrib_stats`,
`group_members`, `prim_intrinsics`, ...) moved to the geometry module of `houdini_mcp_base`.
This pack holds only what is meaningful in SOPs. This pack does not import base -
packs are independent of each other.

Thin wrappers that just place one node and set parameters (primitive/curve creation, bevel,
extrude, bridge, revolve, boolean, convert, triangulate, remesh, reduce, transform, delete, normal,
group, UV projection / auto UV) are not provided. base's create_node + set_parms covers all of them.
Only what is used often or carries knowledge that a single node does not cover is kept.

        create     copy to points, merge SOPs (merge)
        attribs    create attributes - takes class, data type and type info per element, via a single detail
                              wrangle (attribcreate cannot set matrix/int type info); .npy dump for analysis
        typeinfo   fix the type info of existing attributes (a single detail wrangle)

Modules without tools:

        _attribtypes  type info vocabulary (12 VEX names), matching data shapes, HOM readout - used by attribs and typeinfo
        uv         UV quality report
        loops      loop blocks (For-Each / repeat)
        check      inspection of existing SOPs - mesh validity, before/after cook comparison
        query      proximity queries, ray intersection, volumes

The manipulation tools of this pack do not stop at creating a node. They always cook and return the
before/after statistics, so the model does not have to ask again whether the change took effect.
On failure they delete the nodes that call created and restore the display flag.

No module is imported here. register_pack reads TOOL_MODULES and loads them one by one in
isolation, so even if one module is broken the remaining tools still get registered.
"""

TOOL_MODULES = (
    "create",
    "attribs",
    "typeinfo",
    "uv",
    "loops",
    "check",
    "query",
)
