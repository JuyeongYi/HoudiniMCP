# houdini_mcp_mat

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_mat.json` |
| requires | `houdini_mcp` |
| Tools | 13 |
| Modules (`TOOL_MODULES`) | `build`, `query`, `assign`, `texture`, `color`, `preset` |

## Overview

```text
Material and look development tool pack.

Holds creating, connecting and assigning shaders and attaching textures. It does not stop at
creating and wiring nodes: results are checked with the specialist libraries bundled with Houdini 22.

    MaterialX 1.39.5   shader graph validation and the preset file format
    OpenImageIO 2.5    opens texture files before attaching them to check resolution, channels and usage
    pxr (OpenUSD)      queries real bindings through UsdShade
    PyOpenColorIO 2.5  color space lists from the OCIO config

    build      material authoring (wiring shaders, port queries and graph structure are base tools)
    query      material queries, MaterialX validation
    assign     material assignment and checking the real binding (SOP attribute / LOP UsdShade)
    texture    attaching textures (including normal map and displacement wiring) and OIIO inspection
    color      OCIO color space queries and assignment
    preset     saving and loading as MaterialX documents

Boundary with `houdini_mcp_lop`: **materials themselves belong here, the stage in general belongs
to lop.** This pack touches USD only through UsdShade (materials and bindings). Prim queries,
layer stacks, composition, lights and variants are handled by the lop pack.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_material`](#create_material) | `build` | Creates a material, complete with its shader node and output wiring. | ✓ |
| [`list_materials`](#list_materials) | `query` | Lists the scene's materials with their comments and families. |  |
| [`material_info`](#material_info) | `query` | Everything about one material — shaders, connections, textures, and the nodes that assign it. |  |
| [`validate_material`](#validate_material) | `query` | Validates that a material is actually valid. The MaterialX library decides. |  |
| [`assign_material`](#assign_material) | `assign` | Assigns a material to geometry and returns it **after checking it actually took**. | ✓ |
| [`list_assignments`](#list_assignments) | `assign` | Shows which material is assigned to what. Reads the result, not the parameters. |  |
| [`assign_texture`](#assign_texture) | `texture` | Attaches a texture to a shader input. **Opens the file to check it** before attaching. | ✓ |
| [`reload_textures`](#reload_textures) | `texture` | Clears the texture cache. Use it after changing textures on disk. |  |
| [`list_color_spaces`](#list_color_spaces) | `color` | Available color spaces - from the OCIO config, and the values texture parameter menus accept. |  |
| [`set_color_space`](#set_color_space) | `color` | Sets a texture node's color space. Values not in the menu are refused. | ✓ |
| [`save_material`](#save_material) | `preset` | Saves a material as a MaterialX document (.mtlx) and reads it back to verify. |  |
| [`list_material_presets`](#list_material_presets) | `preset` | Lists the MaterialX (.mtlx) documents in a directory, including what they contain. |  |
| [`load_material`](#load_material) | `preset` | Reads a MaterialX document and builds it as a material. The reverse of save_material. | ✓ |

## Details by module

### `build`

Tools that create materials.

#### create_material

```python
create_material(parent: str, name: str, comment: str, kind: Literal['materialx', 'karma', 'usdpreview', 'principled'] = 'materialx')
```

Creates a material, complete with its shader node and output wiring.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network to hold the material. Examples: /mat, /stage/materiallibrary1 |
| `name` | `str` | required | Material name, showing its role. Example: wall_stone |
| `comment` | `str` | required | What this material is for. Required. In English. Example: "Weathered sandstone for the castle wall" |
| `kind` | `Literal['materialx', 'karma', 'usdpreview', 'principled']` | `'materialx'` | Material family. materialx (default, Karma standard, can be saved as .mtlx) / karma (includes Karma-only properties, cannot be saved as .mtlx) / usdpreview (interoperability, Storm preview) / principled (Mantra legacy). |

### `query`

Tools that inspect and validate materials.

#### list_materials

```python
list_materials(root: str = '/', lop: str = '', max_results: int = 100)
```

Lists the scene's materials with their comments and families.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Where to start scanning. Default is the whole scene. Examples: /mat, /obj/castle |
| `lop` | `str` | `''` | Given a LOP node path, reads USD materials instead. Example: /stage/assign_wood |
| `max_results` | `int` | `100` | Maximum number to return. |

#### material_info

```python
material_info(path: str)
```

Everything about one material — shaders, connections, textures, and the nodes that assign it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Material node path. Example: /mat/wall_stone |

#### validate_material

```python
validate_material(path: str)
```

Validates that a material is actually valid. The MaterialX library decides.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Material node path. Example: /mat/wall_stone |

### `assign`

Tools that assign materials to geometry and confirm the assignment took effect.

#### assign_material

```python
assign_material(target: str, material: str, comment: str, group: str = '', prim_pattern: str = '')
```

Assigns a material to geometry and returns it **after checking it actually took**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | Node to assign the material on. SOP / LOP / OBJ path. |
| `material` | `str` | required | Material path. Given a VOP node path, it is converted to a USD prim path for LOPs. Examples: /mat/wall_stone, /materials/wall_stone |
| `comment` | `str` | required | Comment for the assignment node that is created. Required. In English. Example: "Stone material on the wall body" |
| `group` | `str` | `''` | SOPs only. Primitive group or pattern. Empty means all. |
| `prim_pattern` | `str` | `''` | LOPs only. Prim pattern. Empty means %type:Mesh. |

#### list_assignments

```python
list_assignments(path: str, max_prims: int = 200)
```

Shows which material is assigned to what. Reads the result, not the parameters.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP or LOP node path. |
| `max_prims` | `int` | `200` | Upper limit on prims scanned for LOPs. |

### `texture`

Tools that attach textures and **actually open the file to check it** beforehand.

#### assign_texture

```python
assign_texture(material: str, to_input: str, file: str, comment: str, usage: Literal['color', 'scalar', 'normal'] | None = None, colorspace: str = '', name: str = '', output: Literal['surface', 'displacement'] = 'surface')
```

Attaches a texture to a shader input. **Opens the file to check it** before attaching.

| Argument | Type | Default | Description |
|---|---|---|---|
| `material` | `str` | required | Material node path. Example: /mat/wall_stone |
| `to_input` | `str` | required | Name of the input to attach to. For surface, e.g. base_color, specular_roughness, normal, coat_normal. For displacement, usually "displacement". |
| `file` | `str` | required | Texture path. Variables such as $HIP can be used. UDIMs with the <UDIM> token. Example: $HIP/tex/wall_basecolor.<UDIM>.exr |
| `comment` | `str` | required | Comment for the texture node that is created. Required. In English. Example: "Sandstone base color, 4K sRGB" |
| `usage` | `Literal['color', 'scalar', 'normal'] \| None` | `None` | Texture usage. color / scalar (data such as roughness, metalness, height) / normal (tangent-space normal map - an mtlxnormalmap is inserted automatically). When given, checks that the file fits the usage (channel count, bit depth, color space). No check if empty. |
| `colorspace` | `str` | `''` | Value to set on mtlximage's filecolorspace. Left alone if empty. See the allowed values with list_color_spaces(path=...). Data maps (scalar, normal) must be a Raw family. |
| `name` | `str` | `''` | Name of the texture node to create, showing its role, in English. "<to_input>_tex" if empty. |
| `output` | `Literal['surface', 'displacement']` | `'surface'` | Which material output to attach to. surface (default) / displacement. |

#### reload_textures

```python
reload_textures()
```

Clears the texture cache. Use it after changing textures on disk.

### `color`

Color management tools. Lists are read from the OCIO config, not hardcoded.

#### list_color_spaces

```python
list_color_spaces(pattern: str = '', path: str = '', parm: str = '')
```

Available color spaces - from the OCIO config, and the values texture parameter menus accept.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | `''` | Only OCIO color spaces whose name or alias contains this string. All if empty. The same filter applies to parm_menu. |
| `path` | `str` | `''` | Texture node path. When given, returns that node's color space menu and current value. Example: /mat/wall_stone/base_color_tex |
| `parm` | `str` | `''` | Color space parameter name. If empty, looks for filecolorspace, colorspace, ocio_colorspace in turn. |

#### set_color_space

```python
set_color_space(path: str, colorspace: str, parm: str = '')
```

Sets a texture node's color space. Values not in the menu are refused.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Texture node path. Example: /mat/wall_stone/base_color_tex |
| `colorspace` | `str` | required | Value to set. Must be a menu value (alias). Examples: srgb_texture, lin_rec709, Raw. The allowed values are the parm_menu of list_color_spaces(path=...). |
| `parm` | `str` | `''` | Parameter name. If empty, filecolorspace and the like are found automatically. |

### `preset`

Tools that save materials to files and read them back. The format is **a MaterialX document**.

#### save_material

```python
save_material(material: str, file: str)
```

Saves a material as a MaterialX document (.mtlx) and reads it back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `material` | `str` | required | Material node path. Example: /mat/wall_stone |
| `file` | `str` | required | Path to save to. .mtlx is appended if there is no extension. Example: $HIP/materials/wall_stone.mtlx |

#### list_material_presets

```python
list_material_presets(directory: str = '$HIP/materials')
```

Lists the MaterialX (.mtlx) documents in a directory, including what they contain.

| Argument | Type | Default | Description |
|---|---|---|---|
| `directory` | `str` | `'$HIP/materials'` | Directory to scan. e.g. $HIP/materials |

#### load_material

```python
load_material(file: str, parent: str, name: str, comment: str, nodegraph: str = '')
```

Reads a MaterialX document and builds it as a material. The reverse of save_material.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file` | `str` | required | MaterialX document to read. Example: $HIP/materials/wall_stone.mtlx |
| `parent` | `str` | required | Network to create the material in. Example: /mat |
| `name` | `str` | required | Name of the material to create, showing its role, in English. |
| `comment` | `str` | required | What this material is. Required. In English. |
| `nodegraph` | `str` | `''` | Name to pick when the document has several nodegraphs. The first if empty. |
