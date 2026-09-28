# houdini_mcp_chop

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_chop.json` |
| requires | `houdini_mcp` |
| Tools | 15 |
| Modules (`TOOL_MODULES`) | `build`, `data`, `transfer`, `files`, `bake`, `audio` |

## Overview

```text
CHOP tool pack — treats channels as **analysis results** rather than lists of values.

KineFX animation (FBX character import, MotionClip, retargeting, character FBX export) is not
this pack's job — `houdini_mcp_rig` handles it together with skeletons, MotionClips and APEX
graphs. This pack only covers channel analysis, filters, transfer (CHOP<->parameters), files and
audio. Setting, reading and deleting keys on a single parameter lives in the anim module of
`houdini_mcp_base`.

    build      CHOP network and node creation, applying filters (before/after statistics)
    data       channel lists, statistics (including loop and spike checks) and samples — numpy bulk path
    transfer   CHOP <-> parameters (bake to keys, pull parameters in, export flag)
    files      Houdini channel file I/O (.clip/.bclip, .chan/.bchan)
    bake       bakes parameter expressions to keyframes and verifies the values match
    audio      reads audio files and analyses the waveform

Samples are not read one by one. `hou.Track.allSamples()` returns the whole range at once and
numpy condenses it. Measured, the difference is 360x for 240 samples (see
docs/design/packs/chop.md).

This pack does not import other tool packs (including `houdini_mcp_base`). The path and ROP
helpers it uses are copied into `_paths.py`/`_common.py` (decision 1 — packs are fully
independent). It imports only the registry and `undoable` from `houdini_mcp`.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_chop_network`](#create_chop_network) | `build` | Creates a CHOP network (chopnet). | ✓ |
| [`create_chop_node`](#create_chop_node) | `build` | Creates a CHOP inside a CHOP network, cooks it and returns its channels. | ✓ |
| [`apply_chop_filter`](#apply_chop_filter) | `build` | Appends a filter after a CHOP and returns **a comparison of before/after statistics**. | ✓ |
| [`list_channels`](#list_channels) | `data` | A CHOP's channel list. One line each with name, sample count and value range. |  |
| [`channel_stats`](#channel_stats) | `data` | Full analysis of channels. The core tool of this pack. |  |
| [`channel_samples`](#channel_samples) | `data` | Looks at a channel's **actual values**, narrowed to a span or thinned out. |  |
| [`export_to_keyframes`](#export_to_keyframes) | `transfer` | Bakes CHOP channels into parameter keyframes. Returns them **after verifying the values match**. | ✓ |
| [`import_from_parms`](#import_from_parms) | `transfer` | Brings animated parameters into a Channel CHOP. | ✓ |
| [`set_chop_export`](#set_chop_export) | `transfer` | Turns a CHOP's export flag on or off. Drives parameters **live**. | ✓ |
| [`export_channels`](#export_channels) | `files` | Writes a CHOP's output to a clip file. Channel names are preserved. | ✓ |
| [`import_channels`](#import_channels) | `files` | Reads a channel file into a File CHOP and returns what actually came in. | ✓ |
| [`export_parm_channels`](#export_parm_channels) | `files` | Writes parameter animation to `.chan` / `.bchan`, which other DCCs read. |  |
| [`import_parm_channels`](#import_parm_channels) | `files` | Reads `.chan` / `.bchan` into parameter keyframes. | ✓ |
| [`bake_channels`](#bake_channels) | `bake` | Bakes the expressions on parameters into keyframes. Returns them after checking the values were preserved. | ✓ |
| [`load_audio`](#load_audio) | `audio` | Reads an audio file into a File CHOP and returns an analysis of the waveform. | ✓ |

## Details by module

### `build`

Create CHOP networks and nodes and apply filters.

#### create_chop_network

```python
create_chop_network(parent: str, comment: str, name: str | None = None)
```

Creates a CHOP network (chopnet).

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent path to place the network in. Example: /obj |
| `comment` | `str` | required | What this network is for. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |

#### create_chop_node

```python
create_chop_node(parent: str, node_type: str, comment: str, name: str | None = None, parms: dict[str, Any] | None = None, inputs: Sequence[str] | None = None)
```

Creates a CHOP inside a CHOP network, cooks it and returns its channels.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path, as returned by create_chop_network. |
| `node_type` | `str` | required | CHOP type name. Examples: noise, wave, constant |
| `comment` | `str` | required | What this node does. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `parms` | `dict[str, Any] \| None` | `None` | Parameters to set. Example: {"channelname": "shake", "amp": 0.4} |
| `inputs` | `Sequence[str] \| None` | `None` | CHOP paths to wire as inputs, in order from input 0. |

#### apply_chop_filter

```python
apply_chop_filter(path: str, filter: str, comment: str, name: str | None = None, strength: float | None = None, parms: dict[str, Any] | None = None)
```

Appends a filter after a CHOP and returns **a comparison of before/after statistics**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the CHOP to filter. |
| `filter` | `str` | required | One of lag, smooth, limit, shift, resample, spring, jiggle. |
| `comment` | `str` | required | Why this filter is applied. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `strength` | `float \| None` | `None` | The filter's main parameter. Node default if omitted. See the table above for which parameter it maps to. Giving it to a filter without a strength, such as limit, is an error — use parms instead. |
| `parms` | `dict[str, Any] \| None` | `None` | Overrides detailed parameters directly. Example: {"min": 0, "max": 1} |

### `data`

Read channels — as analysis results, not lists of values.

#### list_channels

```python
list_channels(path: str, output_index: int = 0)
```

A CHOP's channel list. One line each with name, sample count and value range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `output_index` | `int` | `0` | Output number, for CHOPs with several outputs. |

#### channel_stats

```python
channel_stats(path: str, channels: Sequence[str] | None = None, output_index: int = 0, sections: Sequence[ChannelSection] | None = None, spike_threshold: float = c.SPIKE_THRESHOLD, still_tolerance: float | None = None, loop_tolerance: float = c.LOOP_TOLERANCE, sparkline_points: int = c.SPARKLINE_POINTS)
```

Full analysis of channels. The core tool of this pack.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `channels` | `Sequence[str] \| None` | `None` | Names of the channels to look at. All if omitted. |
| `output_index` | `int` | `0` | Output number, for CHOPs with several outputs. |
| `sections` | `Sequence[ChannelSection] \| None` | `None` | Analysis items to return; choose from stats/spikes/still/loop/sparkline. If omitted, all are returned (same as before). |
| `spike_threshold` | `float` | `c.SPIKE_THRESHOLD` | Spike detection threshold. Lower is more sensitive. Default 6.0 |
| `still_tolerance` | `float \| None` | `None` | Change treated as still. If omitted, 0.01% of the value range. |
| `loop_tolerance` | `float` | `c.LOOP_TOLERANCE` | Loop check tolerance, as a fraction of the value range. Default 0.01 |
| `sparkline_points` | `int` | `c.SPARKLINE_POINTS` | Number of sparkline points. Default 48 |

#### channel_samples

```python
channel_samples(path: str, channel: str, start_frame: float | None = None, end_frame: float | None = None, max_points: int = MAX_SAMPLE_POINTS, output_index: int = 0)
```

Looks at a channel's **actual values**, narrowed to a span or thinned out.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `channel` | `str` | required | Name of the channel to look at. list_channels lists them. |
| `start_frame` | `float \| None` | `None` | Start frame of the span. Defaults to the start of the channel. |
| `end_frame` | `float \| None` | `None` | End frame of the span (inclusive). Defaults to the end of the channel. |
| `max_points` | `int` | `MAX_SAMPLE_POINTS` | Upper limit on returned values. Beyond it, values are thinned at even intervals. |
| `output_index` | `int` | `0` | Output number, for CHOPs with several outputs. |

### `transfer`

Move between CHOPs and parameters.

#### export_to_keyframes

```python
export_to_keyframes(path: str, targets: dict[str, str] | None = None, channels: Sequence[str] | None = None, interpolation: str = 'linear', output_index: int = 0)
```

Bakes CHOP channels into parameter keyframes. Returns them **after verifying the values match**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `targets` | `dict[str, str] \| None` | `None` | Channel name -> parameter path. Example: {"shake": "/obj/cam/tx"} |
| `channels` | `Sequence[str] \| None` | `None` | Names of the channels to bake. If omitted, all (or the keys of targets). |
| `interpolation` | `str` | `'linear'` | constant / linear / cubic / bezier / ease. Default linear. |
| `output_index` | `int` | `0` | Output number, for CHOPs with several outputs. |

#### import_from_parms

```python
import_from_parms(parent: str, parms: Sequence[str], comment: str, name: str | None = None)
```

Brings animated parameters into a Channel CHOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path, as returned by create_chop_network. |
| `parms` | `Sequence[str]` | required | Parameter paths to bring in. Example: ["/obj/cam/tx", "/obj/cam/ty"] |
| `comment` | `str` | required | What is being brought in. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |

#### set_chop_export

```python
set_chop_export(path: str, enable: bool = True)
```

Turns a CHOP's export flag on or off. Drives parameters **live**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `enable` | `bool` | `True` | True turns it on, False turns it off. |

### `files`

Exchange channels as Houdini-format files. No custom JSON format is invented.

#### export_channels

```python
export_channels(path: str, file_path: str, start_frame: float | None = None, end_frame: float | None = None, step: float = 1.0)
```

Writes a CHOP's output to a clip file. Channel names are preserved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `file_path` | `str` | required | File path to write. .clip / .bclip / .bclip.sc. Variables such as $HIP are used as-is. |
| `start_frame` | `float \| None` | `None` | Start frame of the span recorded on the ROP. If omitted, presses at the current frame only. |
| `end_frame` | `float \| None` | `None` | End frame of the span (inclusive). Defaults to start_frame. |
| `step` | `float` | `1.0` | Frame step when pressing over the span. Default 1. |

#### import_channels

```python
import_channels(parent: str, file_path: str, comment: str, name: str | None = None)
```

Reads a channel file into a File CHOP and returns what actually came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path. |
| `file_path` | `str` | required | File path to read. Variables such as $HIP are used as-is - set verbatim on the File CHOP. |
| `comment` | `str` | required | What these channels are. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |

#### export_parm_channels

```python
export_parm_channels(parms: Sequence[str], file_path: str, start_frame: float | None = None, end_frame: float | None = None)
```

Writes parameter animation to `.chan` / `.bchan`, which other DCCs read.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths to export. Example: ["/obj/cam/tx", "/obj/cam/ty"] |
| `file_path` | `str` | required | File path to write. .chan or .bchan. Variables such as $HIP are used as-is. |
| `start_frame` | `float \| None` | `None` | Start frame. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | End frame (inclusive). Defaults to the scene's global end. |

#### import_parm_channels

```python
import_parm_channels(parms: Sequence[str], file_path: str, start_frame: float | None = None, end_frame: float | None = None)
```

Reads `.chan` / `.bchan` into parameter keyframes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths that receive the values. Must match the column order. |
| `file_path` | `str` | required | File path to read. .chan or .bchan. Variables such as $HIP are used as-is. |
| `start_frame` | `float \| None` | `None` | Start frame of the span to write. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | End frame (inclusive). Defaults to the scene's global end. |

### `bake`

Bake parameter expressions to keyframes and **verify the baked values match the originals.**

#### bake_channels

```python
bake_channels(parms: Sequence[str], start_frame: float | None = None, end_frame: float | None = None, step: float = 1.0, interpolation: str = 'linear', keep_expression: bool = False)
```

Bakes the expressions on parameters into keyframes. Returns them after checking the values were preserved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths to bake. Example: ["/obj/cam/tx", "/obj/cam/rz"] |
| `start_frame` | `float \| None` | `None` | Start frame. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | End frame (inclusive). Defaults to the scene's global end. |
| `step` | `float` | `1.0` | Key spacing (frames). 1 means every frame. |
| `interpolation` | `str` | `'linear'` | constant / linear / cubic / bezier / ease. Default linear. |
| `keep_expression` | `bool` | `False` | If True, keeps the expression and only adds keys. Usually False. |

### `audio`

Read audio and **analyse the waveform.**

#### load_audio

```python
load_audio(parent: str, file_path: str, comment: str, name: str | None = None, envelope_points: int = ENVELOPE_POINTS, set_audio_flag: bool = False)
```

Reads an audio file into a File CHOP and returns an analysis of the waveform.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path, as returned by create_chop_network. |
| `file_path` | `str` | required | Audio file path. .wav has been verified. Variables such as $HIP are used as-is. |
| `comment` | `str` | required | What this audio is. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `envelope_points` | `int` | `ENVELOPE_POINTS` | Number of envelope points. Default 64 |
| `set_audio_flag` | `bool` | `False` | If True, makes this CHOP the scene's audio source. |
