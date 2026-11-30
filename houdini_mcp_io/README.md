# houdini_mcp_io

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_io.json` |
| requires | `houdini_mcp` |
| Tools | 10 |
| Modules (`TOOL_MODULES`) | `export`, `usd`, `interchange`, `load` |

## Overview

Import/export pack: moves data between the scene and disk (native geometry, USD, Alembic, FBX, glTF, loading files).

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`export-and-verify`](python3.13libs/houdini_mcp_io/skills/export-and-verify/SKILL.md) | Export Houdini geometry and stages to disk through named ROPs and bring files in, verifying every file by reading it back, with the io package tools - native geometry caches, USD, Alembic, FBX, glTF, file probing, FBX scene import and scene merging. Use when writing geometry or USD for another tool, DCC or game engine, importing external files, or when an exported file looks empty or wrong elsewhere. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`write_geometry`](#write_geometry) | `export` | Write SOP geometry to a native format through a Geometry ROP and re-read it to verify. | ✓ |
| [`export_formats`](#export_formats) | `export` | Tell which tool writes and reads each format and what works in this installation. |  |
| [`export_usd`](#export_usd) | `usd` | Export a SOP or LOP through a USD ROP and re-open it with pxr to verify. | ✓ |
| [`export_alembic`](#export_alembic) | `interchange` | Export a SOP through an Alembic ROP and re-read it to verify point count and hierarchy. | ✓ |
| [`export_fbx`](#export_fbx) | `interchange` | Export an OBJ subtree or a single SOP through an FBX ROP and check the header. | ✓ |
| [`export_gltf`](#export_gltf) | `interchange` | Export a SOP or OBJ to .gltf/.glb through a glTF ROP and read the file back to verify. | ✓ |
| [`probe_file`](#probe_file) | `load` | **Actually open** a file and report what is in it. |  |
| [`import_geometry`](#import_geometry) | `load` | Import a geometry file from disk as a SOP (file -> SOP) and cook it to report what came in. | ✓ |
| [`import_fbx`](#import_fbx) | `load` | Import a scene FBX (cameras, lights, object hierarchy, animation) into /obj and count what came in. | ✓ |
| [`import_scene`](#import_scene) | `load` | Merge nodes from another .hip into the current scene and count what came in. | ✓ |

## Details by module

### `export`

Export tools: write through ROPs and always re-read the result to verify it.

#### write_geometry

```python
write_geometry(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, verify: bool = True, background: bool = False)
```

Write SOP geometry to a native format through a Geometry ROP and re-read it to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node to export, e.g. /obj/castle/wall_body. |
| `file_path` | `str` | required | Output path. Houdini variables such as $HIP are allowed (set on the ROP verbatim). Supported extensions: .bgeo.sc (recommended) / .bgeo / .geo / .obj / .ply / .stl / .vdb. With frame_range it must contain a frame token such as $F4, e.g. $HIP/geo/wall_body.$F4.bgeo.sc. |
| `comment` | `str` | required | Comment for the created ROP; stored in the scene, so write it in English, e.g. "Bake wall geometry for layout, frames 1-24". |
| `overwrite` | `bool` | `False` | True to overwrite existing files; otherwise the call is rejected if any exists. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Default: the current frame only. The ROP's f1/f2 expressions ($FSTART/$FEND) are cleared and this value is set. |
| `verify` | `bool` | `True` | False skips the re-read; use only for very large caches. |
| `background` | `bool` | `False` | True cooks the same ROP in a separate hython process and returns immediately. Use it for long sequences (hundreds of frames), which would hit the main-thread time limit (120 s by default). The scene must have been saved once (to fix $HIP). A copy of the current session, including unsaved changes, is made in the job directory and that copy is cooked; the user's .hip is neither saved nor overwritten. Completion is not awaited and nothing is verified; check with job_status and probe_file. |

#### export_formats

```python
export_formats()
```

Tell which tool writes and reads each format and what works in this installation.

### `usd`

USD export: writes through the `/stage` USD ROP (`usd_rop`) and re-opens the file with pxr to compare.

#### export_usd

```python
export_usd(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, flatten: bool = True, set_metadata: bool = True, default_prim: str | None = None, run_usdchecker: bool = False, background: bool = False)
```

Export a SOP or LOP through a USD ROP and re-open it with pxr to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP or LOP node to export, e.g. /obj/castle/wall_body, /stage/layout. |
| `file_path` | `str` | required | Output path: .usd / .usda (text) / .usdc (binary). $HIP is allowed. The USD ROP does not write .usdz packages; write .usd and then use usdzip. |
| `comment` | `str` | required | Comment for the created ROP (and sopimport); stored in the scene, so write it in English, e.g. "Export castle layout for Unreal". |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If given, frames are stored as time samples in one file. Default: the current frame only. |
| `flatten` | `bool` | `True` | True flattens the whole stage (savestyle=flattenstage; a self-contained file with references and sublayers resolved). False flattens only implicit layers and keeps file references (flattenimplicitlayers); moving the file may break it. |
| `set_metadata` | `bool` | `True` | True (default) makes the ROP fill upAxis and metersPerUnit (ensuremetricsset). Without them other DCCs do not know orientation and units. |
| `default_prim` | `str \| None` | `None` | Prim path to use as defaultPrim, e.g. /wall_body. Default: `/<SOP name>` for a SOP (when set_metadata=True); for a LOP the ROP default applies. |
| `run_usdchecker` | `bool` | `False` | True also runs a conformance check with $HFS/bin/usdchecker. |
| `background` | `bool` | `False` | True writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (a copy of the current session is cooked; the user's .hip is not saved). Check with job_status and probe_file. |

### `interchange`

Alembic, FBX and glTF export: DCC / game-engine interchange formats, all written through ROPs.

#### export_alembic

```python
export_alembic(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, background: bool = False)
```

Export a SOP through an Alembic ROP and re-read it to verify point count and hierarchy.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node to export, e.g. /obj/castle/wall_body. |
| `file_path` | `str` | required | Output .abc path. $HIP is allowed. |
| `comment` | `str` | required | Comment for the created ROP; stored in the scene, so write it in English, e.g. "Alembic of wall body for Maya layout". |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Default: the current frame only. The frames go into one Alembic file as time samples. |
| `background` | `bool` | `False` | True writes in a separate hython process and returns immediately (no verification). Use for long ranges. The scene must have been saved once (a copy of the current session is cooked; the user's .hip is not saved). Check with job_status and probe_file. |

#### export_fbx

```python
export_fbx(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, ascii_format: bool = False, convert_units: bool = False, axis: FbxAxis | None = None, deforms_as_vertex_cache: bool = False, background: bool = False)
```

Export an OBJ subtree or a single SOP through an FBX ROP and check the header.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to export: an OBJ node (whole subtree) or a SOP (only that). |
| `file_path` | `str` | required | Output .fbx path. $HIP is allowed. |
| `comment` | `str` | required | Comment for the created ROP; stored in the scene, so write it in English, e.g. "FBX of castle props for Unity". |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Default: the current frame only. |
| `ascii_format` | `bool` | `False` | True writes text FBX (`exportkind`); for debugging, and the file gets larger. Default is binary (the ROP defaults to ASCII, so it is switched off here). |
| `convert_units` | `bool` | `False` | True converts Houdini units (meters by default) to the FBX default centimeters (`convertunits`). Turn it on if the size looks 1/100 in Unreal or Maya. |
| `axis` | `FbxAxis \| None` | `None` | Axis system (`axissystem`; turns on `convertaxis`). yupright (Y-up right-handed, Maya/Unity), yupleft (Y-up left-handed), zupright (Z-up right-handed, 3ds Max / Unreal side), currentup (keep Houdini's). Default: no conversion. |
| `deforms_as_vertex_cache` | `bool` | `False` | True exports objects with a Deform SOP as a vertex cache instead of a skin (`deformsasvcs`). Only meaningful with frame_range. |
| `background` | `bool` | `False` | True writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (a copy of the current session is cooked; the user's .hip is not saved). Check with job_status and probe_file. |

#### export_gltf

```python
export_gltf(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, export_materials: bool = True, draco_compression: bool = False, background: bool = False)
```

Export a SOP or OBJ to .gltf/.glb through a glTF ROP and read the file back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP or OBJ node to export, e.g. /obj/castle/wall_body, /obj/castle. |
| `file_path` | `str` | required | Output path: .glb (single file, recommended) or .gltf (JSON plus a .bin next to it). |
| `comment` | `str` | required | Comment for the created ROP; stored in the scene, so write it in English, e.g. "glTF of castle props for the web viewer". |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If given, the range is stored as an animation. Default: the current frame only. |
| `export_materials` | `bool` | `True` | False drops materials and writes only geometry. |
| `draco_compression` | `bool` | `False` | True compresses meshes with Draco; the receiver must support KHR_draco_mesh_compression. |
| `background` | `bool` | `False` | True writes in a separate hython process and returns immediately (no verification). The scene must have been saved once (a copy of the current session is cooked; the user's .hip is not saved). Check with job_status and probe_file. |

### `load`

Import tools: bring files into the scene, and open a file to inspect it before importing.

#### probe_file

```python
probe_file(file_path: str, detail: bool = False)
```

**Actually open** a file and report what is in it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | Path of the file to inspect. Houdini variables such as $HIP are allowed. |
| `detail` | `bool` | `False` | True looks deeper (resolved layer list for USD; attributes and face sets for Alembic). Slower. |

#### import_geometry

```python
import_geometry(parent: str, file_path: str, comment: str, name: str | None = None, display: bool = False)
```

Import a geometry file from disk as a SOP (file -> SOP) and cook it to report what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Path of the network to create the node in, e.g. /obj or /obj/castle. |
| `file_path` | `str` | required | Path of the file to read. Houdini variables such as $HIP are allowed. |
| `comment` | `str` | required | Why this node exists, in English; read by whoever opens the scene. |
| `name` | `str \| None` | `None` | Node name. Default: chosen by Houdini. Pick a name that shows the role. |
| `display` | `bool` | `False` | When adding to an existing SOP network, True moves the display and render flags to the reader. Default False. When parent is /obj and a new geo is created, it is always displayed. |

#### import_fbx

```python
import_fbx(file_path: str, comment: str, as_subnet: bool = True, name: str | None = None, import_animation: bool = True, import_materials: bool = True, convert_units: bool = False)
```

Import a scene FBX (cameras, lights, object hierarchy, animation) into /obj and count what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | Path of the .fbx to import. Houdini variables such as $HIP are allowed. |
| `comment` | `str` | required | Comment for the imported subnet (or top-level nodes), in English, e.g. "Layout cameras and lights from the client FBX". |
| `as_subnet` | `bool` | `True` | True (default) puts everything in one subnet under /obj. False unpacks straight into /obj; Houdini renames on name clashes. |
| `name` | `str \| None` | `None` | Subnet name. Default: derived from the file name (e.g. layout_fbx). Pick a name that shows the role. |
| `import_animation` | `bool` | `True` | False imports without animation. |
| `import_materials` | `bool` | `True` | False skips materials. |
| `convert_units` | `bool` | `False` | True converts FBX units (usually cm) to Houdini units. Turn it on if the import turns out 100x too large. |

#### import_scene

```python
import_scene(file_path: str, node_pattern: str = '*', overwrite_on_conflict: bool = False)
```

Merge nodes from another .hip into the current scene and count what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | Path of the .hip / .hipnc / .hiplc to merge. |
| `node_pattern` | `str` | `'*'` | Only nodes matching this pattern are brought in. Default: all. |
| `overwrite_on_conflict` | `bool` | `False` | Overwrite nodes with the same path. Hard to undo, so it must be requested explicitly. |
