"""Copernicus (COP) tools: preview node output as images, read layer statistics, validate network wiring, and export layers to files through image ROPs. Legacy COP2 is not supported.

    preview  cop_preview (a node's outputs as a picture), cop_layer_info (layer numbers)
    network  validate_cop_network (connection check)
    export   export_cop_layers (export with an `image` ROP and read back to verify)

Before building, look at connector names and data types through `ports` of base
`node_type_info(category="Cop", type_name=...)` (audit D3, 2026-09-29) - this pack's own
`cop_node_ports` was removed.

Why it was made (2026-09-13, castle destruction scene): stone and ground textures were made
with COP but there was no way to view the result, so they were exported to files and PNGs
were made with external tools. Single-channel maps came out black, so they were attached to
materials with effectively no verification, and it showed up in the render as a sponge-like
quality. The model must be able to see directly what corresponds to COP's composite view.

The old COP2 (cop2net) is not handled. Only Copernicus (copnet) from Houdini 20.5 on is accepted.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

TOOL_MODULES = ("preview", "network", "export")
