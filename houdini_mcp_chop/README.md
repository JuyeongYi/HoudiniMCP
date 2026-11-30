# houdini_mcp_chop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_chop.json` |
| requires | `houdini_mcp` |
| Tools | 12 |
| Modules (`TOOL_MODULES`) | `build`, `data`, `transfer`, `files`, `bake` |

## Overview

CHOP channel analysis, filtering, transfer (CHOP <-> parameters) and channel/audio files. Channels come back as analysis results (stats, spikes, loops), not raw sample lists. KineFX animation is in the rig package.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`channel-analysis`](python3.13libs/houdini_mcp_chop/skills/channel-analysis/SKILL.md) | Analyse, filter, transfer and bake animation channels in Houdini with the chop package tools - channel statistics (including loop and spike detection), filters with before/after comparison, CHOP to keyframes, channel files and audio waveforms. Use when checking whether an animation loops, finding pops or jitter, smoothing motion, baking expressions or CHOPs to keys, or driving animation from audio. Not for KineFX skeleton animation (MotionClip, retargeting, character FBX) - that is the kinefx-apex-rigging skill (rig package). |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`apply_chop_filter`](#apply_chop_filter) | `build` | Add a filter CHOP after a CHOP and return before/after channel statistics. | ✓ |
| [`list_channels`](#list_channels) | `data` | List a CHOP's channels: name, sample count and value range, one line each. |  |
| [`channel_stats`](#channel_stats) | `data` | Full analysis of channels; the core tool of this pack. |  |
| [`channel_samples`](#channel_samples) | `data` | Read the actual values of one channel, over a narrowed or thinned range. |  |
| [`export_to_keyframes`](#export_to_keyframes) | `transfer` | Bake CHOP channels into parameter keyframes and verify the values match. | ✓ |
| [`import_from_parms`](#import_from_parms) | `transfer` | Import animated parameters into a Channel CHOP. | ✓ |
| [`set_chop_export`](#set_chop_export) | `transfer` | Turn a CHOP's export flag on or off; it drives parameters live. | ✓ |
| [`export_channels`](#export_channels) | `files` | Write a CHOP's output channels to a clip file (not parameter keyframes); channel names are kept. | ✓ |
| [`import_channels`](#import_channels) | `files` | Read a channel file into a File CHOP and report what actually came in. | ✓ |
| [`export_parm_channels`](#export_parm_channels) | `files` | Write parameter keyframes (animation) to `.chan` / `.bchan` (not a CHOP node's output) for other DCCs. |  |
| [`import_parm_channels`](#import_parm_channels) | `files` | Read a `.chan` / `.bchan` file into parameter keyframes (no CHOP node is created). | ✓ |
| [`bake_channels`](#bake_channels) | `bake` | Bake expressions on parameters into keyframes (no CHOP node is created) and verify the values are preserved. | ✓ |

## Details by module

### `build`

Apply filters after a CHOP, with before/after channel statistics.

#### apply_chop_filter

```python
apply_chop_filter(path: str, filter: str, comment: str, name: str | None = None, strength: float | None = None, parms: dict[str, Any] | None = None)
```

Add a filter CHOP after a CHOP and return before/after channel statistics.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP to filter. |
| `filter` | `str` | required | One of lag, smooth, limit, shift, resample, spring, jiggle. |
| `comment` | `str` | required | Why this filter is added. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `strength` | `float \| None` | `None` | The filter's main parameter (see the table above). Defaults to the node default. Passing it for a filter without one (limit) raises an error; use parms instead. |
| `parms` | `dict[str, Any] \| None` | `None` | Override detailed parameters directly, e.g. {"min": 0, "max": 1}. |

### `data`

Read channels as analysis results (list, stats, samples), not raw value lists.

#### list_channels

```python
list_channels(path: str, output_index: int = 0)
```

List a CHOP's channels: name, sample count and value range, one line each.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `output_index` | `int` | `0` | Output number for CHOPs with several outputs. |

#### channel_stats

```python
channel_stats(path: str, channels: Sequence[str] | None = None, output_index: int = 0, sections: Sequence[ChannelSection] | None = None, spike_threshold: float = c.SPIKE_THRESHOLD, still_tolerance: float | None = None, loop_tolerance: float = c.LOOP_TOLERANCE, sparkline_points: int = c.SPARKLINE_POINTS)
```

Full analysis of channels; the core tool of this pack.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `channels` | `Sequence[str] \| None` | `None` | Channel names to inspect. Defaults to all. |
| `output_index` | `int` | `0` | Output number for CHOPs with several outputs. |
| `sections` | `Sequence[ChannelSection] \| None` | `None` | Analysis items to return, any of stats/spikes/still/loop/sparkline. Defaults to all. |
| `spike_threshold` | `float` | `c.SPIKE_THRESHOLD` | Spike detection threshold; lower is more sensitive. Default 6.0. |
| `still_tolerance` | `float \| None` | `None` | Change treated as still. Defaults to 0.01% of the value range. |
| `loop_tolerance` | `float` | `c.LOOP_TOLERANCE` | Loop tolerance as a ratio of the value range. Default 0.01. |
| `sparkline_points` | `int` | `c.SPARKLINE_POINTS` | Number of sparkline points. Default 48. |

#### channel_samples

```python
channel_samples(path: str, channel: str, start_frame: float | None = None, end_frame: float | None = None, max_points: int = MAX_SAMPLE_POINTS, output_index: int = 0)
```

Read the actual values of one channel, over a narrowed or thinned range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `channel` | `str` | required | Channel name; list_channels shows them. |
| `start_frame` | `float \| None` | `None` | First frame of the range. Defaults to the channel start. |
| `end_frame` | `float \| None` | `None` | Last frame (inclusive). Defaults to the channel end. |
| `max_points` | `int` | `MAX_SAMPLE_POINTS` | Maximum number of values returned; more are thinned evenly. |
| `output_index` | `int` | `0` | Output number for CHOPs with several outputs. |

### `transfer`

Move data between CHOPs and parameters: bake to keyframes, export flag, import from parameters.

#### export_to_keyframes

```python
export_to_keyframes(path: str, targets: dict[str, str] | None = None, channels: Sequence[str] | None = None, interpolation: str = 'linear', output_index: int = 0)
```

Bake CHOP channels into parameter keyframes and verify the values match.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `targets` | `dict[str, str] \| None` | `None` | Channel name -> parameter path, e.g. {"shake": "/obj/cam/tx"}. |
| `channels` | `Sequence[str] \| None` | `None` | Channels to bake. Defaults to all (or the keys of targets). |
| `interpolation` | `str` | `'linear'` | constant, linear, cubic, bezier or ease. Default linear. |
| `output_index` | `int` | `0` | Output number for CHOPs with several outputs. |

#### import_from_parms

```python
import_from_parms(parent: str, parms: Sequence[str], comment: str, name: str | None = None)
```

Import animated parameters into a Channel CHOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path, as returned by create_node(node_type="chopnet"). |
| `parms` | `Sequence[str]` | required | Parameter paths to import, e.g. ["/obj/cam/tx", "/obj/cam/ty"]. |
| `comment` | `str` | required | What is being imported. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |

#### set_chop_export

```python
set_chop_export(path: str, enable: bool = True)
```

Turn a CHOP's export flag on or off; it drives parameters live.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `enable` | `bool` | `True` | True turns the flag on, False turns it off. |

### `files`

Read and write channels as Houdini-format files (.clip/.bclip, .chan/.bchan) and analyze audio files (.wav/.aif/.aiff).

#### export_channels

```python
export_channels(path: str, file_path: str, start_frame: float | None = None, end_frame: float | None = None, step: float = 1.0)
```

Write a CHOP's output channels to a clip file (not parameter keyframes); channel names are kept.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | CHOP path. |
| `file_path` | `str` | required | Output file path (.clip / .bclip / .bclip.sc). Variables such as $HIP are kept as written. |
| `start_frame` | `float \| None` | `None` | First frame recorded on the ROP. If omitted, only the current frame is cooked. |
| `end_frame` | `float \| None` | `None` | Last frame (inclusive). Defaults to start_frame. |
| `step` | `float` | `1.0` | Frame step for the range. Default 1. |

#### import_channels

```python
import_channels(parent: str, file_path: str, comment: str, name: str | None = None, envelope_points: int = ENVELOPE_POINTS, set_audio_flag: bool = False)
```

Read a channel file into a File CHOP and report what actually came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | CHOP network path. |
| `file_path` | `str` | required | File to read. Variables such as $HIP are kept as written on the File CHOP. |
| `comment` | `str` | required | What this channel data is. Write it in English. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `envelope_points` | `int` | `ENVELOPE_POINTS` | Number of audio envelope points (ignored for non-audio). Default 64. |
| `set_audio_flag` | `bool` | `False` | If True, mark this CHOP as the scene's audio source. Raises an error unless the file is audio (.wav/.aif/.aiff). |

#### export_parm_channels

```python
export_parm_channels(parms: Sequence[str], file_path: str, start_frame: float | None = None, end_frame: float | None = None)
```

Write parameter keyframes (animation) to `.chan` / `.bchan` (not a CHOP node's output) for other DCCs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths to export, e.g. ["/obj/cam/tx", "/obj/cam/ty"]. |
| `file_path` | `str` | required | Output file (.chan or .bchan). Variables such as $HIP are kept as written. |
| `start_frame` | `float \| None` | `None` | First frame. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | Last frame (inclusive). Defaults to the scene's global end. |

#### import_parm_channels

```python
import_parm_channels(parms: Sequence[str], file_path: str, start_frame: float | None = None, end_frame: float | None = None)
```

Read a `.chan` / `.bchan` file into parameter keyframes (no CHOP node is created).

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths to receive the data, in column order. |
| `file_path` | `str` | required | File to read (.chan or .bchan). Variables such as $HIP are kept as written. |
| `start_frame` | `float \| None` | `None` | First frame to load. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | Last frame (inclusive). Defaults to the scene's global end. |

### `bake`

Bake parameter expressions into keyframes and verify the baked values match the original.

#### bake_channels

```python
bake_channels(parms: Sequence[str], start_frame: float | None = None, end_frame: float | None = None, step: float = 1.0, interpolation: str = 'linear', keep_expression: bool = False)
```

Bake expressions on parameters into keyframes (no CHOP node is created) and verify the values are preserved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parms` | `Sequence[str]` | required | Parameter paths to bake, e.g. ["/obj/cam/tx", "/obj/cam/rz"]. |
| `start_frame` | `float \| None` | `None` | First frame. Defaults to the scene's global start. |
| `end_frame` | `float \| None` | `None` | Last frame (inclusive). Defaults to the scene's global end. |
| `step` | `float` | `1.0` | Key spacing in frames. 1 = every frame. |
| `interpolation` | `str` | `'linear'` | constant, linear, cubic, bezier or ease. Default linear. |
| `keep_expression` | `bool` | `False` | If True, add keys without deleting the expression. Usually False. |
