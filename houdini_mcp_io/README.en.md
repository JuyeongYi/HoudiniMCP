# houdini_mcp_io

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_io.json` |
| requires | `houdini_mcp` |
| Tools | 10 |
| Modules (`TOOL_MODULES`) | `export`, `usd`, `interchange`, `load` |

## Overview

```text
Import and export tool pack — moves between the scene and disk.

    export       native geometry export (Geometry ROP) and format guidance
    usd          USD export. Written through a USD ROP in /stage and reopened with pxr
    interchange  Alembic, FBX and glTF export. Each written through its own ROP and verified per format
    load         bringing files into the scene (the module is named load because `import` is reserved)

    _paths / _rop / _common  tool-less helpers. The needed parts were copied from base
                              (packs do not import each other)

This pack departs from existing implementations in two ways.

1. **Writing goes through ROPs.** They are left in the scene with a name and comment so a person
   can rerun the same output. Foreground and background use the same ROP; only how it runs differs.
2. **It does not stop at writing.** The exported file is reopened with a reader for its format
   and the point and primitive counts are compared. If they do not match, the tool says so.
   `hou.Geometry.saveToFile()` and the Geometry ROP accept `.usd` / `.abc` / `.fbx` extensions
   but write ASCII `.geo` content (measured). Without reading the file back, this lie goes
   unnoticed.

The scene's file reference list, collection, path remapping and portability checks are handled by
`deps` / `portability` in houdini_mcp_base, image contents by `image_info` in houdini_mcp_render,
and KineFX character FBX by houdini_mcp_rig.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`write_geometry`](#write_geometry) | `export` | Writes SOP geometry to a native format through a Geometry ROP and reads it back to confirm it matches. | ✓ |
| [`export_formats`](#export_formats) | `export` | Tells which tool writes and reads which format, and what works in this installation. |  |
| [`export_usd`](#export_usd) | `usd` | Exports a SOP or LOP through a USD ROP and reopens it with pxr to confirm. | ✓ |
| [`export_alembic`](#export_alembic) | `interchange` | Exports a SOP through an Alembic ROP and reads it back to check point counts and hierarchy. | ✓ |
| [`export_fbx`](#export_fbx) | `interchange` | Exports an OBJ subtree or a single SOP through an FBX ROP and checks the header. | ✓ |
| [`export_gltf`](#export_gltf) | `interchange` | Exports a SOP or OBJ to .gltf/.glb through a glTF ROP and reads the file to confirm. | ✓ |
| [`probe_file`](#probe_file) | `load` | **Actually opens** a file and returns what is inside. |  |
| [`import_geometry`](#import_geometry) | `load` | Brings a geometry file on disk into a SOP (file -> SOP). Cooks it and returns what came in. | ✓ |
| [`import_fbx`](#import_fbx) | `load` | Brings a scene FBX (cameras, lights, object hierarchy, animation) into /obj and counts what came in. | ✓ |
| [`import_scene`](#import_scene) | `load` | Merges nodes from another .hip into the current scene. Counts what came in. | ✓ |

## Details by module

### `export`

Export tools — written through ROPs and **always read back and verified after writing.**

#### write_geometry

```python
write_geometry(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, verify: bool = True, background: bool = False)
```

Writes SOP geometry to a native format through a Geometry ROP and reads it back to confirm it matches.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to export. Example: /obj/castle/wall_body |
| `file_path` | `str` | required | Path to save to. Houdini variables such as $HIP can be used (set verbatim on the ROP). Allowed extensions: .bgeo.sc (recommended) / .bgeo / .geo / .obj / .ply / .stl / .vdb. With frame_range, a frame token such as $F4 is required. Example: $HIP/geo/wall_body.$F4.bgeo.sc |
| `comment` | `str` | required | Comment for the ROP that is created. Stored in the scene, so in English. Example: "Bake wall geometry for layout, frames 1-24" |
| `overwrite` | `bool` | `False` | True to overwrite existing files. Otherwise refuses if even one exists. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If omitted, the current frame only. The ROP's f1/f2 expressions ($FSTART/$FEND) are cleared and this value is set. |
| `verify` | `bool` | `True` | If False, does not read back. Only for very large caches. |
| `background` | `bool` | `False` | If True, bakes the same ROP in a separate hython process and returns immediately. Use it for long sequences (hundreds of frames), which hit the 120-second main-thread limit. The scene must have been saved once (to fix $HIP). It bakes a copy of the current session, including unsaved changes, written to the job directory — the user's .hip is neither saved nor overwritten. Since it does not wait, nothing is verified. Check with job_status and probe_file. |

#### export_formats

```python
export_formats()
```

Tells which tool writes and reads which format, and what works in this installation.

### `usd`

USD export - written through the USD ROP (`usd_rop`) in `/stage` and reopened with pxr to compare.

#### export_usd

```python
export_usd(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, flatten: bool = True, set_metadata: bool = True, default_prim: str | None = None, run_usdchecker: bool = False, background: bool = False)
```

Exports a SOP or LOP through a USD ROP and reopens it with pxr to confirm.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP or LOP node path to export. Examples: /obj/castle/wall_body, /stage/layout |
| `file_path` | `str` | required | Path to save to. .usd / .usda (text) / .usdc (binary). $HIP can be used. The USD ROP does not write .usdz packages — write .usd, then use usdzip. |
| `comment` | `str` | required | Comment for the ROP (and sopimport) that is created. Stored in the scene, so in English. Example: "Export castle layout for Unreal" |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. When given, stored as time samples in one file. If omitted, the current frame only. |
| `flatten` | `bool` | `True` | If True, flattens the whole stage (savestyle=flattenstage, a self-contained file with references and sublayers resolved). If False, flattens only implicit layers and keeps file references (flattenimplicitlayers) — may break when moved. |
| `set_metadata` | `bool` | `True` | If True (default), the ROP fills in upAxis and metersPerUnit (ensuremetricsset). Otherwise other DCCs do not know the orientation and units. |
| `default_prim` | `str \| None` | `None` | Prim path to use as defaultPrim. Example: /wall_body. If omitted, SOPs use `/<SOP name>` (when set_metadata=True) and LOPs follow the ROP's default behavior. |
| `run_usdchecker` | `bool` | `False` | If True, also runs a compliance check with $HFS/bin/usdchecker. |
| `background` | `bool` | `False` | If True, writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (it bakes a copy of the current session and does not save the user's .hip). Check with job_status and probe_file. |

### `interchange`

Alembic, FBX and glTF export - interchange formats for DCCs and game engines. All written through ROPs.

#### export_alembic

```python
export_alembic(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, background: bool = False)
```

Exports a SOP through an Alembic ROP and reads it back to check point counts and hierarchy.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to export. Example: /obj/castle/wall_body |
| `file_path` | `str` | required | .abc path to save to. $HIP can be used. |
| `comment` | `str` | required | Comment for the ROP that is created. Stored in the scene, so in English. Example: "Alembic of wall body for Maya layout" |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If omitted, the current frame only. Frames go into one Alembic file as time samples. |
| `background` | `bool` | `False` | If True, writes in a separate hython process and returns immediately (no verification). Use it for long ranges. The scene must have been saved once (it bakes a copy of the current session and does not save the user's .hip). Check with job_status and probe_file. |

#### export_fbx

```python
export_fbx(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, ascii_format: bool = False, convert_units: bool = False, axis: FbxAxis | None = None, deforms_as_vertex_cache: bool = False, background: bool = False)
```

Exports an OBJ subtree or a single SOP through an FBX ROP and checks the header.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path to export. An OBJ node (the whole subtree) or a SOP (just that). |
| `file_path` | `str` | required | .fbx path to save to. $HIP can be used. |
| `comment` | `str` | required | Comment for the ROP that is created. Stored in the scene, so in English. Example: "FBX of castle props for Unity" |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If omitted, the current frame only. |
| `ascii_format` | `bool` | `False` | If True, writes text FBX (`exportkind`). For debugging; files get larger. Default is binary. (The ROP's default is ASCII, so it is turned off here.) |
| `convert_units` | `bool` | `False` | If True, converts Houdini units (meters by default) to FBX's default unit, centimeters (`convertunits`). Turn it on if things look 1/100 size in Unreal or Maya. |
| `axis` | `FbxAxis \| None` | `None` | Axis system (`axissystem`, turns on `convertaxis`). yupright (Y-up right-handed, Maya and Unity), yupleft (Y-up left-handed), zupright (Z-up right-handed, 3ds Max and Unreal side), currentup (Houdini as is). No conversion if omitted. |
| `deforms_as_vertex_cache` | `bool` | `False` | If True, objects with a Deform SOP are written as vertex caches instead of skins (`deformsasvcs`). Only meaningful with frame_range. |
| `background` | `bool` | `False` | If True, writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (it bakes a copy of the current session and does not save the user's .hip). Check with job_status and probe_file. |

#### export_gltf

```python
export_gltf(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, export_materials: bool = True, draco_compression: bool = False, background: bool = False)
```

Exports a SOP or OBJ to .gltf/.glb through a glTF ROP and reads the file to confirm.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP or OBJ node path to export. Examples: /obj/castle/wall_body, /obj/castle |
| `file_path` | `str` | required | Path to save to. .glb (single file, recommended) or .gltf (JSON plus a .bin beside it). |
| `comment` | `str` | required | Comment for the ROP that is created. Stored in the scene, so in English. Example: "glTF of castle props for the web viewer" |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. When given, that range is stored as animation. If omitted, the current frame only. |
| `export_materials` | `bool` | `True` | If False, leaves materials out and writes only geometry. |
| `draco_compression` | `bool` | `False` | If True, compresses meshes with Draco. The receiver must support KHR_draco_mesh_compression. |
| `background` | `bool` | `False` | If True, writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (it bakes a copy of the current session and does not save the user's .hip). Check with job_status and probe_file. |

### `load`

Import tools — files into the scene, and a look inside a file before importing it.

#### probe_file

```python
probe_file(file_path: str, detail: bool = False)
```

**Actually opens** a file and returns what is inside.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | Path of the file to open. Houdini variables such as $HIP can be used. |
| `detail` | `bool` | `False` | If True, looks deeper (resolved layer list for USD; attributes and face sets for Alembic). Slower. |

#### import_geometry

```python
import_geometry(parent: str, file_path: str, comment: str, name: str | None = None, display: bool = False)
```

Brings a geometry file on disk into a SOP (file -> SOP). Cooks it and returns what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network path to create the node in. Example: /obj or /obj/castle |
| `file_path` | `str` | required | File path to read. Houdini variables such as $HIP can be used. |
| `comment` | `str` | required | Why this node exists, in English. Read by whoever opens the scene. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. Choose a name that shows its role. |
| `display` | `bool` | `False` | When reading into an existing SOP network, True moves the display/render flags to the reader. Default False. When parent is /obj and a new geo is created, the reader is always displayed. |

#### import_fbx

```python
import_fbx(file_path: str, comment: str, as_subnet: bool = True, name: str | None = None, import_animation: bool = True, import_materials: bool = True, convert_units: bool = False)
```

Brings a scene FBX (cameras, lights, object hierarchy, animation) into /obj and counts what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .fbx path to bring in. Houdini variables such as $HIP can be used. |
| `comment` | `str` | required | Comment for the imported subnet (or the top-level nodes), in English. Example: "Layout cameras and lights from the client FBX" |
| `as_subnet` | `bool` | `True` | If True (default), puts everything in one subnet under /obj. If False, unpacks straight into /obj — Houdini renames clashing names. |
| `name` | `str \| None` | `None` | Subnet name. If omitted, derived from the file name (e.g. layout_fbx). Choose a name that shows its role. |
| `import_animation` | `bool` | `True` | If False, imports without animation. |
| `import_materials` | `bool` | `True` | If False, does not import materials. |
| `convert_units` | `bool` | `False` | If True, converts FBX units (usually cm) to Houdini units. Turn it on if things come in 100 times too large. |

#### import_scene

```python
import_scene(file_path: str, node_pattern: str = '*', overwrite_on_conflict: bool = False)
```

Merges nodes from another .hip into the current scene. Counts what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hip / .hipnc / .hiplc path to merge. |
| `node_pattern` | `str` | `'*'` | Only nodes matching this pattern come in. Default is all. |
| `overwrite_on_conflict` | `bool` | `False` | Overwrites nodes at the same path. Hard to undo, so it must be asked for explicitly. |
