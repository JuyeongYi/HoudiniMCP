# houdini_mcp_mat

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_mat.json` |
| requires | `houdini_mcp` |
| Tools | 13 |
| Modules (`TOOL_MODULES`) | `build`, `query`, `assign`, `texture`, `color`, `preset` |

## Overview

Material and look-dev tools: create, texture, assign, validate and save shaders.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`materialx-lookdev`](python3.13libs/houdini_mcp_mat/skills/materialx-lookdev/SKILL.md) | Create and debug MaterialX (and Karma/USD Preview) materials with the mat package tools - shader graphs, textures (including normal and displacement maps), color spaces and material assignment. Use when building or fixing materials, attaching textures, when renders show wrong colors, flat grey or missing bump/displacement, or when an assignment does not seem to apply. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_material`](#create_material) | `build` | Create a material with its shader nodes and output wiring already in place. | ✓ |
| [`list_materials`](#list_materials) | `query` | List the materials in the scene, with comment and kind. |  |
| [`material_info`](#material_info) | `query` | Show everything about one material: shaders, connections, textures and the nodes that assign it. |  |
| [`validate_material`](#validate_material) | `query` | Validate that a material is actually valid; the MaterialX library decides. |  |
| [`assign_material`](#assign_material) | `assign` | Assign a material to geometry and return whether it **actually took effect**. | ✓ |
| [`list_assignments`](#list_assignments) | `assign` | Show which material is assigned to what, reading the result rather than parameters. |  |
| [`assign_texture`](#assign_texture) | `texture` | Attach a texture to a shader input, **opening and checking the file first**. | ✓ |
| [`reload_textures`](#reload_textures) | `texture` | Clear the texture caches. Use after changing a texture on disk. |  |
| [`list_color_spaces`](#list_color_spaces) | `color` | List available colour spaces: the OCIO config, and the values a texture parameter menu accepts. |  |
| [`set_color_space`](#set_color_space) | `color` | Set the colour space of a texture node. Rejects values not in the parameter menu. | ✓ |
| [`save_material`](#save_material) | `preset` | Save a material as a MaterialX document (.mtlx), then reread and validate the saved file. |  |
| [`list_material_presets`](#list_material_presets) | `preset` | List the MaterialX (.mtlx) documents in a directory, including what each contains. |  |
| [`load_material`](#load_material) | `preset` | Read a MaterialX document and build it as a material. The inverse of save_material. | ✓ |

## Details by module

### `build`

Create materials (materialx / karma / usdpreview / principled).

#### create_material

```python
create_material(parent: str, name: str, comment: str, kind: Literal['materialx', 'karma', 'usdpreview', 'principled'] = 'materialx')
```

Create a material with its shader nodes and output wiring already in place.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network that will hold the material, e.g. /mat, /stage/materiallibrary1. |
| `name` | `str` | required | Material name showing its role, e.g. wall_stone. |
| `comment` | `str` | required | Why this material exists. Required, in English. e.g. "Weathered sandstone for the castle wall". |
| `kind` | `Literal['materialx', 'karma', 'usdpreview', 'principled']` | `'materialx'` | Material family. materialx (default; Karma standard, saveable as .mtlx) / karma (adds Karma-only properties, cannot be saved as .mtlx) / usdpreview (interop, Storm preview) / principled (legacy Mantra). |

### `query`

Inspect and validate materials (list_materials, material_info, validate_material).

#### list_materials

```python
list_materials(root: str = '/', lop: str = '', max_results: int = 100)
```

List the materials in the scene, with comment and kind.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Where to start searching. Default is the whole scene. e.g. /mat, /obj/castle. |
| `lop` | `str` | `''` | LOP node path; if given, USD materials are read from it instead. e.g. /stage/assign_wood. |
| `max_results` | `int` | `100` | Maximum number of results to return. |

#### material_info

```python
material_info(path: str)
```

Show everything about one material: shaders, connections, textures and the nodes that assign it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Material node path, e.g. /mat/wall_stone. |

#### validate_material

```python
validate_material(path: str)
```

Validate that a material is actually valid; the MaterialX library decides.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Material node path, e.g. /mat/wall_stone. |

### `assign`

Assign materials to geometry and verify the binding actually took effect (SOP / LOP / OBJ).

#### assign_material

```python
assign_material(target: str, material: str, comment: str, group: str = '', prim_pattern: str = '')
```

Assign a material to geometry and return whether it **actually took effect**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | Node to assign to. SOP / LOP / OBJ path. |
| `material` | `str` | required | Material path. A VOP node path is converted to a USD prim path automatically in LOP. e.g. /mat/wall_stone, /materials/wall_stone. |
| `comment` | `str` | required | Comment for the created assignment node. Required, in English. e.g. "Stone material on the wall body". |
| `group` | `str` | `''` | SOP only. Primitive group or pattern. Empty means all. |
| `prim_pattern` | `str` | `''` | LOP only. Prim pattern. Empty means %type:Mesh. |

#### list_assignments

```python
list_assignments(path: str, max_prims: int = 200)
```

Show which material is assigned to what, reading the result rather than parameters.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP or LOP node path. |
| `max_prims` | `int` | `200` | LOP only. Maximum number of prims to scan. |

### `texture`

Attach textures to shader inputs, opening and checking the file first (assign_texture, reload_textures).

#### assign_texture

```python
assign_texture(material: str, to_input: str, file: str, comment: str, usage: Literal['color', 'scalar', 'normal'] | None = None, colorspace: str = '', name: str = '', output: Literal['surface', 'displacement'] = 'surface')
```

Attach a texture to a shader input, **opening and checking the file first**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `material` | `str` | required | Material node path, e.g. /mat/wall_stone. |
| `to_input` | `str` | required | Input name to attach to. For surface e.g. base_color, specular_roughness, normal, coat_normal. For displacement usually "displacement". |
| `file` | `str` | required | Texture path. Variables like $HIP work. Use the <UDIM> token for UDIM. e.g. $HIP/tex/wall_basecolor.<UDIM>.exr. |
| `comment` | `str` | required | Comment for the created texture node. Required, in English. e.g. "Sandstone base color, 4K sRGB". |
| `usage` | `Literal['color', 'scalar', 'normal'] \| None` | `None` | Texture purpose. color / scalar (data such as roughness, metalness, height) / normal (tangent-space normal map; mtlxnormalmap is inserted automatically). If given, checks that the file suits it (channel count, bit depth, colour space). If empty, no check is made. |
| `colorspace` | `str` | `''` | Value for filecolorspace on mtlximage. Empty leaves it alone. See the available values with list_color_spaces(path=...). Data maps (scalar, normal) must use a Raw-type space. |
| `name` | `str` | `''` | Name for the texture node, in English and showing its role. Empty means "<to_input>_tex". |
| `output` | `Literal['surface', 'displacement']` | `'surface'` | Which material output to attach to. surface (default) / displacement. |

#### reload_textures

```python
reload_textures()
```

Clear the texture caches. Use after changing a texture on disk.

### `color`

Colour management: list OCIO colour spaces and set them on texture nodes, read live from the OCIO config.

#### list_color_spaces

```python
list_color_spaces(pattern: str = '', path: str = '', parm: str = '')
```

List available colour spaces: the OCIO config, and the values a texture parameter menu accepts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | `''` | Only colour spaces whose name or alias contains this string. Empty means all. The same filter applies to parm_menu. |
| `path` | `str` | `''` | Texture node path; if given, returns that node's colour space menu and current value. e.g. /mat/wall_stone/base_color_tex. |
| `parm` | `str` | `''` | Colour space parameter name. If empty, tries filecolorspace, colorspace, ocio_colorspace in order. |

#### set_color_space

```python
set_color_space(path: str, colorspace: str, parm: str = '')
```

Set the colour space of a texture node. Rejects values not in the parameter menu.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Texture node path, e.g. /mat/wall_stone/base_color_tex. |
| `colorspace` | `str` | required | Value to set; must be a menu value (alias), e.g. srgb_texture, lin_rec709, Raw. Available values: parm_menu of list_color_spaces(path=...). |
| `parm` | `str` | `''` | Parameter name. If empty, filecolorspace etc. is found automatically. |

### `preset`

Save materials to MaterialX (.mtlx) documents and load them back (save_material, list_material_presets, load_material).

#### save_material

```python
save_material(material: str, file: str)
```

Save a material as a MaterialX document (.mtlx), then reread and validate the saved file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `material` | `str` | required | Material node path, e.g. /mat/wall_stone. |
| `file` | `str` | required | Path to save to. .mtlx is appended if there is no extension. e.g. $HIP/materials/wall_stone.mtlx. |

#### list_material_presets

```python
list_material_presets(directory: str = '$HIP/materials')
```

List the MaterialX (.mtlx) documents in a directory, including what each contains.

| Argument | Type | Default | Description |
|---|---|---|---|
| `directory` | `str` | `'$HIP/materials'` | Directory to scan, e.g. $HIP/materials. |

#### load_material

```python
load_material(file: str, parent: str, name: str, comment: str, nodegraph: str = '')
```

Read a MaterialX document and build it as a material. The inverse of save_material.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file` | `str` | required | MaterialX document to read, e.g. $HIP/materials/wall_stone.mtlx. |
| `parent` | `str` | required | Network to create the material in, e.g. /mat. |
| `name` | `str` | required | Name for the new material, in English and showing its role. |
| `comment` | `str` | required | What this material is. Required, in English. |
| `nodegraph` | `str` | `''` | Nodegraph name to pick when the document has several. Empty means the first. |
