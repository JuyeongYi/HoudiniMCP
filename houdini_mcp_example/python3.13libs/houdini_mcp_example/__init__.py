"""Minimal example pack showing how to write a tool pack. Not loaded by default.

The package JSON is kept out of Houdini's reading by its extension, `packages/houdini_mcp_example.json.example`.
When making a new pack, copy this pack and drop the `.example` from the JSON name.
To try it out, copy the JSON as `.json`.

If you list module names containing tools in TOOL_MODULES, register_pack reads them one at a time.
The reason modules are not imported here is so that
the rest still register even if one is broken.
"""

TOOL_MODULES = ("tools",)
