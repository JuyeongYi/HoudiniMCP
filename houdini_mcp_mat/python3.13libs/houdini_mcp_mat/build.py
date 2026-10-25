"""Create materials (materialx / karma / usdpreview / principled).

Wiring and unwiring shader nodes, and looking at ports (input/output names and types), have no
dedicated tool in this pack. They are concepts independent of the network type, so base handles them
(no tool duplication):

    wire/unwire      base `connect_nodes` / `disconnect_input` - take port names and
                     VOPs check the data type
    port lookup      ports of base `node_info` (instances, including connection state),
                     ports of `node_type_info` (types)
    graph structure  base `network_graph` - port names are carried on the edges

Shader parameter values (including colors and vectors) are also accepted by base's `set_parms`, which takes list values
as a parmTuple.

There are four material families in Houdini 22 (sorted out by measurement).

    materialx   mtlxstandard_surface + mtlxdisplacement. Karma's default path, and
                can be exported as a MaterialX document. Used as the default.
    karma       the above plus kma_material_properties. Karma-specific properties
                can be set but it cannot be exported to MaterialX (confirmed by measurement).
    usdpreview  usdpreviewsurface. For interoperability / preview. Lowest expressiveness.
    principled  principledshader::2.0. renderMask is "VMantra OGL" -
                the Mantra-era path. Use only when touching legacy scenes.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal


from houdini_mcp import tool, undoable

from .common import (
    KIND_KARMA,
    build_material,
    KIND_MATERIALX,
    KIND_PRINCIPLED,
    KIND_USD_PREVIEW,
    material_kind,
    node_summary,
    require_comment,
    set_comment,
    terminal_shader,
    vop_container,
)

KINDS = (KIND_MATERIALX, KIND_KARMA, KIND_USD_PREVIEW, KIND_PRINCIPLED)

RENDERERS = {
    KIND_MATERIALX: "Karma (CPU/XPU), and any MaterialX-aware renderer",
    KIND_KARMA: "Karma (CPU/XPU) only",
    KIND_USD_PREVIEW: "USD Preview / Hydra Storm, and as a fallback everywhere",
    KIND_PRINCIPLED: "Mantra (legacy). Karma support is partial",
}


@tool()
@undoable("Create material")
def create_material(
    parent: str,
    name: str,
    comment: str,
    kind: Literal["materialx", "karma", "usdpreview", "principled"] = "materialx",
) -> dict[str, Any]:
    """Create a material with its shader nodes and output wiring already in place.

    Builds the same way the Houdini shelf tools do (voptoolutils), so the surface
    and displacement outputs come pre-connected instead of an empty subnet.

    If unsure about kind, use "materialx": the standard Karma path in Houdini 22,
    and it can be saved as a MaterialX document for other DCCs.

    Give name a role (wall_stone, banner_cloth), not a default like material1.
    Name and comment are stored in the scene file, so write them in English.

    Args:
        parent: Network that will hold the material, e.g. /mat, /stage/materiallibrary1.
        name: Material name showing its role, e.g. wall_stone.
        comment: Why this material exists. Required, in English.
            e.g. "Weathered sandstone for the castle wall".
        kind: Material family. materialx (default; Karma standard, saveable as .mtlx) /
            karma (adds Karma-only properties, cannot be saved as .mtlx) /
            usdpreview (interop, Storm preview) / principled (legacy Mantra).
    """
    comment = require_comment(comment, "this material")
    if kind not in KINDS:
        raise ValueError(
            f"kind is {kind!r}; it must be one of: {', '.join(KINDS)}. "
            f"If unsure, use 'materialx'."
        )

    container = vop_container(parent)
    material = build_material(container, name, kind)
    set_comment(material, comment)
    material.moveToGoodPosition()

    shaders = [
        node_summary(child)
        for child in material.children()
        if child.type().name() not in ("subinput", "suboutput", "subnetconnector")
    ]
    return {
        "path": material.path(),
        "name": material.name(),
        "kind": material_kind(material),
        "comment": material.comment(),
        "type": material.type().name(),
        "outputs": list(material.outputNames()),
        "shaders": shaders,
        "surface_shader": (
            terminal_shader(material).path()
            if terminal_shader(material) is not None
            else None
        ),
        "renderers": RENDERERS[kind],
        "materialx_exportable": kind in (KIND_MATERIALX,),
        "next": (
            "Attach textures with assign_texture, verify with validate_material, "
            "then bind to geometry with assign_material."
        ),
    }
