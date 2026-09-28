# houdini_mcp_render

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_render.json` |
| requires | `houdini_mcp` |
| Tools | 11 |
| Modules (`TOOL_MODULES`) | `settings`, `configure`, `check`, `run`, `result` |

## Overview

```text
Pack that starts renders, tracks their progress and actually reads the result images to check them.

This pack exists for that last part. A tool that starts a render and returns "done" cannot tell
when pitch-black frames come out. When a render finishes, the tools here read the pixels with
OpenImageIO, compute per-channel statistics, and say so if the image is black or contains NaNs.

Modules:

    settings   reads render settings through the UsdRender schema, available delegates
    configure  writes Karma Render Settings and reads them back to verify, AOV source list
    check      checks what is missing before a render starts
    run        renders a USD Render ROP in a background hython, cancelling
    result     reads images for statistics, AOVs, texture usage, thumbnails and comparisons

Progress tracking is not in this pack. It writes job files following the background job file
contract, and base's `job_status` reads them. Blocking ROP runs are handled by base's `run_rop`.

Modules starting with an underscore (_common, _paths, _rop, _usdrender, _image) are helpers and not
listed here. Other tool packs (including houdini_mcp_base) are not imported. register_pack loads
only the modules listed in TOOL_MODULES, each in isolation.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`render_settings`](#render_settings) | `settings` | Reads the render settings of the stage a LOP node produces, through the UsdRender schema. |  |
| [`list_renderers`](#list_renderers) | `settings` | The Hydra render delegates actually available in this installation. |  |
| [`list_aov_sources`](#list_aov_sources) | `configure` | Lists the AOV (RenderVar) names and sources that Karma in this installation can output. |  |
| [`set_render_settings`](#set_render_settings) | `configure` | Creates or edits a Karma Render Settings LOP and reads it back from the stage to verify. | ✓ |
| [`validate_render`](#validate_render) | `check` | Scans the stage to check whether it is ready to render. |  |
| [`start_render`](#start_render) | `run` | Puts a USD Render ROP (Karma) in the scene and renders it in a separate hython. Houdini does not block. | ✓ |
| [`cancel_render`](#cancel_render) | `run` | Cancels a background render launched by start_render, including hython and the husk under it. |  |
| [`image_info`](#image_info) | `result` | Opens an image or texture and reports resolution, channels, AOVs, bit depth and per-channel pixel statistics. |  |
| [`image_preview`](#image_preview) | `result` | Shrinks a rendered image to a thumbnail and returns it as a picture, for checking by eye. |  |
| [`compare_images`](#compare_images) | `result` | Compares two renders pixel by pixel, to check a fix really changed something. |  |
| [`image_sequence_report`](#image_sequence_report) | `result` | Scans a whole rendered sequence for missing frames, black frames and flicker. |  |

## Details by module

### `settings`

Tools that read render settings.

#### render_settings

```python
render_settings(path: str, settings_prim: str | None = None)
```

Reads the render settings of the stage a LOP node produces, through the UsdRender schema.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | LOP node path. Example: /stage/karma_settings |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim path to read. Stage default if omitted. |

#### list_renderers

```python
list_renderers()
```

The Hydra render delegates actually available in this installation.

### `configure`

Tools that write render settings and tell which AOVs are available.

#### list_aov_sources

```python
list_aov_sources(renderer: Literal['karma'] = 'karma', pattern: str | None = None)
```

Lists the AOV (RenderVar) names and sources that Karma in this installation can output.

| Argument | Type | Default | Description |
|---|---|---|---|
| `renderer` | `Literal['karma']` | `'karma'` | Renderer. Only karma is supported for now (CPU and XPU share the same AOV definitions). |
| `pattern` | `str \| None` | `None` | Text that must appear in the name, label or sourceName (case-insensitive). Examples: "diffuse", "crypto". All if omitted. |

#### set_render_settings

```python
set_render_settings(lop: str, comment: str, camera: str | None = None, resolution: list[int] | None = None, samples: int | None = None, output: str | None = None, aovs: list[str] | None = None, name: str | None = None)
```

Creates or edits a Karma Render Settings LOP and reads it back from the stage to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `lop` | `str` | required | Path of the karmarendersettings to edit, or of the LOP to append a new one after. Examples: /stage/karma_settings, /stage/lights |
| `comment` | `str` | required | English comment for the node: what these settings are for. Example: "Preview settings: 640x360, 8 spp, beauty + diffuse". |
| `camera` | `str \| None` | `None` | USD prim path of the render camera (not a node path). Example: /cameras/shot_cam. Checked to exist in the input stage. |
| `resolution` | `list[int] \| None` | `None` | [width, height]. Switches the resolution mode to manual. |
| `samples` | `int \| None` | `None` | Primary samples per pixel (`samplesperpixel`). 4-16 for checks. |
| `output` | `str \| None` | `None` | Output image path (`picture`). Set verbatim ($HIP/render/beauty.$F4.exr). |
| `aovs` | `list[str] \| None` | `None` | Names of the AOVs to turn on. The toggles or render_vars names from `list_aov_sources`. Example: ["combineddiffuse", "albedo", "P", "CryptoObject"]. Nothing is turned off. |
| `name` | `str \| None` | `None` | Node name when creating one, showing its role (preview_settings). karma_settings if omitted. |

### `check`

Tool that checks before a render starts.

#### validate_render

```python
validate_render(path: str, settings_prim: str | None = None)
```

Scans the stage to check whether it is ready to render.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | LOP node path, or a usdrender_rop / karma ROP path. Given a ROP, follows the LOP it points to. |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim to check. Stage default if omitted. |

### `run`

Tools that start renders in the background and cancel them.

#### start_render

```python
start_render(target: str, comment: str, frame_range: list[float] | None = None, output: str | None = None, resolution: list[int] | None = None, renderer: str | None = None, settings_prim: str | None = None, samples_percent: float | None = None, rop_name: str | None = None, skip_validation: bool = False)
```

Puts a USD Render ROP (Karma) in the scene and renders it in a separate hython. Houdini does not block.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | LOP node path (/stage/karma_settings), USD Render ROP path (/stage/render_beauty), or a .usd/.usda/.usdc/.usdz file path to render. |
| `comment` | `str` | required | English comment for the ROP: what this render is for. Example: "Beauty check render of the castle, 16 spp". |
| `frame_range` | `list[float] \| None` | `None` | [start], [start, end] or [start, end, step]. If omitted, renders only the current frame. The ROP's `$FSTART`/`$FEND` expressions are cleared and this value is set. Test 1-2 frames before long sequences. |
| `output` | `str \| None` | `None` | Output image path override (the ROP's `outputimage`). Set verbatim ($HIP, $F4 can be used). If omitted, the RenderProduct path in the RenderSettings. |
| `resolution` | `list[int] \| None` | `None` | [width, height] override (the ROP's Override Resolution). |
| `renderer` | `str \| None` | `None` | Hydra delegate token. Examples: BRAY_HdKarma, BRAY_HdKarmaXPU. Values not in the ROP's menu are refused. Check with `list_renderers`. |
| `settings_prim` | `str \| None` | `None` | RenderSettings prim path to use. Stage default if omitted. |
| `samples_percent` | `float \| None` | `None` | Reduces Karma sample counts to this percentage (0-100]. For check renders. |
| `rop_name` | `str \| None` | `None` | Name of the ROP to create, showing its role (render_castle_beauty). If omitted, render_<LOP name> or render_usd_<file name>. |
| `skip_validation` | `bool` | `False` | Skips the pre-render check. |

#### cancel_render

```python
cancel_render(job: str)
```

Cancels a background render launched by start_render, including hython and the husk under it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `job` | `str` | required | Job id returned by start_render. Example: houdini_mcp_render-1a2b3c4d |

### `result`

Tools that read render result images.

#### image_info

```python
image_info(path: str, frame: float | None = None, subimage: int = 0, stats: bool = True, usage: Literal['color', 'scalar', 'normal'] | None = None)
```

Opens an image or texture and reports resolution, channels, AOVs, bit depth and per-channel pixel statistics.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Image path. Houdini variables such as $HIP/$F4 and the <UDIM> token can be used. |
| `frame` | `float \| None` | `None` | Frame substituted when the path contains $F. |
| `subimage` | `int` | `0` | Subimage (AOV) number to look at. `aovs[].index`. |
| `stats` | `bool` | `True` | Whether to compute pixel statistics and diagnostics. If False, only the header and AOV list (fast on large files). |
| `usage` | `Literal['color', 'scalar', 'normal'] \| None` | `None` | Texture usage - color / scalar / normal. When given, judges whether the file fits that usage. |

#### image_preview

```python
image_preview(path: str, width: int = 512, frame: float | None = None, subimage: int = 0, exposure: float = 0.0)
```

Shrinks a rendered image to a thumbnail and returns it as a picture, for checking by eye.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Image path. |
| `width` | `int` | `512` | Thumbnail width in pixels. Height follows the aspect ratio. |
| `frame` | `float \| None` | `None` | Frame substituted when the path contains $F. |
| `subimage` | `int` | `0` | Subimage (AOV) number to look at. |
| `exposure` | `float` | `0.0` | Exposure correction in stops. Such as +2 for viewing dark renders. |

#### compare_images

```python
compare_images(a: str, b: str, frame: float | None = None, fail_threshold: float = 0.01, warn_threshold: float = 0.001)
```

Compares two renders pixel by pixel, to check a fix really changed something.

| Argument | Type | Default | Description |
|---|---|---|---|
| `a` | `str` | required | First image path. |
| `b` | `str` | required | Second image path. |
| `frame` | `float \| None` | `None` | Frame substituted when both paths contain $F. |
| `fail_threshold` | `float` | `0.01` | Differences larger than this count as 'failed pixels'. |
| `warn_threshold` | `float` | `0.001` | Differences larger than this count as 'warning pixels'. |

#### image_sequence_report

```python
image_sequence_report(path: str, start: float, end: float, inc: float = 1.0)
```

Scans a whole rendered sequence for missing frames, black frames and flicker.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path containing a frame variable such as $F4. Example: $HIP/render/beauty.$F4.exr |
| `start` | `float` | required | Start frame. |
| `end` | `float` | required | End frame. |
| `inc` | `float` | `1.0` | Frame increment. |
