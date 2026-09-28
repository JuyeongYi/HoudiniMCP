# houdini_mcp_cop

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_cop.json` |
| requires | `houdini_mcp` |
| Tools | 5 |
| Modules (`TOOL_MODULES`) | `preview`, `network`, `export` |

## Overview

```text
COP (Copernicus) pack - build image networks, look at the results, and export them to files.

    preview  cop_preview (node outputs as pictures), cop_layer_info (layer statistics)
    network  cop_node_ports (connector types before creating), validate_cop_network (connection checks)
    export   export_cop_layers (exports through an `image` ROP and reads the files back to verify)

Why it exists (2026-09-13, castle destruction scene): stone and ground textures were built in COP,
but there was no way to see the result, so they were exported and turned into PNGs with an
external tool. Single-channel maps came out black, so they were attached to materials without
really being checked, and the spongy quality only showed up in the render. The model needs to see
the equivalent of the COP composite view directly.

Legacy COP2 (cop2net) is not handled. Only Copernicus (copnet), available since Houdini 20.5, is accepted.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`cop_preview`](#cop_preview) | `preview` | Shows the images COP nodes produce as pictures. Stands in for the composite view. |  |
| [`cop_layer_info`](#cop_layer_info) | `preview` | Returns layer information as numbers for each output of a COP node. |  |
| [`cop_node_ports`](#cop_node_ports) | `network` | Shows a COP node type's input/output connector names and data types before creating it. |  |
| [`validate_cop_network`](#validate_cop_network) | `network` | Scans one copnet and reports connection mistakes. COP nodes nested in subnets/blocks are checked recursively (looking only at direct children could report ok=True while a level below is broken). |  |
| [`export_cop_layers`](#export_cop_layers) | `export` | Bakes a COP node's outputs to files through an `image` ROP and reads them back to verify. | ✓ |

## Details by module

### `preview`

See the images COP nodes produce and read them as numbers.

#### cop_preview

```python
cop_preview(nodes: list[str], frame: float | None = None, tile_size: int = 384, columns: int = 4, normalize: str = 'auto')
```

Shows the images COP nodes produce as pictures. Stands in for the composite view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `nodes` | `list[str]` | required | COP node paths. To pick an output, append ":" and a name or number. At most 16. Example: ["/img/tex/noise1", "/img/tex/worley1:dist2"] |
| `frame` | `float \| None` | `None` | Frame to look at. Defaults to the current frame. |
| `tile_size` | `int` | `384` | Side length of one tile in pixels. Image aspect ratio is kept. |
| `columns` | `int` | `4` | Number of tiles per row. |
| `normalize` | `str` | `'auto'` | "auto", "on" (always stretch to the range), "off" (always clip to 0..1). |

#### cop_layer_info

```python
cop_layer_info(path: str, frame: float | None = None)
```

Returns layer information as numbers for each output of a COP node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | COP node path. Example: "/img/tex/worley1" |
| `frame` | `float \| None` | `None` | Frame to look at. Defaults to the current frame. |

### `network`

Checks the structure of a COP network before and after building it.

#### cop_node_ports

```python
cop_node_ports(node_type: str)
```

Shows a COP node type's input/output connector names and data types before creating it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `node_type` | `str` | required | COP node type name. Examples: "worleynoise", "blur", "heighttonormal". Versioned names (e.g. "foo::2.0") work too. |

#### validate_cop_network

```python
validate_cop_network(path: str, cook: bool = True)
```

Scans one copnet and reports connection mistakes. COP nodes nested in subnets/blocks are checked recursively (looking only at direct children could report ok=True while a level below is broken).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | copnet path. Example: "/img/tex" |
| `cook` | `bool` | `True` | If True, cooks the child nodes first to get current errors. If False, looks only at the last cooked (cached) state - faster, but errors may be stale. |

### `export`

Bakes Copernicus results to disk.

#### export_cop_layers

```python
export_cop_layers(cop_path: str, outputs: list[str], file_pattern: str, frame_range: list[float] | None, comment: str, color: Literal['auto', 'raw', 'converted'] = 'auto', resolution: list[int] | None = None)
```

Bakes a COP node's outputs to files through an `image` ROP and reads them back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `cop_path` | `str` | required | Path of the COP node to export. Example: "/img/tex/worley1" |
| `outputs` | `list[str]` | required | Outputs to export. Names (check with `cop_layer_info` or `cop_node_ports`) or numeric index strings. Example: ["dist1", "2"] |
| `file_pattern` | `str` | required | Raw output file path (variables such as $HIP allowed). With two or more outputs it must contain the "{output}" placeholder (filled with the output name). When baking several frames it also needs a frame token such as "$F4". Example: "$HIP/tex/{output}.$F4.exr" |
| `frame_range` | `list[float] \| None` | required | [start] / [start, end] / [start, end, step]. If omitted, bakes only the current frame. |
| `comment` | `str` | required | Comment put on each ROP created or reused. Someone opening the scene later must be able to tell why this export exists. |
| `color` | `Literal['auto', 'raw', 'converted']` | `'auto'` | "auto" (decided from the output's typeInfo - only Color gets color conversion, the rest raw), "raw" (no color conversion for any), "converted" (the ROP's default OCIO conversion for all). Data maps (height, roughness, normal, mask) must stay raw to keep their values. |
| `resolution` | `list[int] \| None` | `None` | [width, height]. When given, bakes at this size instead of the COP network's default resolution. |
