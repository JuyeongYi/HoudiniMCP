"""LOP / Solaris / USD tools: query and edit the composed USD stage (prims, attributes, layers, composition arcs, layout, cameras, lights, validation).

Works on the composed stage from `hou.LopNode.stage()` rather than LOP node parameters, so results reflect the actual values after sublayers, references, payloads, variants and inherits are combined.

        stage        stage queries - summary, hierarchy, search, prim details (a light gets a light section)
        schema       USD schema queries - prim types, API schemas and their attributes
        attrs        read/write USD attributes - several at once with one node, apply the defining API schema
        layers       layer stack and tracing where a value comes from (prim_origin)
        composition  composition arcs - references, payloads, sublayers, variants
        layout       layout writes - prim transforms, active/inactive, bringing in SOPs
        camera       creating and framing USD cameras
        lights       UsdLux lights - list, create, link (read values via prim_info, edit via set_usd_attribute)
        lightrig     default lighting for verification (3 points relative to target/camera + dome)
        check        stage validation

Shared helpers without tools are not put in TOOL_MODULES: usdcommon, _paths (paths),
_schemas (schema registry), _lightcommon (light summary / the light section of prim_info).
This pack does not import other tool packs (pack independence).

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by
one in isolation, so a broken module does not stop the other tools from registering.
"""

TOOL_MODULES = (
    "stage",
    "schema",
    "attrs",
    "layers",
    "composition",
    "layout",
    "camera",
    "lights",
    "lightrig",
    "check",
)
