# houdini_mcp_cop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_cop.json` |
| requires | `houdini_mcp` |
| Tools | 4 |
| Modules (`TOOL_MODULES`) | `preview`, `network`, `export` |

## Overview

Copernicus (COP) tools: preview node output as images, read layer statistics, validate network wiring, and export layers to files through image ROPs. Legacy COP2 is not supported.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`copernicus-textures`](python3.13libs/houdini_mcp_cop/skills/copernicus-textures/SKILL.md) | Build procedural textures in Houdini Copernicus (copnet) and check them as images and statistics with the cop package tools, then export them correctly. Use when creating or editing COP networks, when a texture looks wrong in a render, when single-channel maps look black, or before exporting COP results to image files. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`cop_preview`](#cop_preview) | `preview` | View the images COP nodes produce, as one contact sheet (a replacement for the composite view). |  |
| [`cop_layer_info`](#cop_layer_info) | `preview` | Return numeric layer info for every output of a COP node. |  |
| [`validate_cop_network`](#validate_cop_network) | `network` | Scan a copnet and report wiring mistakes. COP nodes nested in subnets/blocks are checked recursively. |  |
| [`export_cop_layers`](#export_cop_layers) | `export` | Export COP node outputs to files through `image` ROPs, then read them back to verify. | ✓ |

## Details by module

### `preview`

View COP node results as images (cop_preview) and read layer statistics (cop_layer_info).

#### cop_preview

```python
cop_preview(nodes: list[str], frame: float | None = None, tile_size: int = 384, columns: int = 4, normalize: Literal['auto', 'on', 'off'] = 'auto')
```

View the images COP nodes produce, as one contact sheet (a replacement for the composite view).

| Argument | Type | Default | Description |
|---|---|---|---|
| `nodes` | `list[str]` | required | COP node paths. Append ":" plus an output name or number to pick an output. Max 16, e.g. ["/img/tex/noise1", "/img/tex/worley1:dist2"]. |
| `frame` | `float \| None` | `None` | Frame to view. Defaults to the current frame. |
| `tile_size` | `int` | `384` | Side length of one tile in pixels; image aspect is kept. |
| `columns` | `int` | `4` | Tiles per row. |
| `normalize` | `Literal['auto', 'on', 'off']` | `'auto'` | "auto", "on" (always stretch to range) or "off" (always clamp to 0..1). |

#### cop_layer_info

```python
cop_layer_info(path: str, frame: float | None = None)
```

Return numeric layer info for every output of a COP node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | COP node path, e.g. "/img/tex/worley1". |
| `frame` | `float \| None` | `None` | Frame to read. Defaults to the current frame. |

### `network`

Validate a Copernicus network: cook errors, type mismatches and unconnected inputs.

#### validate_cop_network

```python
validate_cop_network(path: str, cook: bool = True)
```

Scan a copnet and report wiring mistakes. COP nodes nested in subnets/blocks are checked recursively.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | copnet path, e.g. "/img/tex". |
| `cook` | `bool` | `True` | If True, cook the children first to get current errors. If False, only the last cooked (cached) state is read: faster but may be stale. |

### `export`

Export Copernicus layers to disk through image ROPs and verify the written files.

#### export_cop_layers

```python
export_cop_layers(cop_path: str, outputs: list[str], file_pattern: str, comment: str, frame_range: list[float] | None = None, color: Literal['auto', 'raw', 'converted'] = 'auto', resolution: list[int] | None = None)
```

Export COP node outputs to files through `image` ROPs, then read them back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `cop_path` | `str` | required | COP node to export, e.g. "/img/tex/worley1". |
| `outputs` | `list[str]` | required | Outputs to export, by name (see cop_layer_info or the `ports` of node_type_info(category="Cop", type_name=...)) or as numeric index strings, e.g. ["dist1", "2"]. |
| `file_pattern` | `str` | required | Output file path as written (variables like $HIP allowed). With two or more outputs it must contain the "{output}" placeholder (filled with the output name). When exporting several frames it must also contain a frame token such as "$F4". Example: "$HIP/tex/{output}.$F4.exr". |
| `comment` | `str` | required | Comment for each ROP created or reused; say why this export exists. Write it in English. |
| `frame_range` | `list[float] \| None` | `None` | [start], [start, end] or [start, end, step]. Omit to export only the current frame. |
| `color` | `Literal['auto', 'raw', 'converted']` | `'auto'` | "auto" (default), "raw" (no color conversion at all) or "converted" (always the ROP's OCIO conversion). auto rules: typeInfo Color is converted. RGB/RGBA with typeInfo Raw (procedural colors such as constant/ramp are usually Raw) is converted only when writing png/jpg/tga/bmp, and written raw to EXR etc. with a `color_warning`. Mono/UV/ID and data such as normals, positions and SDF are raw. When writing an RGB data map to PNG, pass color="raw" explicitly. |
| `resolution` | `list[int] \| None` | `None` | [width, height] positive integers (max 16384). If given, the export uses this size instead of the network default. |
