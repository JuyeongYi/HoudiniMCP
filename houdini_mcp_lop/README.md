# houdini_mcp_lop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_lop.json` |
| requires | `houdini_mcp` |
| Tools | 27 |
| Modules (`TOOL_MODULES`) | `stage`, `schema`, `attrs`, `layers`, `composition`, `layout`, `camera`, `lights`, `lightrig`, `check` |

## Overview

LOP / Solaris / USD tools: query and edit the composed USD stage (prims, attributes, layers, composition arcs, layout, cameras, lights, validation).

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`stage_info`](#stage_info) | `stage` | Summarize the stage: prim count, per-type distribution, layer count, up axis, units, time range. |  |
| [`list_prims`](#list_prims) | `stage` | Walk the prim hierarchy with depth and count limits. |  |
| [`find_prims`](#find_prims) | `stage` | Find prims with a Houdini prim pattern. |  |
| [`prim_info`](#prim_info) | `stage` | Show everything about one prim: type, schemas, visibility, bounds, material binding, variants. |  |
| [`prim_stats`](#prim_stats) | `stage` | Statistics under a prim: per-type counts, geometry amounts, kinds, payload load state. |  |
| [`usd_schema_info`](#usd_schema_info) | `schema` | List USD prim types / API schemas, or show the properties (name, type, default) one schema defines. |  |
| [`list_usd_attributes`](#list_usd_attributes) | `attrs` | List a prim's attributes: name, type, whether authored, whether time-varying. |  |
| [`get_usd_attribute`](#get_usd_attribute) | `attrs` | Read an attribute value from the composed stage. |  |
| [`set_usd_attribute`](#set_usd_attribute) | `attrs` | Set an attribute value by inserting a `pythonscript` LOP. | ✓ |
| [`layer_stack`](#layer_stack) | `layers` | List the stage's root layer stack: which layers are stacked, in what order. |  |
| [`layer_contents`](#layer_contents) | `layers` | Show a layer's own contents as USDA text. |  |
| [`prim_origin`](#prim_origin) | `layers` | Trace which layer and composition arc a prim's (or attribute's) value comes from. |  |
| [`composition_arcs`](#composition_arcs) | `composition` | List every composition arc on a prim: what was pulled in, and from where. |  |
| [`set_variant`](#set_variant) | `composition` | Select a variant by inserting a `setvariant` LOP. | ✓ |
| [`add_reference`](#add_reference) | `composition` | Add a reference, payload, inherit or specialize arc by inserting a `reference` LOP. | ✓ |
| [`add_sublayer`](#add_sublayer) | `composition` | Add a USD file as a sublayer by inserting a `sublayer` LOP. | ✓ |
| [`set_prim_transform`](#set_prim_transform) | `layout` | Place a prim at this position/rotation/scale (absolute) by inserting a `pythonscript` LOP. | ✓ |
| [`set_prim_active`](#set_prim_active) | `layout` | Deactivate or reactivate prims by inserting a `configureprimitive` LOP. | ✓ |
| [`import_sop`](#import_sop) | `layout` | Import the geometry of a live **SOP node** into the stage by inserting a `sopimport` LOP. | ✓ |
| [`create_camera`](#create_camera) | `camera` | Create a USD camera (camera LOP). With frame_prims, place it so those prims fill the view. | ✓ |
| [`list_lights`](#list_lights) | `lights` | List all lights on the stage: type, intensity, color, position. |  |
| [`light_info`](#light_info) | `lights` | Show everything about one light: intensity, color, shape, shaping, shadow, linking, transform. |  |
| [`create_light`](#create_light) | `lights` | Create a UsdLux light (light / domelight LOP). | ✓ |
| [`set_light`](#set_light) | `lights` | Change properties of an existing light prim by inserting a `pythonscript` LOP. | ✓ |
| [`set_light_link`](#set_light_link) | `lights` | Set which geometry a light illuminates (or casts shadows from): light linking. | ✓ |
| [`create_light_rig`](#create_light_rig) | `lightrig` | Create a basic verification rig: 3-point lights (key/fill/rim) plus an environment dome, relative to a target and camera. | ✓ |
| [`validate_stage`](#validate_stage) | `check` | Scan the stage for common problems: unresolved asset paths, empty prims, missing bindings, no lights. |  |

## Details by module

### `stage`

Read-only queries on the composed USD stage: summary, hierarchy, search, prim details.

#### stage_info

```python
stage_info(lop: str = DEFAULT_LOP, frame: float | None = None)
```

Summarize the stage: prim count, per-type distribution, layer count, up axis, units, time range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node path. A LOP network (default /stage) uses its display node's stage. |
| `frame` | `float \| None` | `None` | Inspect the stage cooked at this frame. Omit for the current frame. |

#### list_prims

```python
list_prims(lop: str = DEFAULT_LOP, root: str = '/', depth: int = 2, limit: int = 200, include_inactive: bool = False, frame: float | None = None)
```

Walk the prim hierarchy with depth and count limits.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `root` | `str` | `'/'` | Prim path to start from. "/" is the whole stage. |
| `depth` | `int` | `2` | How many levels to descend below root. 1 returns only immediate children. |
| `limit` | `int` | `200` | Maximum number of prims returned. Stages are large, so always set it. |
| `include_inactive` | `bool` | `False` | True also includes inactive prims. |
| `frame` | `float \| None` | `None` | Inspect the stage cooked at this frame. |

#### find_prims

```python
find_prims(lop: str = DEFAULT_LOP, pattern: str = '/**', limit: int = 200, traversal: Traversal = 'default')
```

Find prims with a Houdini prim pattern.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `pattern` | `str` | `'/**'` | Prim pattern, e.g. "/world/**", "%type:Mesh", "/world/** & %kind:component". |
| `limit` | `int` | `200` | Maximum number of prims returned. |
| `traversal` | `Traversal` | `'default'` | Traversal condition: "default" (active, defined, loaded), "all" (everything including inactive), "defined", "active" or "loaded". |

#### prim_info

```python
prim_info(lop: str = DEFAULT_LOP, primpath: str = '/', include_attributes: bool = True, frame: float | None = None)
```

Show everything about one prim: type, schemas, visibility, bounds, material binding, variants.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path, e.g. /world/ball. |
| `include_attributes` | `bool` | `True` | True also lists attribute names and whether they have values. Read the values with get_usd_attribute. |
| `frame` | `float \| None` | `None` | Inspect the stage cooked at this frame. |

#### prim_stats

```python
prim_stats(lop: str = DEFAULT_LOP, primpath: str = '/', geometry_counts: bool = True, frame: float | None = None)
```

Statistics under a prim: per-type counts, geometry amounts, kinds, payload load state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim to compute statistics for. "/" is the whole stage. |
| `geometry_counts` | `bool` | `True` | True also counts points and polygons. Turn off if it is slow. |
| `frame` | `float \| None` | `None` | Inspect the stage cooked at this frame. |

### `schema`

USD schema lookup: prim types and API schemas, and the properties they define.

#### usd_schema_info

```python
usd_schema_info(name: str | None = None, query: str | None = None, kind: SchemaKind = 'all', property_query: str | None = None, limit: int = MAX_PROPERTIES)
```

List USD prim types / API schemas, or show the properties (name, type, default) one schema defines.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Schema to inspect, e.g. "SphereLight", "UsdGeomCamera", "ShapingAPI". Omit to get the list. |
| `query` | `str \| None` | `None` | List only names containing this text (case-insensitive). Ignored when name is given. |
| `kind` | `SchemaKind` | `'all'` | List filter: "all", "typed" (prim types) or "api" (API schemas). |
| `property_query` | `str \| None` | `None` | With name, only properties whose name contains this text, e.g. "shadow", "intensity". |
| `limit` | `int` | `MAX_PROPERTIES` | Maximum number of schemas or properties returned. |

### `attrs`

Read and write USD attributes on the composed stage.

#### list_usd_attributes

```python
list_usd_attributes(lop: str = DEFAULT_LOP, primpath: str = '/', authored_only: bool = True, frame: float | None = None)
```

List a prim's attributes: name, type, whether authored, whether time-varying.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `authored_only` | `bool` | `True` | True lists only attributes with authored values; False also lists schema-defined ones (dozens). |
| `frame` | `float \| None` | `None` | Inspect the stage cooked at this frame. |

#### get_usd_attribute

```python
get_usd_attribute(lop: str = DEFAULT_LOP, primpath: str = '/', name: str = '', frame: float | None = None, max_array: int = 16)
```

Read an attribute value from the composed stage.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `name` | `str` | `''` | Attribute name, e.g. radius, points, inputs:intensity. |
| `frame` | `float \| None` | `None` | Read the value at this time. Omit for the default value. |
| `max_array` | `int` | `16` | Maximum number of array elements returned. |

#### set_usd_attribute

```python
set_usd_attribute(lop: str, primpath: str, name: str, value: UsdValue, comment: str, type_name: str | None = None, frame: float | None = None, node_name: str | None = None)
```

Set an attribute value by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | LOP node path that feeds the edit. A network path uses its display node. |
| `primpath` | `str` | required | Prim to author the value on. |
| `name` | `str` | required | Attribute name, e.g. radius, inputs:intensity, visibility. |
| `value` | `UsdValue` | required | Value to set. Vectors and arrays are lists, e.g. 2.5, [1,0,0], [[0,0,0],[1,1,1]]. |
| `comment` | `str` | required | Why this edit is needed. Stored as the node comment (English). |
| `type_name` | `str \| None` | `None` | USD type for a new attribute, e.g. double, float3, token, float3[], asset, color3f. Ignored if the attribute already exists. |
| `frame` | `float \| None` | `None` | Author the value as a time sample at this time. Omit for the default value. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the attribute name. |

### `layers`

Layer stack and value provenance (which layer and LOP node authored a value).

#### layer_stack

```python
layer_stack(lop: str = DEFAULT_LOP, include_session: bool = False)
```

List the stage's root layer stack: which layers are stacked, in what order.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `include_session` | `bool` | `False` | True also lists session layers (viewport overrides, solo, visibility toggles). Usually not needed. |

#### layer_contents

```python
layer_contents(lop: str = DEFAULT_LOP, identifier: str = '', primpath: str | None = None, max_chars: int = MAX_LAYER_CHARS)
```

Show a layer's own contents as USDA text.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `identifier` | `str` | `''` | Layer identifier, exactly as returned by layer_stack or prim_origin. Empty uses the LOP node's active layer (the root layer for nodes with no editable layer). |
| `primpath` | `str \| None` | `None` | Only this prim spec. Omit for the whole layer. |
| `max_chars` | `int` | `MAX_LAYER_CHARS` | Maximum length of the returned text. |

#### prim_origin

```python
prim_origin(lop: str = DEFAULT_LOP, primpath: str = '/', attribute: str | None = None, frame: float | None = None)
```

Trace which layer and composition arc a prim's (or attribute's) value comes from.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `attribute` | `str \| None` | `None` | Attribute name to see that attribute's opinion stack. Omit for the prim's own spec stack. |
| `frame` | `float \| None` | `None` | Evaluate attribute opinions at this time. |

### `composition`

Composition arcs: references, payloads, sublayers, variants, inherits.

#### composition_arcs

```python
composition_arcs(lop: str = DEFAULT_LOP, primpath: str = '/', arc_types: list[ArcType] | None = None, include_ancestral: bool = True)
```

List every composition arc on a prim: what was pulled in, and from where.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `'/'` | Prim path. |
| `arc_types` | `list[ArcType] \| None` | `None` | Only these arc types, from reference, payload, variant, inherit, specialize, relocate, root. E.g. ["reference", "variant"]. Omit for all. |
| `include_ancestral` | `bool` | `True` | False drops arcs inherited from ancestors, leaving only those authored directly on this prim. |

#### set_variant

```python
set_variant(lop: str, primpath: str, variant_set: str, variant: str, comment: str, node_name: str | None = None)
```

Select a variant by inserting a `setvariant` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `primpath` | `str` | required | Prim that owns the variant set. |
| `variant_set` | `str` | required | Variant set name. |
| `variant` | `str` | required | Variant to select. |
| `comment` | `str` | required | Why this variant. Stored as the node comment (English). |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the variant set name. |

#### add_reference

```python
add_reference(lop: str, primpath: str, comment: str, file_path: str | None = None, reference_type: ReferenceType = 'file', source_prim: str | None = None, create_prims: bool = True, node_name: str | None = None)
```

Add a reference, payload, inherit or specialize arc by inserting a `reference` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `primpath` | `str` | required | Prim to author the arc on, e.g. /world/props/chair. |
| `comment` | `str` | required | What this arc is. Stored as the node comment (English). |
| `file_path` | `str \| None` | `None` | USD file to pull in. Only for file / payload. |
| `reference_type` | `ReferenceType` | `'file'` | "file" (reference), "payload" (deferred load), "prim" (a prim in the same stage), "inherit" or "specialize". |
| `source_prim` | `str \| None` | `None` | For file / payload, the prim to pull from the file (defaults to the file's defaultPrim). For prim / inherit / specialize, the source prim path in the same stage (required). |
| `create_prims` | `bool` | `True` | Create the target prim if it does not exist. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the target prim name. |

#### add_sublayer

```python
add_sublayer(lop: str, file_path: str, comment: str, node_name: str | None = None)
```

Add a USD file as a sublayer by inserting a `sublayer` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `file_path` | `str` | required | USD file to add. |
| `comment` | `str` | required | What this layer is. Stored as the node comment (English). |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the file name. |

### `layout`

Layout edits: prim transforms, activate/deactivate, importing SOP geometry.

#### set_prim_transform

```python
set_prim_transform(lop: str, primpath: str, comment: str, translate: list[float] | None = None, rotate: list[float] | None = None, scale: list[float] | None = None, space: Space = 'local', frame: float | None = None, node_name: str | None = None)
```

Place a prim at this position/rotation/scale (absolute) by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `primpath` | `str` | required | Prim to move, e.g. /world/props/chair. |
| `comment` | `str` | required | Why it is moved. Stored as the node comment (English). |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z]. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] in degrees, XYZ order. |
| `scale` | `list[float] \| None` | `None` | Scale [sx, sy, sz]. |
| `space` | `Space` | `'local'` | "local" (values relative to the parent) or "world" (the values are world-space; the parent transform is inverted to compute the local values). |
| `frame` | `float \| None` | `None` | Author as a time sample at this time. Omit for the default value. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

#### set_prim_active

```python
set_prim_active(lop: str, primpath: str, active: bool, comment: str, node_name: str | None = None)
```

Deactivate or reactivate prims by inserting a `configureprimitive` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `primpath` | `str` | required | Prim path or prim pattern, e.g. "/world/old_tree", "/world/props/* & %type:Mesh". Inactive prims are matched too. |
| `active` | `bool` | required | False deactivates, True reactivates. |
| `comment` | `str` | required | Why it is toggled. Stored as the node comment (English). |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

#### import_sop

```python
import_sop(lop: str, sop_path: str, primpath: str, comment: str, node_name: str | None = None)
```

Import the geometry of a live **SOP node** into the stage by inserting a `sopimport` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node or network path (usually /stage). |
| `sop_path` | `str` | required | SOP node to import. A geo object uses its display SOP. |
| `primpath` | `str` | required | Prim path that will hold the geometry, e.g. /world/rock. |
| `comment` | `str` | required | What is imported. Stored as the node comment (English). |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

### `camera`

USD cameras: create a camera LOP and frame target prims.

#### create_camera

```python
create_camera(lop: str, primpath: str, comment: str, frame_prims: str | None = None, focal: float | None = None, resolution: list[int] | None = None, direction: list[float] | None = None, padding: float = 1.1, translate: list[float] | None = None, rotate: list[float] | None = None, node_name: str | None = None)
```

Create a USD camera (camera LOP). With frame_prims, place it so those prims fill the view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node or network path. |
| `primpath` | `str` | required | Camera prim path to create, e.g. /cameras/shot_cam. |
| `comment` | `str` | required | What this camera looks at. Stored as the node comment (English). |
| `frame_prims` | `str \| None` | `None` | Prim pattern to fit in view, e.g. "/world/hero", "/world/**", "%type:Mesh". Omit to skip framing and use translate/rotate. |
| `focal` | `float \| None` | `None` | Focal length in mm. Defaults to 50. |
| `resolution` | `list[int] \| None` | `None` | [width, height] in pixels; sets the vertical aperture to this ratio, e.g. [1920, 1080]. Omit for the node's default ratio. |
| `direction` | `list[float] \| None` | `None` | Direction [x, y, z] from the target toward the camera; use with frame_prims. E.g. [0, 0, 1] is front, [1, 0, 0] is right. Omit for a 3/4 view from slightly right and above. |
| `padding` | `float` | `1.1` | Framing margin multiplier. 1.0 makes the bounding sphere exactly fill the view. |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z] when not framing. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] in degrees when not framing. The camera looks down -Z. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

### `lights`

UsdLux lights: list, inspect, create, edit and link.

#### list_lights

```python
list_lights(lop: str = DEFAULT_LOP, limit: int = 200)
```

List all lights on the stage: type, intensity, color, position.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `limit` | `int` | `200` | Maximum number of lights returned. |

#### light_info

```python
light_info(lop: str = DEFAULT_LOP, primpath: str = '')
```

Show everything about one light: intensity, color, shape, shaping, shadow, linking, transform.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `primpath` | `str` | `''` | Light prim path. Find it with list_lights. |

#### create_light

```python
create_light(lop: str, light_type: LightType, primpath: str, comment: str, intensity: float | None = None, exposure: float | None = None, color: list[float] | None = None, translate: list[float] | None = None, rotate: list[float] | None = None, texture: str | None = None, properties: dict[str, Any] | None = None, node_name: str | None = None)
```

Create a UsdLux light (light / domelight LOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. A network path attaches after its display node. |
| `light_type` | `LightType` | required | One of distant, sphere, point, disk, rect, cylinder, dome. |
| `primpath` | `str` | required | Light prim path to create, e.g. /lights/key_light. |
| `comment` | `str` | required | What this light does. Stored as the node comment (English). |
| `intensity` | `float \| None` | `None` | Intensity. |
| `exposure` | `float \| None` | `None` | Exposure in stops; intensity is multiplied by 2^exposure. |
| `color` | `list[float] \| None` | `None` | RGB, e.g. [1.0, 0.95, 0.9]. |
| `translate` | `list[float] \| None` | `None` | Position [x, y, z]. |
| `rotate` | `list[float] \| None` | `None` | Rotation [rx, ry, rz] in degrees. Lights shine along local -Z. |
| `texture` | `str \| None` | `None` | Texture (HDRI) file for dome/rect lights. |
| `properties` | `dict[str, Any] \| None` | `None` | Other properties, same vocabulary as set_light: aliases (cone_angle, shadow_enable, radius ...) or USD names (inputs:shaping:cone:angle), e.g. {"radius": 0.2, "shadow_color": [0.1, 0.1, 0.2]}. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

#### set_light

```python
set_light(lop: str, primpath: str, comment: str, properties: dict[str, Any] | None = None, node_name: str | None = None)
```

Change properties of an existing light prim by inserting a `pythonscript` LOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `primpath` | `str` | required | Light prim to edit. |
| `comment` | `str` | required | Why it is changed. Stored as the node comment (English). |
| `properties` | `dict[str, Any] \| None` | `None` | Property names and values, e.g. {"intensity": 5.0, "color": [1, 0.9, 0.8], "cone_angle": 30, "inputs:karma:light:spread": 0.5}. |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the prim name. |

#### set_light_link

```python
set_light_link(lop: str, light: str, comment: str, include: list[str] | None = None, exclude: list[str] | None = None, link: LinkKind = 'light', node_name: str | None = None)
```

Set which geometry a light illuminates (or casts shadows from): light linking.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node path. |
| `light` | `str` | required | Light prim path. Find it with list_lights. |
| `comment` | `str` | required | Why it is linked this way. Stored as the node comment (English). |
| `include` | `list[str] \| None` | `None` | Prim paths to illuminate, e.g. ["/world/hero"]. Omit for everything. |
| `exclude` | `list[str] \| None` | `None` | Prim paths to leave out, e.g. ["/world/ground"]. |
| `link` | `LinkKind` | `'light'` | "light" (illumination) or "shadow" (shadow casting). |
| `node_name` | `str \| None` | `None` | Name of the created node. Omit to derive it from the light name. |

### `lightrig`

Verification light rig: 3-point lighting plus environment dome, placed relative to a target and camera.

#### create_light_rig

```python
create_light_rig(lop: str, comment: str, target: str | None = None, camera: str | None = None, root: str = '/lights', key_intensity: float = 3.0, fill_intensity: float = 1.0, rim_intensity: float = 2.0, dome_texture: str | None = None, dome_intensity: float = 0.3)
```

Create a basic verification rig: 3-point lights (key/fill/rim) plus an environment dome, relative to a target and camera.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Input LOP node or network path. |
| `comment` | `str` | required | What this rig lights. Stored as the node comment (English). |
| `target` | `str \| None` | `None` | Prim pattern to light, e.g. "/world/hero", "/world/**". Omit to use the whole stage bounds. |
| `camera` | `str \| None` | `None` | Camera prim path that defines the bearing, e.g. /cameras/shot_cam. |
| `root` | `str` | `'/lights'` | Prim path that holds the lights, e.g. /lights. |
| `key_intensity` | `float` | `3.0` | Key light intensity. |
| `fill_intensity` | `float` | `1.0` | Fill light intensity. |
| `rim_intensity` | `float` | `2.0` | Rim light intensity. |
| `dome_texture` | `str \| None` | `None` | HDRI file for the environment dome. Omit for a uniform color. |
| `dome_intensity` | `float` | `0.3` | Environment dome intensity. |

### `check`

Stage validation: find what is missing before rendering.

#### validate_stage

```python
validate_stage(lop: str = DEFAULT_LOP, check_materials: bool = True)
```

Scan the stage for common problems: unresolved asset paths, empty prims, missing bindings, no lights.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | `DEFAULT_LOP` | LOP node or LOP network path. |
| `check_materials` | `bool` | `True` | Also report geometry with no material binding. Creating and fixing materials is done with the mat package tools. |
