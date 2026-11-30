# houdini_mcp_render

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_render.json` |
| requires | `houdini_mcp` |
| Tools | 10 |
| Modules (`TOOL_MODULES`) | `settings`, `configure`, `check`, `run`, `result` |

## Overview

Render tools: configure Karma render settings, validate, render in the background, and read the result images.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`render-and-verify`](python3.13libs/houdini_mcp_render/skills/render-and-verify/SKILL.md) | Set up, run and verify Houdini Karma renders with the render package tools - render settings and AOVs, pre-render validation, background renders through a USD Render ROP, progress via job_status, cancelling, and pixel-level checks of the results. Use whenever you configure, start, monitor or check a render, or when a render is black, missing frames, blocked or taking over Houdini. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`render_settings`](#render_settings) | `settings` | Read the render settings of a LOP node's stage through the UsdRender schema. |  |
| [`list_renderers`](#list_renderers) | `settings` | List the Hydra render delegates this installation can use for final renders with husk. |  |
| [`list_aov_sources`](#list_aov_sources) | `configure` | List the AOV (RenderVar) names and sources that Karma in this installation can output. |  |
| [`set_render_settings`](#set_render_settings) | `configure` | Create or edit a Karma Render Settings LOP, then reread the stage to verify it. | ✓ |
| [`validate_render`](#validate_render) | `check` | Scan the stage and check it is ready to render. |  |
| [`start_render`](#start_render) | `run` | Put a USD Render ROP (Karma) in the scene and render it in a separate hython; Houdini does not block. | ✓ |
| [`image_info`](#image_info) | `result` | Open an image or texture and report resolution, channels, AOVs, bit depth and per-channel pixel statistics. |  |
| [`image_preview`](#image_preview) | `result` | Return a rendered image shrunk to a thumbnail as a picture, for checking by eye. |  |
| [`compare_images`](#compare_images) | `result` | Compare two renders pixel by pixel, to check that a change really made a difference. |  |
| [`image_sequence_report`](#image_sequence_report) | `result` | Scan a whole rendered sequence for missing frames, black frames and flicker. |  |

## Details by module

### `settings`

Read render settings from the stage (render_settings, list_renderers).

#### render_settings

```python
render_settings(path: str, settings_prim: str | None = None)
```

Read the render settings of a LOP node's stage through the UsdRender schema.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | LOP node path, e.g. /stage/karma_settings. |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim path to read. Defaults to the stage default. |

#### list_renderers

```python
list_renderers()
```

List the Hydra render delegates this installation can use for final renders with husk.

### `configure`

Write Karma render settings and list the AOVs that can be enabled (set_render_settings, list_aov_sources).

#### list_aov_sources

```python
list_aov_sources(renderer: Literal['karma'] = 'karma', pattern: str | None = None)
```

List the AOV (RenderVar) names and sources that Karma in this installation can output.

| Argument | Type | Default | Description |
|---|---|---|---|
| `renderer` | `Literal['karma']` | `'karma'` | Renderer. Only karma is supported for now (CPU and XPU share the same AOV definitions). |
| `pattern` | `str \| None` | `None` | Text that must appear in the name, label or sourceName (case-insensitive), e.g. "diffuse", "crypto". Omit for all. |

#### set_render_settings

```python
set_render_settings(lop: str, comment: str, camera: str | None = None, resolution: list[int] | None = None, samples: int | None = None, output: str | None = None, aovs: list[str] | None = None, name: str | None = None)
```

Create or edit a Karma Render Settings LOP, then reread the stage to verify it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Path of the karmarendersettings to edit, or of a LOP to attach a new one after. e.g. /stage/karma_settings, /stage/lights. |
| `comment` | `str` | required | English comment for the node, saying why these settings exist. e.g. "Preview settings: 640x360, 8 spp, beauty + diffuse". |
| `camera` | `str \| None` | `None` | USD prim path of the render camera (not a node path), e.g. /cameras/shot_cam. Checked to be a camera that exists on the input stage. |
| `resolution` | `list[int] \| None` | `None` | [width, height]. Switches resolution mode to manual. |
| `samples` | `int \| None` | `None` | Primary samples per pixel (`samplesperpixel`). 4-16 for previews. |
| `output` | `str \| None` | `None` | Output image path (`picture`). Set as written, e.g. $HIP/render/beauty.$F4.exr. |
| `aovs` | `list[str] \| None` | `None` | AOV names to enable: a name from toggles or render_vars of `list_aov_sources`, e.g. ["combineddiffuse", "albedo", "P", "CryptoObject"]. Never turns AOVs off. |
| `name` | `str \| None` | `None` | Node name when creating, showing its role (preview_settings). Defaults to karma_settings. |

### `check`

Check a stage before rendering (validate_render).

#### validate_render

```python
validate_render(path: str, settings_prim: str | None = None)
```

Scan the stage and check it is ready to render.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | LOP node path, or a usdrender_rop / karma ROP path. For a ROP, the LOP it points to is followed. |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim to check. Defaults to the stage default. |

### `run`

Start renders in the background with a USD Render ROP (start_render).

#### start_render

```python
start_render(target: str, comment: str, frame_range: list[float] | None = None, output: str | None = None, resolution: list[int] | None = None, renderer: str | None = None, settings_prim: str | None = None, samples_percent: float | None = None, rop_name: str | None = None, skip_validation: bool = False)
```

Put a USD Render ROP (Karma) in the scene and render it in a separate hython; Houdini does not block.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | LOP node path (/stage/karma_settings), USD Render ROP path (/stage/render_beauty), or the path of a .usd/.usda/.usdc/.usdz file to render. |
| `comment` | `str` | required | English comment for the ROP, saying what this render is for. e.g. "Beauty check render of the castle, 16 spp". |
| `frame_range` | `list[float] \| None` | `None` | [start], [start, end] or [start, end, step]. If omitted, only the current frame is rendered. Any `$FSTART`/`$FEND` expressions on the ROP are cleared and this value is set. Try 1-2 frames before a long sequence. |
| `output` | `str \| None` | `None` | Output image path override (`outputimage` on the ROP). Set as written ($HIP, $F4 allowed). If omitted, the RenderProduct path of RenderSettings is used. |
| `resolution` | `list[int] \| None` | `None` | [width, height] override (Override Resolution on the ROP). |
| `renderer` | `str \| None` | `None` | Hydra delegate token, e.g. BRAY_HdKarma, BRAY_HdKarmaXPU. Values not in the ROP's menu are rejected. Check with `list_renderers`. |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim path to use. Defaults to the stage default. |
| `samples_percent` | `float \| None` | `None` | Reduce the Karma sample count to this percentage, in (0, 100]. For check renders. |
| `rop_name` | `str \| None` | `None` | Name for a newly created ROP, showing its role (render_castle_beauty). Defaults to render_<LOP name> or render_usd_<file name>. |
| `skip_validation` | `bool` | `False` | Skip the pre-render check. |

### `result`

Read render result images: pixel stats, AOVs, previews, comparison and sequence checks.

#### image_info

```python
image_info(path: str, frame: float | None = None, subimage: int = 0, stats: bool = True, usage: Literal['color', 'scalar', 'normal'] | None = None)
```

Open an image or texture and report resolution, channels, AOVs, bit depth and per-channel pixel statistics.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Image path. Houdini variables like $HIP/$F4 and the <UDIM> token are allowed. |
| `frame` | `float \| None` | `None` | Frame to substitute when the path contains $F. |
| `subimage` | `int` | `0` | Subimage (AOV) number to inspect; see `aovs[].index`. |
| `stats` | `bool` | `True` | Whether to compute pixel statistics and diagnosis. If False, only the header and AOV list (faster on big files). |
| `usage` | `Literal['color', 'scalar', 'normal'] \| None` | `None` | Texture purpose: color / scalar / normal. If given, checks that the file suits it. |

#### image_preview

```python
image_preview(path: str, width: int = 512, frame: float | None = None, subimage: int = 0, exposure: float = 0.0)
```

Return a rendered image shrunk to a thumbnail as a picture, for checking by eye.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Image path. |
| `width` | `int` | `512` | Thumbnail width in pixels. Height follows the aspect ratio. |
| `frame` | `float \| None` | `None` | Frame to substitute when the path contains $F. |
| `subimage` | `int` | `0` | Subimage (AOV) number to view. |
| `exposure` | `float` | `0.0` | Exposure compensation in stops, e.g. +2 to view a dark render. |

#### compare_images

```python
compare_images(a: str, b: str, frame: float | None = None, fail_threshold: float = 0.01, warn_threshold: float = 0.001)
```

Compare two renders pixel by pixel, to check that a change really made a difference.

| Argument | Type | Default | Description |
|---|---|---|---|
| `a` | `str` | required | Path of the first image. |
| `b` | `str` | required | Path of the second image. |
| `frame` | `float \| None` | `None` | Frame to substitute when the paths contain $F. |
| `fail_threshold` | `float` | `0.01` | Differences above this value count as "failed pixels". |
| `warn_threshold` | `float` | `0.001` | Differences above this value count as "warned pixels". |

#### image_sequence_report

```python
image_sequence_report(path: str, start: float, end: float, inc: float = 1.0)
```

Scan a whole rendered sequence for missing frames, black frames and flicker.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path containing a frame variable like $F4, e.g. $HIP/render/beauty.$F4.exr. |
| `start` | `float` | required | Start frame. |
| `end` | `float` | required | End frame. |
| `inc` | `float` | `1.0` | Frame step. |
