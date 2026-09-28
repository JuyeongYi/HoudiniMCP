# houdini_mcp_lop

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_lop.json` |
| requires | `houdini_mcp` |
| Tools | 27 |
| Modules (`TOOL_MODULES`) | `stage`, `schema`, `attrs`, `layers`, `composition`, `layout`, `camera`, `lights`, `lightrig`, `check` |

## Overview

```text
LOPs / Solaris / USD tool pack.

This pack treats USD **as the composed stage, not as LOP node parameters**. It queries the
`pxr.Usd.Stage` returned by `hou.LopNode.stage()` directly, so it sees the **actual values** after
sublayers, references, payloads, variants and inherits have been layered. Reading node parameters
ignores composition and gives wrong answers.

    stage        stage queries - summary, hierarchy, search, prim details
    schema       USD schema queries - prim types, API schemas and their properties
    attrs        reading and writing USD attributes
    layers       layer stack and tracing where values come from (prim_origin)
    composition  composition arcs - references, payloads, sublayers, variants
    layout       layout writes - prim transforms, active/inactive, bringing in SOPs
    camera       creating and framing USD cameras
    lights       UsdLux lights - create, edit, link
    lightrig     default lighting for checking (3-point relative to target and camera, plus a dome)
    check        stage validation

Shared helpers without tools are not in TOOL_MODULES: usdcommon, _paths (paths),
_schemas (schema registry), _lightcommon (light vocabulary). This pack does not import other tool
packs (pack independence).

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`stage_info`](#stage_info) | `stage` | Stage summary - prim count, distribution by type, layer count, up axis, units, time range. |  |
| [`list_prims`](#list_prims) | `stage` | Walks the hierarchy with depth and count limits. |  |
| [`find_prims`](#find_prims) | `stage` | Finds prims with a Houdini prim pattern. |  |
| [`prim_info`](#prim_info) | `stage` | Everything about one prim - type, schemas, visibility, bounds, material binding, variants. |  |
| [`prim_stats`](#prim_stats) | `stage` | Statistics under a prim - counts by type, amount of geometry, kind, payload load state. |  |
| [`usd_schema_info`](#usd_schema_info) | `schema` | Lists USD prim types and API schemas, and the properties one schema defines (name, type, default). |  |
| [`list_usd_attributes`](#list_usd_attributes) | `attrs` | A prim's attribute list - name, type, whether a value is authored, whether it varies over time. |  |
| [`get_usd_attribute`](#get_usd_attribute) | `attrs` | Reads an attribute value as it is after composition. |  |
| [`set_usd_attribute`](#set_usd_attribute) | `attrs` | Sets an attribute value by inserting a `pythonscript` LOP. | ✓ |
| [`layer_stack`](#layer_stack) | `layers` | The stage's root layer stack - which layers are stacked in what order. |  |
| [`layer_contents`](#layer_contents) | `layers` | Shows a layer's actual contents as USDA text. |  |
| [`prim_origin`](#prim_origin) | `layers` | **Which arc of which layer** this prim's (or attribute's) value came from. |  |
| [`composition_arcs`](#composition_arcs) | `composition` | Every composition arc on this prim - what was pulled in from where. |  |
| [`set_variant`](#set_variant) | `composition` | Selects a variant by inserting a `setvariant` LOP. | ✓ |
| [`add_reference`](#add_reference) | `composition` | Adds a reference, payload, inherit or specialize by inserting a `reference` LOP. | ✓ |
| [`add_sublayer`](#add_sublayer) | `composition` | Lays a USD file as a sublayer by inserting a `sublayer` LOP. | ✓ |
| [`set_prim_transform`](#set_prim_transform) | `layout` | Places a prim at this position, rotation and scale (absolute values) by inserting a `pythonscript` LOP. | ✓ |
| [`set_prim_active`](#set_prim_active) | `layout` | Deactivates or reactivates prims by inserting a `configureprimitive` LOP. | ✓ |
| [`import_sop`](#import_sop) | `layout` | Brings SOP geometry into the stage by inserting a `sopimport` LOP. | ✓ |
| [`create_camera`](#create_camera) | `camera` | Creates a USD camera (camera LOP). Given frame_prims, places it so those prims fill the frame. | ✓ |
| [`list_lights`](#list_lights) | `lights` | Every light in the stage - type, intensity, color, position. |  |
| [`light_info`](#light_info) | `lights` | Everything about one light - intensity, color, shape, shaping, shadows, linking, transform. |  |
| [`create_light`](#create_light) | `lights` | Creates a UsdLux light (light / domelight LOP). | ✓ |
| [`set_light`](#set_light) | `lights` | Changes properties of an existing light prim by inserting a `pythonscript` LOP. | ✓ |
| [`set_light_link`](#set_light_link) | `lights` | Sets which geometry a light illuminates (or casts shadows on) - light linking. | ✓ |
| [`create_light_rig`](#create_light_rig) | `lightrig` | Default lighting for checking - a 3-point rig (key/fill/rim) relative to the target and camera, plus an environment dome. | ✓ |
| [`validate_stage`](#validate_stage) | `check` | Scans the stage for common problems - broken asset paths, empty prims, missing bindings. |  |

## Details by module

### `stage`

Tools that query the composed USD stage.

#### stage_info

```python
stage_info(lop: str = DEFAULT_LOP, frame: float | None = None)
```

Stage summary - prim count, distribution by type, layer count, up axis, units, time range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node path. Given a LOP network (default /stage), looks at the display node's stage. |
| `frame` | `float \| None` | `None` | Looks at the stage cooked at this frame. Defaults to the current frame. |

#### list_prims

```python
list_prims(lop: str = DEFAULT_LOP, root: str = '/', depth: int = 2, limit: int = 200, include_inactive: bool = False, frame: float | None = None)
```

Walks the hierarchy with depth and count limits.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `root` | `str` | `'/'` | Prim path to start from. "/" is the whole stage. |
| `depth` | `int` | `2` | How many levels to descend below root. 1 means direct children only. |
| `limit` | `int` | `200` | Upper limit on prims returned. Stages are large, so always set it. |
| `include_inactive` | `bool` | `False` | If True, inactive prims are included. |
| `frame` | `float \| None` | `None` | Looks at the stage cooked at this frame. |

#### find_prims

```python
find_prims(lop: str = DEFAULT_LOP, pattern: str = '/**', limit: int = 200, traversal: Traversal = 'default')
```

Finds prims with a Houdini prim pattern.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `pattern` | `str` | `'/**'` | Prim pattern. Examples: "/world/**", "%type:Mesh", "/world/** & %kind:component" |
| `limit` | `int` | `200` | Upper limit on prims returned. |
| `traversal` | `Traversal` | `'default'` | Traversal condition. One of "default" (active, defined, loaded), "all" (everything including inactive), "defined", "active", "loaded". |

#### prim_info

```python
prim_info(lop: str = DEFAULT_LOP, primpath: str = '/', include_attributes: bool = True, frame: float | None = None)
```

Everything about one prim - type, schemas, visibility, bounds, material binding, variants.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. Example: /world/ball |
| `include_attributes` | `bool` | `True` | If True, also returns attribute names and whether each has a value. Read the values themselves with get_usd_attribute. |
| `frame` | `float \| None` | `None` | Looks at the stage cooked at this frame. |

#### prim_stats

```python
prim_stats(lop: str = DEFAULT_LOP, primpath: str = '/', geometry_counts: bool = True, frame: float | None = None)
```

Statistics under a prim - counts by type, amount of geometry, kind, payload load state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path to compute statistics for. "/" is the whole stage. |
| `geometry_counts` | `bool` | `True` | If True, also counts points and polygons. Turn it off if heavy. |
| `frame` | `float \| None` | `None` | Looks at the stage cooked at this frame. |

### `schema`

USD schema queries - prim types and API schemas, and the properties they define.

#### usd_schema_info

```python
usd_schema_info(name: str | None = None, query: str | None = None, kind: SchemaKind = 'all', property_query: str | None = None, limit: int = MAX_PROPERTIES)
```

Lists USD prim types and API schemas, and the properties one schema defines (name, type, default).

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Schema to look at in detail. Examples: "SphereLight", "UsdGeomCamera", "ShapingAPI". If omitted, returns the list. |
| `query` | `str \| None` | `None` | Only list entries whose names contain this text (case-insensitive). Not used when name is given. |
| `kind` | `SchemaKind` | `'all'` | List filter. "all", "typed" (prim types), "api" (API schemas). |
| `property_query` | `str \| None` | `None` | With name, only properties whose names contain this text. Examples: "shadow", "intensity". |
| `limit` | `int` | `MAX_PROPERTIES` | Upper limit on schemas or properties returned. |

### `attrs`

Read and write USD attributes.

#### list_usd_attributes

```python
list_usd_attributes(lop: str = DEFAULT_LOP, primpath: str = '/', authored_only: bool = True, frame: float | None = None)
```

A prim's attribute list - name, type, whether a value is authored, whether it varies over time.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `authored_only` | `bool` | `True` | If True, only attributes with authored values. If False, everything the schema defines too (dozens). |
| `frame` | `float \| None` | `None` | Looks at the stage cooked at this frame. |

#### get_usd_attribute

```python
get_usd_attribute(lop: str = DEFAULT_LOP, primpath: str = '/', name: str = '', frame: float | None = None, max_array: int = 16)
```

Reads an attribute value as it is after composition.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `name` | `str` | `''` | Attribute name. Examples: radius, points, inputs:intensity |
| `frame` | `float \| None` | `None` | Reads the value at this time. If omitted, the default value. |
| `max_array` | `int` | `16` | Upper limit on elements returned from array values. |

#### set_usd_attribute

```python
set_usd_attribute(lop: str, primpath: str, name: str, value: UsdValue, comment: str, type_name: str | None = None, frame: float | None = None, node_name: str | None = None)
```

Sets an attribute value by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path that becomes the input of the edit. Given a network, its display node. |
| `primpath` | `str` | required | Prim path to set the value on. |
| `name` | `str` | required | Attribute name. Examples: radius, inputs:intensity, visibility |
| `value` | `UsdValue` | required | Value to set. Vectors and arrays as lists. Examples: 2.5, [1,0,0], [[0,0,0],[1,1,1]] |
| `comment` | `str` | required | Why this edit is needed. Kept as the node comment. Write it in English. |
| `type_name` | `str \| None` | `None` | USD type when creating a new attribute. Examples: double, float3, token, float3[], asset, color3f. Ignored for existing attributes. |
| `frame` | `float \| None` | `None` | Sets the value as a time sample at this time. If omitted, the default value. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the attribute name if omitted. |

### `layers`

The layer stack and **where values come from**.

#### layer_stack

```python
layer_stack(lop: str = DEFAULT_LOP, include_session: bool = False)
```

The stage's root layer stack - which layers are stacked in what order.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `include_session` | `bool` | `False` | If True, also returns the session layer (viewport overrides, solo, visibility toggles and so on). Usually not needed. |

#### layer_contents

```python
layer_contents(lop: str = DEFAULT_LOP, identifier: str = '', primpath: str | None = None, max_chars: int = MAX_LAYER_CHARS)
```

Shows a layer's actual contents as USDA text.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `identifier` | `str` | `''` | Layer identifier. Pass what layer_stack or prim_origin returned as is. If empty, that LOP node's active layer (the root layer for nodes without an editable layer). |
| `primpath` | `str \| None` | `None` | Only this prim spec. If omitted, the whole layer. |
| `max_chars` | `int` | `MAX_LAYER_CHARS` | Upper limit on returned text length. |

#### prim_origin

```python
prim_origin(lop: str = DEFAULT_LOP, primpath: str = '/', attribute: str | None = None, frame: float | None = None)
```

**Which arc of which layer** this prim's (or attribute's) value came from.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `attribute` | `str \| None` | `None` | Given an attribute name, shows that attribute's opinion stack. If omitted, the prim's own spec stack. |
| `frame` | `float \| None` | `None` | Looks at attribute opinions at this time. |

### `composition`

Composition arcs - references, payloads, sublayers, variants, inherits.

#### composition_arcs

```python
composition_arcs(lop: str = DEFAULT_LOP, primpath: str = '/', arc_types: list[ArcType] | None = None, include_ancestral: bool = True)
```

Every composition arc on this prim - what was pulled in from where.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `arc_types` | `list[ArcType] \| None` | `None` | Only these kinds, from reference, payload, variant, inherit, specialize, relocate, root. Example: ["reference", "variant"]. All if omitted. |
| `include_ancestral` | `bool` | `True` | If False, leaves out arcs inherited from ancestors. For seeing only the arcs set directly on this prim. |

#### set_variant

```python
set_variant(lop: str, primpath: str, variant_set: str, variant: str, comment: str, node_name: str | None = None)
```

Selects a variant by inserting a `setvariant` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `primpath` | `str` | required | Path of the prim that has the variant set. |
| `variant_set` | `str` | required | Variant set name. |
| `variant` | `str` | required | Name of the variant to select. |
| `comment` | `str` | required | Why this variant. Kept as the node comment. Write it in English. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the variant name if omitted. |

#### add_reference

```python
add_reference(lop: str, primpath: str, comment: str, file_path: str | None = None, reference_type: ReferenceType = 'file', source_prim: str | None = None, create_prims: bool = True, node_name: str | None = None)
```

Adds a reference, payload, inherit or specialize by inserting a `reference` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `primpath` | `str` | required | Prim path to put the arc on. Example: /world/props/chair |
| `comment` | `str` | required | What this arc is. Kept as the node comment. Write it in English. |
| `file_path` | `str \| None` | `None` | USD file path to pull in. Only for file / payload. |
| `reference_type` | `ReferenceType` | `'file'` | "file" (reference), "payload" (deferred load), "prim" (a prim in the same stage), "inherit", "specialize". |
| `source_prim` | `str \| None` | `None` | For file / payload, the prim path to pull from the file (defaultPrim if omitted). For prim / inherit / specialize, the source prim path in the same stage, which is required. |
| `create_prims` | `bool` | `True` | Creates the target prim if it does not exist. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the target prim name if omitted. |

#### add_sublayer

```python
add_sublayer(lop: str, file_path: str, comment: str, node_name: str | None = None)
```

Lays a USD file as a sublayer by inserting a `sublayer` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `file_path` | `str` | required | USD file path to lay. |
| `comment` | `str` | required | What this layer is. Kept as the node comment. Write it in English. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the file name if omitted. |

### `layout`

Layout writes - prim transforms, active/inactive, bringing in SOP geometry.

#### set_prim_transform

```python
set_prim_transform(lop: str, primpath: str, comment: str, translate: list[float] | None = None, rotate: list[float] | None = None, scale: list[float] | None = None, space: Space = 'local', frame: float | None = None, node_name: str | None = None)
```

Places a prim at this position, rotation and scale (absolute values) by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `primpath` | `str` | required | Path of the prim to move. Example: /world/props/chair |
| `comment` | `str` | required | Why it is moved. Kept as the node comment. Write it in English. |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z]. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] (degrees, XYZ order). |
| `scale` | `list[float] \| None` | `None` | Scale [sx, sy, sz]. |
| `space` | `Space` | `'local'` | "local" (values relative to the parent) or "world" (solves the parent transform backwards so the prim ends up at these values in world space, and sets that locally). |
| `frame` | `float \| None` | `None` | Sets it as a time sample at this time. If omitted, the default value. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

#### set_prim_active

```python
set_prim_active(lop: str, primpath: str, active: bool, comment: str, node_name: str | None = None)
```

Deactivates or reactivates prims by inserting a `configureprimitive` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `primpath` | `str` | required | Prim path or prim pattern. Examples: "/world/old_tree", "/world/props/* & %type:Mesh". Inactive prims are found too. |
| `active` | `bool` | required | False deactivates, True reactivates. |
| `comment` | `str` | required | Why they are turned off or on. Kept as the node comment. Write it in English. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

#### import_sop

```python
import_sop(lop: str, sop_path: str, primpath: str, comment: str, node_name: str | None = None)
```

Brings SOP geometry into the stage by inserting a `sopimport` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node or network path used as input (usually /stage). |
| `sop_path` | `str` | required | SOP node path to bring in. Given a geo object, its display SOP. |
| `primpath` | `str` | required | Prim path to hold the geometry. Example: /world/rock |
| `comment` | `str` | required | What is brought in. Kept as the node comment. Write it in English. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

### `camera`

USD cameras - creates a camera LOP and frames it on target prims.

#### create_camera

```python
create_camera(lop: str, primpath: str, comment: str, frame_prims: str | None = None, focal: float | None = None, resolution: list[int] | None = None, direction: list[float] | None = None, padding: float = 1.1, translate: list[float] | None = None, rotate: list[float] | None = None, node_name: str | None = None)
```

Creates a USD camera (camera LOP). Given frame_prims, places it so those prims fill the frame.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node or network path used as input. |
| `primpath` | `str` | required | Prim path of the camera to create. Example: /cameras/shot_cam |
| `comment` | `str` | required | What this camera looks at. Kept as the node comment. Write it in English. |
| `frame_prims` | `str \| None` | `None` | Prim pattern to fit in the frame. Examples: "/world/hero", "/world/**", "%type:Mesh". If omitted, no framing and translate/rotate are used. |
| `focal` | `float \| None` | `None` | Focal length (mm). 50 if omitted. |
| `resolution` | `list[int] \| None` | `None` | [width, height] in pixels. The vertical aperture is matched to this ratio. Example: [1920, 1080]. Node default ratio if omitted. |
| `direction` | `list[float] \| None` | `None` | Direction from the target towards the camera [x, y, z]. Used with frame_prims. Examples: [0, 0, 1] is front-on, [1, 0, 0] from the right. If omitted, a 3/4 view from slightly right and above. |
| `padding` | `float` | `1.1` | Framing margin factor. 1.0 makes the bounding sphere fill the frame. |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z] when not framing. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] (degrees) when not framing. Cameras look down -Z. |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

### `lights`

UsdLux lights.

#### list_lights

```python
list_lights(lop: str = DEFAULT_LOP, limit: int = 200)
```

Every light in the stage - type, intensity, color, position.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `limit` | `int` | `200` | Upper limit on lights returned. |

#### light_info

```python
light_info(lop: str = DEFAULT_LOP, primpath: str = '')
```

Everything about one light - intensity, color, shape, shaping, shadows, linking, transform.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `''` | Light prim path. Find it with list_lights. |

#### create_light

```python
create_light(lop: str, light_type: LightType, primpath: str, comment: str, intensity: float | None = None, exposure: float | None = None, color: list[float] | None = None, translate: list[float] | None = None, rotate: list[float] | None = None, texture: str | None = None, properties: dict[str, Any] | None = None, node_name: str | None = None)
```

Creates a UsdLux light (light / domelight LOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. Given a network, it is appended after the display node. |
| `light_type` | `LightType` | required | One of distant, sphere, point, disk, rect, cylinder, dome. |
| `primpath` | `str` | required | Prim path of the light to create. Example: /lights/key_light |
| `comment` | `str` | required | What this light does. Kept as the node comment. Write it in English. |
| `intensity` | `float \| None` | `None` | Intensity. |
| `exposure` | `float \| None` | `None` | Exposure (stops). Intensity is multiplied by 2^exposure. |
| `color` | `list[float] \| None` | `None` | RGB. Example: [1.0, 0.95, 0.9] |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z]. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] (degrees). Lights shine along local -Z. |
| `texture` | `str \| None` | `None` | Texture (HDRI) file path for dome/rect lights. |
| `properties` | `dict[str, Any] \| None` | `None` | Other properties, with the same vocabulary as set_light - aliases (cone_angle, shadow_enable, radius ...) or USD names (inputs:shaping:cone:angle). Example: {"radius": 0.2, "shadow_color": [0.1, 0.1, 0.2]} |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

#### set_light

```python
set_light(lop: str, primpath: str, comment: str, properties: dict[str, Any] | None = None, node_name: str | None = None)
```

Changes properties of an existing light prim by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `primpath` | `str` | required | Path of the light prim to change. |
| `comment` | `str` | required | Why it is changed this way. Kept as the node comment. Write it in English. |
| `properties` | `dict[str, Any] \| None` | `None` | Property names and values. Example: {"intensity": 5.0, "color": [1, 0.9, 0.8], "cone_angle": 30, "inputs:karma:light:spread": 0.5} |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the prim name if omitted. |

#### set_light_link

```python
set_light_link(lop: str, light: str, comment: str, include: list[str] | None = None, exclude: list[str] | None = None, link: LinkKind = 'light', node_name: str | None = None)
```

Sets which geometry a light illuminates (or casts shadows on) - light linking.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path used as input. |
| `light` | `str` | required | Light prim path. Find it with list_lights. |
| `comment` | `str` | required | Why it is linked this way. Kept as the node comment. Write it in English. |
| `include` | `list[str] \| None` | `None` | Prim paths to illuminate. Example: ["/world/hero"]. All if omitted. |
| `exclude` | `list[str] \| None` | `None` | Prim paths to leave out. Example: ["/world/ground"]. |
| `link` | `LinkKind` | `'light'` | "light" (illumination) or "shadow" (shadow casting). |
| `node_name` | `str \| None` | `None` | Name of the node to create. Derived from the light name if omitted. |

### `lightrig`

Default lighting for checking - a 3-point rig placed relative to the target and camera, plus an environment dome.

#### create_light_rig

```python
create_light_rig(lop: str, comment: str, target: str | None = None, camera: str | None = None, root: str = '/lights', key_intensity: float = 3.0, fill_intensity: float = 1.0, rim_intensity: float = 2.0, dome_texture: str | None = None, dome_intensity: float = 0.3)
```

Default lighting for checking - a 3-point rig (key/fill/rim) relative to the target and camera, plus an environment dome.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node or network path used as input. |
| `comment` | `str` | required | What this rig lights. Kept as the node comment. Write it in English. |
| `target` | `str \| None` | `None` | Prim pattern of what to light. Examples: "/world/hero", "/world/**". If omitted, the bounds of the whole stage. |
| `camera` | `str \| None` | `None` | Camera prim path that sets the reference orientation. Example: /cameras/shot_cam |
| `root` | `str` | `'/lights'` | Prim path to hold the lights. Example: /lights |
| `key_intensity` | `float` | `3.0` | Key light intensity. |
| `fill_intensity` | `float` | `1.0` | Fill light intensity. |
| `rim_intensity` | `float` | `2.0` | Rim light intensity. |
| `dome_texture` | `str \| None` | `None` | HDRI file path for the environment dome. A uniform color if omitted. |
| `dome_intensity` | `float` | `0.3` | Environment dome intensity. |

### `check`

Stage validation - finds what is missing before a render.

#### validate_stage

```python
validate_stage(lop: str = DEFAULT_LOP, check_materials: bool = True, check_render: bool = True)
```

Scans the stage for common problems - broken asset paths, empty prims, missing bindings.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `check_materials` | `bool` | `True` | Finds geometry without a material binding. Creating and fixing materials themselves is houdini_mcp_mat's job. |
| `check_render` | `bool` | `True` | Checks that render settings and a camera exist. Writing render settings and actually starting renders is houdini_mcp_render's job. |
