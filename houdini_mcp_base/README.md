# houdini_mcp_base

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_base.json` |
| requires | `houdini_mcp` |
| Tools | 110 |
| Modules (`TOOL_MODULES`) | `info`, `edit`, `annotate`, `build`, `parms`, `parmedit`, `presets`, `transform`, `context`, `explain`, `analyze`, `geometry`, `geostats`, `volumes`, `measure`, `cache`, `rop`, `jobs`, `viewport`, `video`, `visualize`, `nodetypes`, `scene`, `deps`, `takes`, `diagnose`, `anim`, `history`, `execute` |

## Overview

Foundation tools used in every context: scene and node inspection, node creation and wiring, parameters, errors, geometry stats, viewport, ROPs and scripting.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`scene-debugging`](python3.13libs/houdini_mcp_base/skills/scene-debugging/SKILL.md) | Find out why a Houdini scene is wrong, slow or broken using the base inspection tools - errors, cook order, expensive nodes, references in both directions, geometry over time, background jobs, snapshots and diffs. Use when a node errors or warns, output is empty or unexpected, cooking is slow, files are missing, a background render/cache did not finish, or you need to know what changed. |
| [`visual-review`](python3.13libs/houdini_mcp_base/skills/visual-review/SKILL.md) | Check Houdini results visually - viewport snapshots, multi-frame sheets, free-orbit views, display overlays (point numbers, normals, backfaces), deliverable videos rendered through an OpenGL ROP, and A/B comparison videos. Use after building or changing geometry, simulations or materials, when the user asks to see a result, or to compare before/after versions of a fix. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`scene_info`](#scene_info) | `info` | Current scene file, save state, FPS, frame range, Houdini version and license. Call at the start of a task. |  |
| [`list_children`](#list_children) | `info` | List the child nodes of a network with their comments. |  |
| [`node_info`](#node_info) | `info` | One node's type, parent, child count, flags, connections and input/output ports. |  |
| [`find_nodes`](#find_nodes) | `info` | Find nodes by name pattern and/or node type, with their comments. |  |
| [`network_graph`](#network_graph) | `info` | Nodes and connections of a network in one call, optionally with indirect references. |  |
| [`create_node`](#create_node) | `edit` | Create a node in a network, optionally setting parameters, wiring inputs and reporting the result in one call. | ✓ |
| [`set_comment`](#set_comment) | `edit` | Change a node's comment. Update it whenever the node's role changes. | ✓ |
| [`delete_node`](#delete_node) | `edit` | Delete a node. | ✓ |
| [`rename_node`](#rename_node) | `edit` | Rename a node. Pick a name that shows its role; defaults like box1, geo2 make the graph unreadable. | ✓ |
| [`set_parms`](#set_parms) | `edit` | Set node parameters and return the values actually applied. One node, or many in one call. | ✓ |
| [`connect_nodes`](#connect_nodes) | `edit` | Connect source's output to target's input - one wire, or many in one call. Ports by index or **name**. | ✓ |
| [`disconnect_input`](#disconnect_input) | `edit` | Disconnect one input of a node, by index or name. | ✓ |
| [`set_flags`](#set_flags) | `edit` | Set node flags. Only the ones passed change. | ✓ |
| [`set_node_lock`](#set_node_lock) | `edit` | Freeze a node's cook result (hard/soft lock). Parameter locking is lock_parm; HDA locking is set_hda_editable (hda package). | ✓ |
| [`layout_children`](#layout_children) | `edit` | Auto-arrange the nodes in a network. Nodes created by tools overlap, so call this once after building. | ✓ |
| [`copy_node`](#copy_node) | `edit` | Duplicate a node, including its parameters and internal network. | ✓ |
| [`reorder_inputs`](#reorder_inputs) | `edit` | Reorder a node's inputs. Use it on nodes where input order affects the result, such as merge. | ✓ |
| [`get_selection`](#get_selection) | `edit` | Nodes the user currently has selected in the network view. |  |
| [`set_selection`](#set_selection) | `edit` | Change the network-view selection, by path list or by pattern/type. | ✓ |
| [`set_node_appearance`](#set_node_appearance) | `annotate` | Set a node's color, position and shape in the network view. | ✓ |
| [`set_network_box`](#set_network_box) | `annotate` | Wrap nodes in a titled network box, or change or remove an existing box. | ✓ |
| [`set_sticky_note`](#set_sticky_note) | `annotate` | Put a sticky note in a network, or change or remove an existing one. | ✓ |
| [`create_network`](#create_network) | `build` | Create several nodes with their parameters and wiring in one atomic call. | ✓ |
| [`list_parms`](#list_parms) | `parms` | List a node's parameters with name, label, type and current value, plus the node comment. |  |
| [`parm_info`](#parm_info) | `parms` | One parameter in detail: default, range, menu items and kind, help, ramp keys. |  |
| [`add_spare_parm`](#add_spare_parm) | `parmedit` | Add a spare parameter to a node. | ✓ |
| [`remove_spare_parm`](#remove_spare_parm) | `parmedit` | Remove a spare parameter. Only spare parameters can be removed, not the node's built-in ones. | ✓ |
| [`link_parms`](#link_parms) | `parmedit` | Set an expression so the target parameter follows the source parameter. | ✓ |
| [`lock_parm`](#lock_parm) | `parmedit` | Lock or unlock parameters. | ✓ |
| [`revert_parm`](#revert_parm) | `parmedit` | Revert parameters to their defaults, returning the previous values. | ✓ |
| [`press_button`](#press_button) | `parmedit` | Press a button parameter and return the node's errors and warnings afterwards. | ✓ |
| [`set_ramp`](#set_ramp) | `parmedit` | Set a whole ramp parameter from a key list and return the resulting ramp in the same shape. | ✓ |
| [`list_node_presets`](#list_node_presets) | `presets` | Names of the parameter presets belonging to a node type, shipped and user-saved. |  |
| [`apply_node_preset`](#apply_node_preset) | `presets` | Apply a parameter preset to a node and return the parameters it changed. | ✓ |
| [`get_transform`](#get_transform) | `transform` | Read a node's transform in all four spaces. |  |
| [`set_transform`](#set_transform) | `transform` | Set an OBJ node's transform (t/r/s parameters). Only the values you pass change. | ✓ |
| [`set_pivot`](#set_pivot) | `transform` | Set the pivot for rotation and scale. | ✓ |
| [`parent_node`](#parent_node) | `transform` | Attach an OBJ node to another OBJ node. When the parent moves, the child follows. | ✓ |
| [`unparent_node`](#unparent_node) | `transform` | Detach an OBJ node from its parent. | ✓ |
| [`node_references`](#node_references) | `context` | Show a node's dependencies: what it uses (uses) and what uses it (used_by). |  |
| [`explain_node`](#explain_node) | `explain` | Explain one node comprehensively. Call this first when you need to understand a node. |  |
| [`network_overview`](#network_overview) | `analyze` | Get an overview of a network at a glance. Call it when first looking at a scene. |  |
| [`cook_chain`](#cook_chain) | `analyze` | Show what cooks, and in what order, to produce this node. |  |
| [`find_expensive_nodes`](#find_expensive_nodes) | `analyze` | Find which nodes take the most time, using **measured values**. |  |
| [`scene_snapshot`](#scene_snapshot) | `analyze` | Capture the current state. Later, `diff_scene` shows what changed. |  |
| [`diff_scene`](#diff_scene) | `analyze` | Compare a snapshot with the current scene (or another snapshot) to see what changed. |  |
| [`geometry_stats`](#geometry_stats) | `geometry` | Point, primitive and vertex counts, per-primitive-type counts, and bounding box. |  |
| [`list_attributes`](#list_attributes) | `geometry` | List the geometry's attributes by class (point/prim/vertex/detail) with type, size and type info. |  |
| [`list_groups`](#list_groups) | `geometry` | List the geometry's groups by class (point/prim/vertex/edge) with member counts. |  |
| [`attribute_values`](#attribute_values) | `geometry` | Read a few attribute values. Point positions: name="P". |  |
| [`attrib_stats`](#attrib_stats) | `geostats` | Distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count. |  |
| [`group_members`](#group_members) | `geostats` | List a group's members. Consecutive indices are folded into ranges like "12-340". |  |
| [`prim_intrinsics`](#prim_intrinsics) | `geostats` | Read a primitive's intrinsics: area, volume, packed-geometry transform and the like. |  |
| [`geometry_over_time`](#geometry_over_time) | `geostats` | Track element counts, bounding box, attribute ranges and NaNs across several frames at once. |  |
| [`sample_volume`](#sample_volume) | `volumes` | Read volume fields at given positions, with a chosen sampling method. |  |
| [`compare_volumes`](#compare_volumes) | `volumes` | Show how one volume field is distributed over the value bands of another field. |  |
| [`measure_geometry`](#measure_geometry) | `measure` | Compute your own measurement over a node's geometry with a VEX snippet; nothing in the scene changes. |  |
| [`write_cache`](#write_cache) | `cache` | Bake geometry to a disk cache (File Cache SOP) and verify that the files were written. | ✓ |
| [`list_caches`](#list_caches) | `cache` | Find every cache node in the scene. |  |
| [`cache_status`](#cache_status) | `cache` | Check whether a cache exists and whether it is stale. |  |
| [`clear_cache`](#clear_cache) | `cache` | Clear caches. Memory and disk are handled separately. |  |
| [`run_rop`](#run_rop) | `rop` | Run any ROP and open the resulting files to verify them: caches, renders, exports. | ✓ |
| [`job_status`](#job_status) | `jobs` | Status of background jobs (ROP, cache, render, sim, TOP cook): finished or not, percent done, output files present. |  |
| [`cancel_job`](#cancel_job) | `jobs` | Cancel a background job, whichever pack started it: ROP, cache, render (start_render), TOP cook. |  |
| [`viewport_snapshot`](#viewport_snapshot) | `viewport` | Capture the current viewport and return it as an image. |  |
| [`viewport_sequence`](#viewport_sequence) | `viewport` | Capture several frames into one contact-sheet image, to see what happens over time. |  |
| [`frame_node`](#frame_node) | `viewport` | Frame the viewport on a node's geometry, or on the whole scene when path is empty. |  |
| [`viewport_info`](#viewport_info) | `viewport` | Current viewport name, size, camera state and view (target, distance, azimuth, elevation). |  |
| [`set_viewport_camera`](#set_viewport_camera) | `viewport` | Look through a camera in the viewport, to check what a render will actually contain. |  |
| [`set_viewport_direction`](#set_viewport_direction) | `viewport` | Switch the viewport to a fixed direction (top/front/...) or the persp or uv view. For free angles use set_view. |  |
| [`set_viewport_display`](#set_viewport_display) | `viewport` | Set how the viewport draws geometry: shading, numbers, normals and backfaces. |  |
| [`set_view`](#set_view) | `viewport` | Set the free view by angles, distance and target. Creates no camera node. |  |
| [`set_viewport_renderer`](#set_viewport_renderer) | `viewport` | Switch the viewport's Hydra renderer. Omit name to list the available ones. |  |
| [`list_panes`](#list_panes) | `viewport` | List the open pane tabs, to see what the user is looking at. |  |
| [`set_current_network`](#set_current_network) | `viewport` | Change which network the network editors show. |  |
| [`make_video`](#make_video) | `video` | Encode a camera OpenGL render or an image sequence into one video, then re-read it to verify. |  |
| [`compare_videos`](#compare_videos) | `video` | Encode an A/B comparison video with two sources side by side (or stacked), then re-read it to verify. |  |
| [`visualize_attribute`](#visualize_attribute) | `visualize` | Show an attribute as colour in the viewport. | ✓ |
| [`list_visualizers`](#list_visualizers) | `visualize` | List the scene-wide visualizers. |  |
| [`set_visualizer_active`](#set_visualizer_active) | `visualize` | Turn a visualizer on or off. | ✓ |
| [`remove_visualizer`](#remove_visualizer) | `visualize` | Delete a visualizer. | ✓ |
| [`list_node_types`](#list_node_types) | `nodetypes` | Find node types available in a category. Call it first when you do not know which node to use. |  |
| [`node_type_info`](#node_type_info) | `nodetypes` | Parameters, inputs/outputs and help of a node type, before creating any node. |  |
| [`save_scene`](#save_scene) | `scene` | Save the scene. |  |
| [`load_scene`](#load_scene) | `scene` | Open a scene file. |  |
| [`new_scene`](#new_scene) | `scene` | Clear the scene and start a new one. |  |
| [`set_frame_range`](#set_frame_range) | `scene` | Set the playbar frame range. |  |
| [`list_dependencies`](#list_dependencies) | `deps` | List every external file the scene references and check that it exists. Can also judge portability. |  |
| [`collect_dependencies`](#collect_dependencies) | `deps` | Gather the files the scene uses into one directory, optionally repointing the scene at it. | ✓ |
| [`remap_paths`](#remap_paths) | `deps` | Replace part of file reference paths. Use it when moving a scene to another machine. | ✓ |
| [`list_takes`](#list_takes) | `takes` | List the scene's takes and which one is current. With name, show the parameters that take includes. |  |
| [`create_take`](#create_take) | `takes` | Create a take. | ✓ |
| [`set_current_take`](#set_current_take) | `takes` | Switch the current take. | ✓ |
| [`delete_take`](#delete_take) | `takes` | Delete a take. Parameter values that existed only in that take are lost. | ✓ |
| [`take_include`](#take_include) | `takes` | Choose which parameters vary independently in this take. | ✓ |
| [`node_errors`](#node_errors) | `diagnose` | Read one node's errors and warnings without cooking it - the lightest check. |  |
| [`find_error_nodes`](#find_error_nodes) | `diagnose` | Find nodes with errors or warnings under a root. Call it first when the scene is wrong and you do not know where. |  |
| [`cook_node`](#cook_node) | `diagnose` | Cook a node to check that it actually computes. With cook=False it only reads the cook state. |  |
| [`delete_unused`](#delete_unused) | `diagnose` | Find nodes that do not contribute to the result and, with dry_run=False, delete them. By default it only lists them. | ✓ |
| [`get_expression`](#get_expression) | `anim` | Read the expression set on a parameter. |  |
| [`set_expression`](#set_expression) | `anim` | Set an expression on a parameter. | ✓ |
| [`clear_expression`](#clear_expression) | `anim` | Remove a parameter's expression and keyframes and turn it back into a plain value. **Keyframe animation is deleted too.** | ✓ |
| [`set_keyframes`](#set_keyframes) | `anim` | Set many keyframes at once. Several parameters and frames form one undo step. | ✓ |
| [`get_keyframes`](#get_keyframes) | `anim` | List a parameter's keyframes. |  |
| [`delete_keyframes`](#delete_keyframes) | `anim` | Delete keyframes. With a range, only that range. | ✓ |
| [`list_animated_parms`](#list_animated_parms) | `anim` | Find parameters on a node that have keyframes or expressions. |  |
| [`undo`](#undo) | `history` | Undo the most recent scene change(s), newest first. One tool call is one undo step. |  |
| [`redo`](#redo) | `history` | Redo change(s) that were just undone, in the order they were originally made. |  |
| [`set_update_mode`](#set_update_mode) | `history` | Read or set Houdini's cook update mode (Auto Update / On Mouse Up / Manual). |  |
| [`run_python`](#run_python) | `execute` | Run Python inside Houdini. Use only when no dedicated tool can do the job. | ✓ |

## Details by module

### `info`

Read-only tools for scene and node-graph information.

#### scene_info

```python
scene_info()
```

Current scene file, save state, FPS, frame range, Houdini version and license. Call at the start of a task.

#### list_children

```python
list_children(path: str = '/obj')
```

List the child nodes of a network with their comments.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Parent node path. Default /obj. |

#### node_info

```python
node_info(path: str, include_parameters: bool = False)
```

One node's type, parent, child count, flags, connections and input/output ports.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path, e.g. /obj/geo1, /mat/wall_stone/mtlxstandard_surface. |
| `include_parameters` | `bool` | `False` | If True, also return the parameter name list. Default False because some nodes have hundreds. |

#### find_nodes

```python
find_nodes(pattern: str, root: str = '/obj', node_type: str | None = None)
```

Find nodes by name pattern and/or node type, with their comments.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | required | Name pattern, e.g. "*geo*", "**/*box*", "**" for everything below root. |
| `root` | `str` | `'/obj'` | Network path to start from. Networks outside /obj (/out, /stage, /mat) work too. |
| `node_type` | `str \| None` | `None` | Type name pattern (case-sensitive wildcards), e.g. "attribwrangle", "*wrangle*", "copytopoints*". Namespaced/versioned names such as "copytopoints::2.0" are matched as written. |

#### network_graph

```python
network_graph(path: str = '/obj', depth: int = 1, include_references: bool = False)
```

Nodes and connections of a network in one call, optionally with indirect references.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Network path, e.g. /obj/geo1, /mat/wall_stone. |
| `depth` | `int` | `1` | How many sub-network levels to descend. 1 = direct children only. |
| `include_references` | `bool` | `False` | If True, also put indirect references (Object Merge, parameter expressions) in edges. Scans every parameter, so it is slow on large networks. |

### `edit`

Create, modify and wire nodes in any network type (OBJ/SOP/DOP/COP/LOP...).

#### create_node

```python
create_node(parent: str, node_type: str, comment: str, name: str | None = None, parms: dict[str, ParmValue] | None = None, inputs: list[str | None] | None = None, report: bool = False, display: bool = False)
```

Create a node in a network, optionally setting parameters, wiring inputs and reporting the result in one call.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network path, e.g. /obj, /obj/geo1. |
| `node_type` | `str` | required | Node type name, e.g. geo, box, merge, copytopoints. |
| `comment` | `str` | required | Why this node exists. Required. Stored in the scene and read by other tools, so write English. E.g. "Wall body, 20 x 4 x 1.2". |
| `name` | `str \| None` | `None` | Node name, English, revealing its role. If omitted Houdini picks one. |
| `parms` | `dict[str, ParmValue] \| None` | `None` | Parameters to set immediately. Vectors may be given as a whole list; menus accept token, label or index. E.g. {"size": [2, 1, 2], "ty": 1.5, "type": "poly"}. |
| `inputs` | `list[str \| None] \| None` | `None` | Node paths to wire into the inputs, in input order; null to leave a slot empty. E.g. ["/obj/geo1/wall_body", null, "/obj/geo1/points"]. |
| `report` | `bool` | `False` | If True, cook and return point/prim counts before (input) and after (result), bounding box and errors. For a CHOP node returns a channel summary instead (name, sample count, first/last, min/max, std). |
| `display` | `bool` | `False` | If True, move the display and render flags to this node (nodes that have them, e.g. SOPs). |

#### set_comment

```python
set_comment(path: str, comment: str)
```

Change a node's comment. Update it whenever the node's role changes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `comment` | `str` | required | New comment. Stored in the scene, so write English. |

#### delete_node

```python
delete_node(path: str)
```

Delete a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to delete. |

#### rename_node

```python
rename_node(path: str, name: str)
```

Rename a node. Pick a name that shows its role; defaults like box1, geo2 make the graph unreadable.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | New name, English, revealing its role. |

#### set_parms

```python
set_parms(path: str | None = None, parms: dict[str, ParmValue] | None = None, run_callbacks: bool = False, batch: dict[str, dict[str, ParmValue]] | None = None)
```

Set node parameters and return the values actually applied. One node, or many in one call.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Node path. Use together with parms, or leave both out and pass batch. |
| `parms` | `dict[str, ParmValue] \| None` | `None` | Name/value pairs. E.g. {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"}. |
| `run_callbacks` | `bool` | `False` | Also run each parameter's callback script, as editing it in the UI does. Setting a value by script does not trigger callbacks, so turn this on for HDAs whose parameters rebuild something in a callback (a menu that fills other parameters, a preset selector). Callbacks that ran are listed in `callbacks`. |
| `batch` | `dict[str, dict[str, ParmValue]] \| None` | `None` | Several nodes at once, node path -> name/value pairs. E.g. {"/obj/geo1/wall": {"sizex": 4}, "/obj/geo1/lift": {"ty": 1.5}}. Max 64 nodes. |

#### connect_nodes

```python
connect_nodes(source: str | None = None, target: str | None = None, input_index: Port = 0, output_index: Port = 0, connections: list[dict[str, Any]] | None = None)
```

Connect source's output to target's input - one wire, or many in one call. Ports by index or **name**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str \| None` | `None` | Path of the node providing the output. Leave out when passing connections. |
| `target` | `str \| None` | `None` | Path of the node receiving the input. |
| `input_index` | `Port` | `0` | Input of target: 0-based index or input name (labels accepted). E.g. 1, "base_color", "input2". |
| `output_index` | `Port` | `0` | Output of source: index or name. MaterialX nodes usually use "out". |
| `connections` | `list[dict[str, Any]] \| None` | `None` | Several wires, each {"source", "target", "input_index", "output_index"} (the two indices default to 0). E.g. [{"source": "/obj/geo1/a", "target": "/obj/geo1/merge1", "input_index": 0}, {"source": "/obj/geo1/b", "target": "/obj/geo1/merge1", "input_index": 1}]. Max 64. |

#### disconnect_input

```python
disconnect_input(path: str, input_index: Port = 0)
```

Disconnect one input of a node, by index or name.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `input_index` | `Port` | `0` | Input to disconnect: 0-based index or input name. E.g. 1, "base_color". |

#### set_flags

```python
set_flags(path: str, display: bool | None = None, render: bool | None = None, bypass: bool | None = None, template: bool | None = None)
```

Set node flags. Only the ones passed change.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `display` | `bool \| None` | `None` | Viewport display flag. |
| `render` | `bool \| None` | `None` | Render flag. |
| `bypass` | `bool \| None` | `None` | Bypass flag. |
| `template` | `bool \| None` | `None` | Template (grey reference display) flag. |

#### set_node_lock

```python
set_node_lock(path: str, hard: bool | None = None, soft: bool | None = None)
```

Freeze a node's cook result (hard/soft lock). Parameter locking is lock_parm; HDA locking is set_hda_editable (hda package).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Locks are usually supported on SOPs. |
| `hard` | `bool \| None` | `None` | Set or clear the hard lock. |
| `soft` | `bool \| None` | `None` | Set or clear the soft lock. |

#### layout_children

```python
layout_children(path: str)
```

Auto-arrange the nodes in a network. Nodes created by tools overlap, so call this once after building.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Network path. |

#### copy_node

```python
copy_node(path: str, parent: str | None = None, name: str | None = None)
```

Duplicate a node, including its parameters and internal network.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to copy. |
| `parent` | `str \| None` | `None` | Network to paste into. Default: the original's parent. |
| `name` | `str \| None` | `None` | New name, English, revealing its role. If omitted Houdini picks one. |

#### reorder_inputs

```python
reorder_inputs(path: str, order: list[int])
```

Reorder a node's inputs. Use it on nodes where input order affects the result, such as merge.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `order` | `list[int]` | required | New order: current input indices in the desired sequence. |

#### get_selection

```python
get_selection()
```

Nodes the user currently has selected in the network view.

#### set_selection

```python
set_selection(paths: list[str] | None = None, pattern: str | None = None, root: str = '/obj', node_type: str | None = None, clear_existing: bool = True)
```

Change the network-view selection, by path list or by pattern/type.

| Argument | Type | Default | Description |
|---|---|---|---|
| `paths` | `list[str] \| None` | `None` | Node paths to select. An empty list selects nothing new (clears the selection). |
| `pattern` | `str \| None` | `None` | Node name pattern. `*` matches one level, `**` recurses. E.g. "*wall*", "**/*merlon*". |
| `root` | `str` | `'/obj'` | Network path where the pattern search starts. |
| `node_type` | `str \| None` | `None` | Further filter the pattern matches by type; version suffixes are ignored. E.g. box, copytopoints. |
| `clear_existing` | `bool` | `True` | Clear the existing selection before selecting. |

### `annotate`

Make a network readable for people: node color, shape and position, network boxes and sticky notes.

#### set_node_appearance

```python
set_node_appearance(path: str, color: list[float] | None = None, position: list[float] | None = None, shape: str | None = None)
```

Set a node's color, position and shape in the network view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `color` | `list[float] \| None` | `None` | Three RGB values in 0-1. E.g. [0.9, 0.3, 0.3]. |
| `position` | `list[float] \| None` | `None` | Two network-view coordinates. E.g. [3.0, -2.0]. |
| `shape` | `str \| None` | `None` | Node shape name. E.g. circle, oval, rect, bulge, cloud. |

#### set_network_box

```python
set_network_box(parent: str, title: str | None = None, items: list[str] | None = None, name: str | None = None, color: list[float] | None = None, minimized: bool | None = None, remove: bool = False)
```

Wrap nodes in a titled network box, or change or remove an existing box.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | The network the box is in, e.g. /obj/geo1. |
| `title` | `str \| None` | `None` | Box title in English, e.g. "Wall body". Required when creating. |
| `items` | `list[str] \| None` | `None` | Nodes (names in parent, or paths), sticky notes or other boxes (names) to put in the box. |
| `name` | `str \| None` | `None` | An existing box's name from network_graph, e.g. __netbox1. Omit to create a box. |
| `color` | `list[float] \| None` | `None` | Three RGB values in 0-1, e.g. [0.3, 0.4, 0.6]. |
| `minimized` | `bool \| None` | `None` | True collapses the box to its title bar, False opens it. |
| `remove` | `bool` | `False` | Delete the box given by name. Its contents stay. |

#### set_sticky_note

```python
set_sticky_note(parent: str, text: str | None = None, name: str | None = None, near: str | None = None, color: list[float] | None = None, remove: bool = False)
```

Put a sticky note in a network, or change or remove an existing one.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | The network the note is in, e.g. /obj/geo1. |
| `text` | `str \| None` | `None` | Note text in English. Required when creating. Line breaks are kept. |
| `name` | `str \| None` | `None` | An existing note's name from network_graph, e.g. __stickynote1. Omit to create a note. |
| `near` | `str \| None` | `None` | Node (name in parent, or path), sticky note or network box to put the note beside. |
| `color` | `list[float] \| None` | `None` | Background as three RGB values in 0-1. Default: Houdini's yellow. |
| `remove` | `bool` | `False` | Delete the note given by name. |

### `build`

Build several nodes, their parameters and their wiring in one atomic call.

#### create_network

```python
create_network(parent: str, nodes: list[dict[str, Any]], dry_run: bool = False, layout: bool = True, report: bool = False, box: str | None = None)
```

Create several nodes with their parameters and wiring in one atomic call.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network path, e.g. /obj/castle. |
| `nodes` | `list[dict[str, Any]]` | required | Node entries as described above. Max 64. |
| `dry_run` | `bool` | `False` | Build, validate, then remove everything. Returns what would be created, or the same error a real call would raise. The scene is left unchanged. |
| `layout` | `bool` | `True` | Arrange the new nodes after wiring. |
| `report` | `bool` | `False` | Cook the end nodes of this call (those nothing else in the call reads) and return their point/prim counts and errors. |
| `box` | `str \| None` | `None` | Title of a network box drawn around the created nodes, so a person reading the graph sees the group's purpose, e.g. "Wall body with crenellations". English. |

### `parms`

Inspect node parameters: names, current values, types, menus, ramps.

#### list_parms

```python
list_parms(path: str, pattern: str = '*', changed_only: bool = False, names: list[str] | None = None, spare_only: bool = False, search: str | None = None, detailed: bool = False)
```

List a node's parameters with name, label, type and current value, plus the node comment.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `pattern` | `str` | `'*'` | Name wildcard, case-insensitive. Several patterns separated by spaces match if any matches (OR). E.g. "size*", "t?", "*color* *pattern*". |
| `changed_only` | `bool` | `False` | If True, only parameters that differ from their default. |
| `names` | `list[str] \| None` | `None` | Parameter names to read. If given, pattern is ignored. Vector names (t) work. |
| `spare_only` | `bool` | `False` | If True, only spare parameters. |
| `search` | `str \| None` | `None` | Words to find in name, label, folder and tooltip; several separated by spaces (OR). E.g. "velocity", "sub step". |
| `detailed` | `bool` | `False` | If True, also return each parameter's default, range, menu and help. |

#### parm_info

```python
parm_info(path: str, name: str)
```

One parameter in detail: default, range, menu items and kind, help, ramp keys.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name; for a vector, a component name. E.g. sizex, type. |

### `parmedit`

Modify parameters themselves rather than values: spare parms, links, locks, revert, buttons, ramps.

#### add_spare_parm

```python
add_spare_parm(path: str, kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator'], name: str, label: str, size: int = 1, default: Any = None, min_value: float | None = None, max_value: float | None = None, menu_items: list[str] | None = None, menu_labels: list[str] | None = None, string_type: Literal['regular', 'file', 'node', 'node_list'] = 'regular', help_text: str | None = None, folder: list[str] | None = None)
```

Add a spare parameter to a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `kind` | `Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']` | required | float / int / string / toggle / menu / button / ramp_float / ramp_color / separator. |
| `name` | `str` | required | Internal name, e.g. wall_height. |
| `label` | `str` | required | UI label, English. E.g. "Wall Height". |
| `size` | `int` | `1` | Component count. Only meaningful for float/int/string. |
| `default` | `Any` | `None` | Default value. For a vector pass a list or one value to fill all components. |
| `min_value` | `float \| None` | `None` | Slider minimum. |
| `max_value` | `float \| None` | `None` | Slider maximum. |
| `menu_items` | `list[str] \| None` | `None` | Values to choose from when kind is menu. |
| `menu_labels` | `list[str] \| None` | `None` | Display names for those values. |
| `string_type` | `Literal['regular', 'file', 'node', 'node_list']` | `'regular'` | For string kind: regular / file (file path) / node (node path) / node_list. |
| `help_text` | `str \| None` | `None` | Parameter tooltip, English. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in, e.g. ["Controls"]. Created if missing. |

#### remove_spare_parm

```python
remove_spare_parm(path: str, name: str)
```

Remove a spare parameter. Only spare parameters can be removed, not the node's built-in ones.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter to remove. For a vector give the tuple name. |

#### link_parms

```python
link_parms(source: str, source_parm: str, target: str, target_parm: str, relative: bool = True)
```

Set an expression so the target parameter follows the source parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | Path of the node providing the value. |
| `source_parm` | `str` | required | Parameter name on that node. |
| `target` | `str` | required | Path of the node receiving the value. |
| `target_parm` | `str` | required | Parameter name on that node. |
| `relative` | `bool` | `True` | If True, use a relative path. |

#### lock_parm

```python
lock_parm(path: str, names: list[str], locked: bool = True)
```

Lock or unlock parameters.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `names` | `list[str]` | required | Parameter names; for vectors use component names. E.g. ["tx", "ty"]. |
| `locked` | `bool` | `True` | True to lock, False to unlock. |

#### revert_parm

```python
revert_parm(path: str, names: list[str] | None = None)
```

Revert parameters to their defaults, returning the previous values.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `names` | `list[str] \| None` | `None` | Parameters to revert. If omitted, all non-default ones. |

#### press_button

```python
press_button(path: str, name: str)
```

Press a button parameter and return the node's errors and warnings afterwards.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Button parameter name, e.g. reload, execute. |

#### set_ramp

```python
set_ramp(path: str, name: str, keys: list[dict[str, Any]], default_interp: RampInterp = 'linear')
```

Set a whole ramp parameter from a key list and return the resulting ramp in the same shape.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Ramp parameter name, e.g. remap, ramp. |
| `keys` | `list[dict[str, Any]]` | required | Key list. E.g. [{"pos": 0, "value": 0}, {"pos": 1, "value": 1, "interp": "linear"}]. interp is one of constant / linear / catmull-rom / monotonecubic / bezier / bspline / hermite. |
| `default_interp` | `RampInterp` | `'linear'` | Interpolation for keys that have no interp. |

### `presets`

Find and apply node parameter presets, both shipped with Houdini and user-saved.

#### list_node_presets

```python
list_node_presets(path: str)
```

Names of the parameter presets belonging to a node type, shipped and user-saved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Presets belong to the type, so any node of that type works. |

#### apply_node_preset

```python
apply_node_preset(path: str, preset: str)
```

Apply a parameter preset to a node and return the parameters it changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `preset` | `str` | required | Preset name exactly as list_node_presets returned it, e.g. "LSystem Settings". |

### `transform`

OBJ node transforms and hierarchy: read/set transform and pivot, parent and unparent.

#### get_transform

```python
get_transform(path: str)
```

Read a node's transform in all four spaces.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. E.g. /obj/castle |

#### set_transform

```python
set_transform(path: str, translate: list[float] | None = None, rotate: list[float] | None = None, scale: list[float] | None = None, space: Literal['parm', 'world'] = 'parm')
```

Set an OBJ node's transform (t/r/s parameters). Only the values you pass change.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. |
| `translate` | `list[float] \| None` | `None` | Three position values. E.g. [0, 2, 0] |
| `rotate` | `list[float] \| None` | `None` | Three rotation values (degrees). E.g. [0, 45, 0] |
| `scale` | `list[float] \| None` | `None` | Three scale values. E.g. [1, 2, 1] |
| `space` | `Literal['parm', 'world']` | `'parm'` | parm (set the parameters as given) or world (back-compute parameters to reach the final position). |

#### set_pivot

```python
set_pivot(path: str, pivot: list[float] | None = None, pivot_rotate: list[float] | None = None)
```

Set the pivot for rotation and scale.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. |
| `pivot` | `list[float] \| None` | `None` | Three pivot values. E.g. [0, 0, -1] |
| `pivot_rotate` | `list[float] \| None` | `None` | Three values (degrees) for the pivot's reference rotation. |

#### parent_node

```python
parent_node(path: str, parent: str, keep_position: bool = True)
```

Attach an OBJ node to another OBJ node. When the parent moves, the child follows.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to become the child. |
| `parent` | `str` | required | Path of the node to become the parent. |
| `keep_position` | `bool` | `True` | Keep the visible position after parenting. |

#### unparent_node

```python
unparent_node(path: str, keep_position: bool = True)
```

Detach an OBJ node from its parent.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to detach. |
| `keep_position` | `bool` | `True` | Keep the visible position after detaching. |

### `context`

Read node dependencies: what a node uses and what uses it, including indirect references.

#### node_references

```python
node_references(path: str, direction: Direction = 'uses', root: str = '/', depth: int = 6)
```

Show a node's dependencies: what it uses (uses) and what uses it (used_by).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `direction` | `Direction` | `'uses'` | uses (what this node references) / used_by (what references this node) / both. |
| `root` | `str` | `'/'` | Scope to scan when looking for used_by. Default: the whole scene. |
| `depth` | `int` | `6` | How many levels to descend when looking for used_by. |

### `explain`

Explain one node in a single call: type, comment, changed parameters, connections, errors, cook and geometry.

#### explain_node

```python
explain_node(path: str, max_help_chars: int = MAX_HELP)
```

Explain one node comprehensively. Call this first when you need to understand a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path, e.g. /obj/castle/wall_body. |
| `max_help_chars` | `int` | `MAX_HELP` | Max characters of the type help summary. |

### `analyze`

Scan a whole network: overview, cook chain, expensive nodes, scene snapshots and diffs.

#### network_overview

```python
network_overview(path: str = '/obj', depth: int = 1)
```

Get an overview of a network at a glance. Call it when first looking at a scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Network path. E.g. /obj, /obj/castle |
| `depth` | `int` | `1` | How many levels of sub-networks to descend into. |

#### cook_chain

```python
cook_chain(path: str)
```

Show what cooks, and in what order, to produce this node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node whose result you care about. E.g. /obj/castle/OUT |

#### find_expensive_nodes

```python
find_expensive_nodes(root: str = '/', depth: int = 4, top: int = 15)
```

Find which nodes take the most time, using **measured values**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. Default: the whole scene (/obj, /out, /stage ...). |
| `depth` | `int` | `4` | How many levels of sub-networks to descend into. |
| `top` | `int` | `15` | How many nodes to show, slowest first. |

#### scene_snapshot

```python
scene_snapshot(label: str, root: str = '/obj', depth: int = 3)
```

Capture the current state. Later, `diff_scene` shows what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `label` | `str` | required | Name for this snapshot. E.g. "before_bevel" |
| `root` | `str` | `'/obj'` | Scope to capture. |
| `depth` | `int` | `3` | How many levels of sub-networks to descend into. |

#### diff_scene

```python
diff_scene(label: str, other: str | None = None)
```

Compare a snapshot with the current scene (or another snapshot) to see what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `label` | `str` | required | Name of the baseline snapshot. |
| `other` | `str \| None` | `None` | Snapshot to compare against. Default: compare with the current scene. |

### `geometry`

Inspect geometry: counts, bounding box, attributes, groups.

#### geometry_stats

```python
geometry_stats(path: str, output: int = 0, frame: float | None = None)
```

Point, primitive and vertex counts, per-primitive-type counts, and bounding box.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. E.g. /obj/castle/castle_wall |
| `output` | `int` | `0` | Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints). |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. The user's current frame is not changed. |

#### list_attributes

```python
list_attributes(path: str, output: int = 0, frame: float | None = None)
```

List the geometry's attributes by class (point/prim/vertex/detail) with type, size and type info.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `output` | `int` | `0` | Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints). |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

#### list_groups

```python
list_groups(path: str, output: int = 0, frame: float | None = None)
```

List the geometry's groups by class (point/prim/vertex/edge) with member counts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

#### attribute_values

```python
attribute_values(path: str, name: str, owner: Owner = 'point', count: int = 10, start: int = 0, output: int = 0, frame: float | None = None)
```

Read a few attribute values. Point positions: name="P".

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `name` | `str` | required | Attribute name. E.g. P, Cd, name |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. UVs are usually vertex. |
| `count` | `int` | `10` | Number of values to read. Max 200. Ignored for detail (a single value). |
| `start` | `int` | `0` | Index of the first element to read. |
| `output` | `int` | `0` | Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints). |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

### `geostats`

Geometry analysis: attribute distribution stats, group members, prim intrinsics, change over time.

#### attrib_stats

```python
attrib_stats(path: str, name: str, owner: Owner = 'point', bins: int = 16, output: int = 0, frame: float | None = None, percentiles: list[float] | None = None, paths: list[str] | None = None)
```

Distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `name` | `str` | required | Attribute name. E.g. P, N, Cd, pscale, v |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. |
| `bins` | `int` | `16` | Number of histogram bins. Max 64. |
| `output` | `int` | `0` | Output port to read. Default 0. Use 1 for data on the second output, e.g. an RBD solver's constraints. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |
| `percentiles` | `list[float] \| None` | `None` | Percentiles to report, 0-100. Default [5, 25, 50, 75, 95]. E.g. [1, 50, 99, 99.9] to see outliers. Max 12. |
| `paths` | `list[str] \| None` | `None` | More nodes to measure with the same settings (in addition to path). Max 16. |

#### group_members

```python
group_members(path: str, group_name: str, group_type: GroupType = 'point', max_ranges: int = 50, output: int = 0, frame: float | None = None)
```

List a group's members. Consecutive indices are folded into ranges like "12-340".

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `group_name` | `str` | required | Group name. |
| `group_type` | `GroupType` | `'point'` | point / prim / edge / vertex. |
| `max_ranges` | `int` | `50` | Max number of ranges returned. Max 100. |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

#### prim_intrinsics

```python
prim_intrinsics(path: str, prim_number: int = 0, names: list[str] | None = None, output: int = 0, frame: float | None = None)
```

Read a primitive's intrinsics: area, volume, packed-geometry transform and the like.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `prim_number` | `int` | `0` | Index of the primitive to inspect. |
| `names` | `list[str] \| None` | `None` | Intrinsic names to read. Default: all (up to 60). |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

#### geometry_over_time

```python
geometry_over_time(path: str, frames: list[float], attribs: list[str] | None = None, output: int = 0)
```

Track element counts, bounding box, attribute ranges and NaNs across several frames at once.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `frames` | `list[float]` | required | Frames to inspect. Max 48. E.g. [1, 12, 24, 48] |
| `attribs` | `list[str] \| None` | `None` | Attributes whose ranges to report. Default ["v"] (if present). E.g. ["v", "pscale", "density"] |
| `output` | `int` | `0` | Output port to read. Default 0. |

### `volumes`

Read volume fields at chosen positions, and relate one field to another.

#### sample_volume

```python
sample_volume(path: str, positions: list[list[float]] | None = None, from_points: str | None = None, fields: list[str] | None = None, sampling: Sampling = 'linear', space: Space = 'world', output: int = 0, frame: float | None = None)
```

Read volume fields at given positions, with a chosen sampling method.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node, OBJ node (its display SOP is read), or Copernicus COP node. |
| `positions` | `list[list[float]] \| None` | `None` | Where to read, in `space`. Max 500. |
| `from_points` | `str \| None` | `None` | Instead of positions, a SOP whose point positions are used (world). |
| `fields` | `list[str] \| None` | `None` | Field names to read. Default: all. E.g. ["density", "temperature"]. |
| `sampling` | `Sampling` | `'linear'` | index / linear / smooth / cubic, as described above. |
| `space` | `Space` | `'world'` | What the positions mean. world [x, y, z] (default). index = voxel index [i, j, k] for a SOP volume, buffer pixel index [x, y] for a COP. COP only: pixel [x, y] from the bottom-left, image [x, y] (-1..1 across the width), texture [u, v] (0..1). |
| `output` | `int` | `0` | Output port of a SOP to read. Default 0. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

#### compare_volumes

```python
compare_volumes(path: str, field: str, against: str, against_path: str | None = None, bands: int = 8, sampling: Sampling = 'linear', output: int = 0, frame: float | None = None)
```

Show how one volume field is distributed over the value bands of another field.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node or OBJ node holding `field`. |
| `field` | `str` | required | The field being measured, e.g. density. |
| `against` | `str` | required | The field whose value bands are used, e.g. temperature. |
| `against_path` | `str \| None` | `None` | Node holding `against` if it is on another node. Default: same node. |
| `bands` | `int` | `8` | Number of value bands. Max 32. |
| `sampling` | `Sampling` | `'linear'` | How `against` is read at each voxel centre of `field`: index (its own voxel value, unblended), linear (default), smooth or cubic. Only matters when the two grids differ; see sample_volume. |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cook and read this frame. Default: current frame. |

### `measure`

Measure anything about a node's geometry with a VEX snippet, without changing the scene.

#### measure_geometry

```python
measure_geometry(path: str, code: str, outputs: list[str], run_over: RunOver = 'point', frames: list[float] | None = None, group: str | None = None, inputs: list[str] | None = None, percentiles: list[float] | None = None, sample: int = 0, overrides: dict[str, dict[str, Any]] | None = None, output: int = 0)
```

Compute your own measurement over a node's geometry with a VEX snippet; nothing in the scene changes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node, or an OBJ node whose display SOP is read. |
| `code` | `str` | required | VEX snippet in wrangle syntax (@P, v@v, @opinput1_P, point(1, ...)). Results go into the attributes named in outputs; nothing is written back to the scene. ch() reads 0 here, so write numbers into the code. |
| `outputs` | `list[str]` | required | Attribute names the code writes (or existing ones to summarise), e.g. ["speed"]. Max 16. |
| `run_over` | `RunOver` | `'point'` | point / prim / vertex / detail. |
| `frames` | `list[float] \| None` | `None` | Frames to evaluate. Default: the current frame. Max 48. |
| `group` | `str \| None` | `None` | Only these elements: a group name or a pattern such as "0-99". |
| `inputs` | `list[str] \| None` | `None` | Up to 3 more SOPs bound as inputs 1-3 (point(1, ...), xyzdist(1, ...), @opinput1_P). |
| `percentiles` | `list[float] \| None` | `None` | Percentiles to report, 0-100. Default [5, 25, 50, 75, 95]. |
| `sample` | `int` | `0` | Also return the first N values of each output. Max 20. |
| `overrides` | `dict[str, dict[str, Any]] \| None` | `None` | Temporary parameter values, node path -> {parm: value}, e.g. {"/obj/sim/glue": {"strength": 5000}}. Restored afterwards. |
| `output` | `int` | `0` | Output port of `path` to read. Default 0. |

### `cache`

Tools to write, inspect and clear disk caches.

#### write_cache

```python
write_cache(source: str, comment: str, file_path: str | None = None, frame_start: float | None = None, frame_end: float | None = None, name: str | None = None, background: bool = False)
```

Bake geometry to a disk cache (File Cache SOP) and verify that the files were written.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path to bake, or the path of an existing cache node. |
| `comment` | `str` | required | What this cache is. Required. Stored in the scene, so write it in English. Example: "Baked wall geometry, 1.2M points" |
| `file_path` | `str \| None` | `None` | File path to write. Omit to let Houdini choose one under $HIP/geo. |
| `frame_start` | `float \| None` | `None` | First frame. Omit to bake only the current frame. |
| `frame_end` | `float \| None` | `None` | Last frame. |
| `name` | `str \| None` | `None` | Node name when creating a new one. Descriptive of its role, in English. |
| `background` | `bool` | `False` | True hands a scene snapshot to a separate hython process to bake. Use it for long ranges, which would hit the main-thread time limit (120 s by default) in the foreground. The scene must have been saved once, and the user's scene file is not overwritten. The call does not wait for completion; check with job_status(job) or cache_status. |

#### list_caches

```python
list_caches(root: str = '/', depth: int = 5)
```

Find every cache node in the scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. |
| `depth` | `int` | `5` | How many levels of sub-networks to descend into. |

#### cache_status

```python
cache_status(path: str)
```

Check whether a cache exists and whether it is stale.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Cache node path. |

#### clear_cache

```python
clear_cache(path: str | None = None, memory: bool = True, delete_files: bool = False)
```

Clear caches. Memory and disk are handled separately.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Cache node whose disk files to delete. Used together with delete_files. |
| `memory` | `bool` | `True` | Clear Houdini's memory cache. |
| `delete_files` | `bool` | `False` | **Permanently delete** the disk files of the cache that path points to. |

### `rop`

Run ROPs to bake caches, renders and exports: one generic run tool plus helpers shared by packs.

#### run_rop

```python
run_rop(path: str, frame_range: list[float] | None = None, background: bool = False, output: str | None = None, inspect_outputs: bool = True, ignore_inputs: bool = False)
```

Run any ROP and open the resulting files to verify them: caches, renders, exports.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | ROP node path. Example: /out/wall_geo_rop, /stage/usdrender_rop1 |
| `frame_range` | `list[float] \| None` | `None` | [start, end] or [start, end, step]. Omit to use the range set on the ROP. It is left on the ROP's f1/f2 parameters so a person can re-run the same range. |
| `background` | `bool` | `False` | True bakes in a separate process and does not wait for completion. |
| `output` | `str \| None` | `None` | Overrides the output path. Set verbatim ($HIP, $F4 and similar variables allowed). |
| `inspect_outputs` | `bool` | `True` | After the run, open the output files and summarise their contents. |
| `ignore_inputs` | `bool` | `False` | True runs only this ROP and skips ROPs wired to its inputs. |

### `jobs`

Background job status and cancellation, in one place whichever pack started the job.

#### job_status

```python
job_status(job: str | None = None, pack: str | None = None)
```

Status of background jobs (ROP, cache, render, sim, TOP cook): finished or not, percent done, output files present.

| Argument | Type | Default | Description |
|---|---|---|---|
| `job` | `str \| None` | `None` | Job id. Example: houdini_mcp_base-1a2b3c4d. Omit to list jobs. |
| `pack` | `str \| None` | `None` | Filter the list to this pack's jobs. Example: houdini_mcp_render |

#### cancel_job

```python
cancel_job(job: str)
```

Cancel a background job, whichever pack started it: ROP, cache, render (start_render), TOP cook.

| Argument | Type | Default | Description |
|---|---|---|---|
| `job` | `str` | required | Job id returned by a background tool. Example: houdini_mcp_render-1a2b3c4d. If unknown, list jobs with job_status(). |

### `viewport`

Viewport capture and control tools.

#### viewport_snapshot

```python
viewport_snapshot(width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT, frame: float | None = None, crop_to_camera: bool = False)
```

Capture the current viewport and return it as an image.

| Argument | Type | Default | Description |
|---|---|---|---|
| `width` | `int` | `DEFAULT_WIDTH` | Width in pixels. |
| `height` | `int` | `DEFAULT_HEIGHT` | Height in pixels. |
| `frame` | `float \| None` | `None` | Frame to capture. Defaults to the current frame. |
| `crop_to_camera` | `bool` | `False` | Crop away everything outside the camera mask. Only meaningful while looking through a camera. |

#### viewport_sequence

```python
viewport_sequence(frames: list[float], columns: int = 4, tile_width: int = 480, tile_height: int = 270)
```

Capture several frames into one contact-sheet image, to see what happens over time.

| Argument | Type | Default | Description |
|---|---|---|---|
| `frames` | `list[float]` | required | Frames to capture, at most 16. Example: [1, 12, 20, 24, 36, 48] |
| `columns` | `int` | `4` | Tiles per row. |
| `tile_width` | `int` | `480` | Width of one tile in pixels. |
| `tile_height` | `int` | `270` | Height of one tile in pixels. |

#### frame_node

```python
frame_node(path: str | None = None)
```

Frame the viewport on a node's geometry, or on the whole scene when path is empty.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | SOP or OBJ node path. Example: /obj/castle/castle_wall, /obj/castle. Omit to frame the whole scene (Frame All). |

#### viewport_info

```python
viewport_info()
```

Current viewport name, size, camera state and view (target, distance, azimuth, elevation).

#### set_viewport_camera

```python
set_viewport_camera(path: str | None = None, lock: bool = False)
```

Look through a camera in the viewport, to check what a render will actually contain.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Camera node path or USD camera prim path. Example: /obj/shot_cam, /cameras/shot_cam |
| `lock` | `bool` | `False` | True locks the view to the camera so it cannot be moved by accident. |

#### set_viewport_direction

```python
set_viewport_direction(direction: Direction = 'persp')
```

Switch the viewport to a fixed direction (top/front/...) or the persp or uv view. For free angles use set_view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `direction` | `Direction` | `'persp'` | top / bottom / front / back / left / right / persp / uv |

#### set_viewport_display

```python
set_viewport_display(shading: Shading | None = None, ghost_others: bool = False, point_numbers: bool | None = None, prim_numbers: bool | None = None, vertex_numbers: bool | None = None, point_markers: bool | None = None, point_normals: bool | None = None, prim_normals: bool | None = None, vertex_normals: bool | None = None, backfaces: bool | None = None)
```

Set how the viewport draws geometry: shading, numbers, normals and backfaces.

| Argument | Type | Default | Description |
|---|---|---|---|
| `shading` | `Shading \| None` | `None` | wire / wire_ghost / hidden_line / hidden_line_ghost / flat / flat_wire / smooth / smooth_wire / bbox. Omit to leave unchanged. |
| `ghost_others` | `bool` | `False` | Draw non-active objects translucent. |
| `point_numbers` | `bool \| None` | `None` | Show point numbers. |
| `prim_numbers` | `bool \| None` | `None` | Show primitive numbers. |
| `vertex_numbers` | `bool \| None` | `None` | Show vertex numbers. |
| `point_markers` | `bool \| None` | `None` | Show point markers. |
| `point_normals` | `bool \| None` | `None` | Show point normals. |
| `prim_normals` | `bool \| None` | `None` | Show primitive (face) normals. |
| `vertex_normals` | `bool \| None` | `None` | Show vertex normals. |
| `backfaces` | `bool \| None` | `None` | Show back faces in a different colour (find flipped faces). |

#### set_view

```python
set_view(azimuth: float = 45.0, elevation: float = 30.0, distance: float | None = None, target: str | list[float] | None = None)
```

Set the free view by angles, distance and target. Creates no camera node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `azimuth` | `float` | `45.0` | Azimuth in degrees seen from above. 0 looks from +Z (front), 90 from +X. |
| `elevation` | `float` | `30.0` | Elevation in degrees, -89 to 89. Positive looks down from above. |
| `distance` | `float \| None` | `None` | Distance to the target. Omit to derive it from the target's size. |
| `target` | `str \| list[float] \| None` | `None` | Node path (SOP/OBJ) to look at, or [x, y, z]. Omit to keep the current pivot. |

#### set_viewport_renderer

```python
set_viewport_renderer(name: str | None = None)
```

Switch the viewport's Hydra renderer. Omit name to list the available ones.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Renderer name. Omit to just return the current and available renderers. |

#### list_panes

```python
list_panes()
```

List the open pane tabs, to see what the user is looking at.

#### set_current_network

```python
set_current_network(path: str)
```

Change which network the network editors show.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Network path to open. Example: /obj/castle |

### `video`

Video tools: encode frames into a video and compare two sources side by side.

#### make_video

```python
make_video(output: str, source: str | None = None, start: float | None = None, end: float | None = None, fps: float = 24.0, width: int = 1280, height: int = 720, camera: str | None = None, label: str | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

Encode a camera OpenGL render or an image sequence into one video, then re-read it to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `output` | `str` | required | Video path to write: .mp4 / .mov / .mkv / .webm. Variables such as $HIP are allowed. |
| `source` | `str \| None` | `None` | Omit to bake an OpenGL ROP (`/out/<name>_flipbook`) render through camera. For an image sequence, a path with a frame token such as `$HIP/render/beauty.$F4.exr` or `.../frame.%04d.png`. A video file (.mp4 etc.) is re-encoded with the label added. |
| `start` | `float \| None` | `None` | First frame. For the OpenGL render, defaults to the playbar start. For a sequence, omitting both start and end uses every existing file. |
| `end` | `float \| None` | `None` | Last frame (inclusive). |
| `fps` | `float` | `24.0` | Frames per second. |
| `width` | `int` | `1280` | Width in pixels of the OpenGL render. Sequences keep their original size. |
| `height` | `int` | `720` | Height in pixels of the OpenGL render. |
| `camera` | `str \| None` | `None` | Camera for the OpenGL render. Example: /obj/shot_cam. Omit to use the camera the viewport is looking through (GUI). If there is no camera, it stops and lists the scene's cameras. |
| `label` | `str \| None` | `None` | Text placed in the top left. Example: "flag loop - after relax" |
| `font_file` | `str \| None` | `None` | Label font (.ttf/.ttc/.otf). Omit to use ffmpeg's default font for Latin text, or an OS font for Korean text. |
| `exposure` | `float` | `0.0` | Exposure (stops) added to linear images such as EXR/HDR. Ignored for other images. |
| `crf` | `int` | `18` | Quality. Lower is better and larger; 18 is visually near-lossless. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

#### compare_videos

```python
compare_videos(a: str, b: str, output: str, label_a: str | None = 'A', label_b: str | None = 'B', layout: Literal['horizontal', 'vertical'] = 'horizontal', start: float | None = None, end: float | None = None, fps: float = 24.0, size: int | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

Encode an A/B comparison video with two sources side by side (or stacked), then re-read it to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `a` | `str` | required | Left (top) source. A video file, or an image sequence path with a `$F4` or `%04d` frame token. |
| `b` | `str` | required | Right (bottom) source. Same formats as a. |
| `output` | `str` | required | Video path to write: .mp4 / .mov / .mkv / .webm. |
| `label_a` | `str \| None` | `'A'` | Text for a. Empty string or None adds none. Example: "before" |
| `label_b` | `str \| None` | `'B'` | Text for b. Example: "after relax x80" |
| `layout` | `Literal['horizontal', 'vertical']` | `'horizontal'` | "horizontal" (side by side) or "vertical" (stacked). |
| `start` | `float \| None` | `None` | First frame of image-sequence sources; ignored for video file sources. Omit to use every existing file. |
| `end` | `float \| None` | `None` | Last frame (inclusive) of image-sequence sources. |
| `fps` | `float` | `24.0` | Frames per second. Image sequences are read at this rate and the result is written at it. |
| `size` | `int \| None` | `None` | Common height for horizontal, common width for vertical (pixels). Defaults to the smaller of the two sources. |
| `font_file` | `str \| None` | `None` | Label font (.ttf/.ttc/.otf). Omit to use ffmpeg's default font for Latin text, or an OS font for Korean text. |
| `exposure` | `float` | `0.0` | Exposure (stops) added to linear image sources such as EXR/HDR. |
| `crf` | `int` | `18` | Quality. Lower is better and larger. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

### `visualize`

Scene-wide attribute visualizer tools.

#### visualize_attribute

```python
visualize_attribute(attribute: str, label: str, name: str | None = None, geometry_class: Literal['vertex', 'point', 'primitive', 'detail', 'auto'] = 'point', color_mode: Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom'] = 'attribramped', range_mode: Literal['auto', 'min-max', 'center-width'] = 'auto', min_value: float | None = None, max_value: float | None = None)
```

Show an attribute as colour in the viewport.

| Argument | Type | Default | Description |
|---|---|---|---|
| `attribute` | `str` | required | Attribute to display. Example: Cd, density, cluster |
| `label` | `str` | required | Name shown in the viewport toolbar. Write it in English. |
| `name` | `str \| None` | `None` | Internal name. Defaults to the attribute name. |
| `geometry_class` | `Literal['vertex', 'point', 'primitive', 'detail', 'auto']` | `'point'` | vertex / point / primitive / detail / auto. Must match the class the attribute actually lives in, or no colour shows. |
| `color_mode` | `Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom']` | `'attribramped'` | attribasis (vector used directly as colour) / attribramped (ramp) / constant / random / attribrandom |
| `range_mode` | `Literal['auto', 'min-max', 'center-width']` | `'auto'` | auto / min-max / center-width |
| `min_value` | `float \| None` | `None` | Lower bound when range_mode is min-max. |
| `max_value` | `float \| None` | `None` | Upper bound when range_mode is min-max. |

#### list_visualizers

```python
list_visualizers()
```

List the scene-wide visualizers.

#### set_visualizer_active

```python
set_visualizer_active(name: str, active: bool = True)
```

Turn a visualizer on or off.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Visualizer name (see list_visualizers). |
| `active` | `bool` | `True` | True to turn on, False to turn off. |

#### remove_visualizer

```python
remove_visualizer(name: str)
```

Delete a visualizer.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Visualizer name (see list_visualizers). |

### `nodetypes`

Look up node types before creating them: catalog, parameters, ports and help.

#### list_node_types

```python
list_node_types(category: str = 'Sop', pattern: str = '*', query: str | None = None, offset: int = 0, limit: int = MAX_TYPES, parent: str | None = None, include_hidden: bool = False, match: QueryMode = 'any')
```

Find node types available in a category. Call it first when you do not know which node to use.

| Argument | Type | Default | Description |
|---|---|---|---|
| `category` | `str` | `'Sop'` | Sop / Object / Dop / Cop / Top / Chop / Driver / Lop / Vop etc. A wrong value returns the valid list. Ignored if parent is given. |
| `pattern` | `str` | `'*'` | Wildcard on name or label, case-insensitive. |
| `query` | `str \| None` | `None` | Keywords for what you want to do, separated by spaces. |
| `offset` | `int` | `0` | Result to start from. If truncated, increase offset to see the next page. |
| `limit` | `int` | `MAX_TYPES` | Results per call. Max 200. |
| `parent` | `str \| None` | `None` | Network path where the node will be created, e.g. /obj/geo1 -> Sop. |
| `include_hidden` | `bool` | `False` | Include hidden and deprecated types. |
| `match` | `QueryMode` | `'any'` | Whether a result must contain any (any) or all (all) query keywords. |

#### node_type_info

```python
node_type_info(category: str, type_name: str, parm_pattern: str = '*', detailed: bool = False, include_help: HelpPart = 'summary', search: str | None = None)
```

Parameters, inputs/outputs and help of a node type, before creating any node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `category` | `str` | required | Sop / Object / Dop / Vop / Cop etc. |
| `type_name` | `str` | required | Node type name, e.g. tube, copytopoints::2.0, mtlxstandard_surface, worleynoise. |
| `parm_pattern` | `str` | `'*'` | Parameter name wildcard; several may be separated by spaces, e.g. "rad* height cols". Default: all. |
| `detailed` | `bool` | `False` | If True, also return menu items, ranges, tooltips and conditional disable expressions (DisableWhen). |
| `include_help` | `HelpPart` | `'summary'` | none / summary (summary and tags) / parms (parameter descriptions) / inputs (input/output descriptions) / all. |
| `search` | `str \| None` | `None` | Words to find in parameter name, label, folder and help; several separated by spaces (OR), e.g. "velocity", "substep". |

### `scene`

Save, open and reset the scene file, and set the frame range.

#### save_scene

```python
save_scene(path: str | None = None, overwrite: bool = False)
```

Save the scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Path to save to. Default: the current scene path. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

#### load_scene

```python
load_scene(path: str, discard_changes: bool = False)
```

Open a scene file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | .hip / .hipnc / .hiplc path to open. |
| `discard_changes` | `bool` | `False` | Discard unsaved changes and open. |

#### new_scene

```python
new_scene(discard_changes: bool = False)
```

Clear the scene and start a new one.

| Argument | Type | Default | Description |
|---|---|---|---|
| `discard_changes` | `bool` | `False` | Discard unsaved changes. Otherwise unsaved changes make the call fail. |

#### set_frame_range

```python
set_frame_range(start: float, end: float, current: float | None = None)
```

Set the playbar frame range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `start` | `float` | required | Start frame. |
| `end` | `float` | required | End frame. |
| `current` | `float \| None` | `None` | Current frame. Default: leave unchanged. |

### `deps`

Scene file dependencies: list (with portability check), collect into one directory, remap paths.

#### list_dependencies

```python
list_dependencies(kinds: Sequence[str] | None = None, missing_only: bool = False, include_outputs: bool = False, limit: int = MAX_LISTED, check: Literal['none', 'portability'] = 'none')
```

List every external file the scene references and check that it exists. Can also judge portability.

| Argument | Type | Default | Description |
|---|---|---|---|
| `kinds` | `Sequence[str] \| None` | `None` | Filter by hou.fileType name: Geometry / Image / Otl / Usd / Alembic / Fbx / Hip / Directory / Any etc. Default: all. For textures only use ["Image"]. |
| `missing_only` | `bool` | `False` | True to list only missing files. |
| `include_outputs` | `bool` | `False` | True to include output-path parameters as well. |
| `limit` | `int` | `MAX_LISTED` | Max number of entries in the list. Counts cover everything. |
| `check` | `Literal['none', 'portability']` | `'none'` | none (list only) / portability (portability verdict with fixes). |

#### collect_dependencies

```python
collect_dependencies(target_dir: str, kinds: Sequence[str] | None = None, overwrite: bool = False, relink: bool = False, dry_run: bool = True)
```

Gather the files the scene uses into one directory, optionally repointing the scene at it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target_dir` | `str` | required | Directory to gather into. Created if missing. |
| `kinds` | `Sequence[str] \| None` | `None` | Filter by hou.fileType name. Default: all input references (images, geometry, HDAs, ...). |
| `overwrite` | `bool` | `False` | Overwrite when the target directory already has a file of the same name. |
| `relink` | `bool` | `False` | If True, after copying, repoint the scene's parameters at the new paths. Sequence tokens ($F4, <UDIM>) are preserved. |
| `dry_run` | `bool` | `True` | True (default) copies nothing and only returns the plan. |

#### remap_paths

```python
remap_paths(find: str, replace: str, kinds: Sequence[str] | None = None, dry_run: bool = True)
```

Replace part of file reference paths. Use it when moving a scene to another machine.

| Argument | Type | Default | Description |
|---|---|---|---|
| `find` | `str` | required | String to find. Part of a path is enough. |
| `replace` | `str` | required | Replacement string. Houdini variables such as $HIP may be used as is. |
| `kinds` | `Sequence[str] \| None` | `None` | Filter by hou.fileType name. Default: all. |
| `dry_run` | `bool` | `True` | True (default) changes nothing and only returns the plan. |

### `takes`

Takes: create, switch, delete, and choose which parameters a take overrides.

#### list_takes

```python
list_takes(name: str | None = None)
```

List the scene's takes and which one is current. With name, show the parameters that take includes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Take name. If given, returns the parameters (node, name, value) included in that take. |

#### create_take

```python
create_take(name: str, parent: str | None = None, set_current: bool = True)
```

Create a take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | New take name, in English. E.g. "night_lighting" |
| `parent` | `str \| None` | `None` | Parent take name. Default: the current take. |
| `set_current` | `bool` | `True` | Switch to this take after creating it. |

#### set_current_take

```python
set_current_take(name: str)
```

Switch the current take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Name of the take to switch to. |

#### delete_take

```python
delete_take(name: str, recurse: bool = False)
```

Delete a take. Parameter values that existed only in that take are lost.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Name of the take to delete. |
| `recurse` | `bool` | `False` | Also delete child takes. |

#### take_include

```python
take_include(name: str, path: str, parms: list[str] | None = None, include: bool = True)
```

Choose which parameters vary independently in this take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Take name. |
| `path` | `str` | required | Node path. |
| `parms` | `list[str] \| None` | `None` | Parameter names to include. Default: all non-default parameters. |
| `include` | `bool` | `True` | If False, remove the parameters from the take instead. |

### `diagnose`

Find out what went wrong: node errors, cook state, unused nodes.

#### node_errors

```python
node_errors(path: str)
```

Read one node's errors and warnings without cooking it - the lightest check.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |

#### find_error_nodes

```python
find_error_nodes(root: str = '/', depth: int = 4)
```

Find nodes with errors or warnings under a root. Call it first when the scene is wrong and you do not know where.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. E.g. "/", "/obj/castle", "/stage" |
| `depth` | `int` | `4` | How many levels of sub-networks to descend into. |

#### cook_node

```python
cook_node(path: str, force: bool = False, cook: bool = True)
```

Cook a node to check that it actually computes. With cook=False it only reads the cook state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `force` | `bool` | `False` | Re-cook even if the node is already cooked. |
| `cook` | `bool` | `True` | If False, do not cook; just read the current state (cook count, time taken, errors). |

#### delete_unused

```python
delete_unused(parent: str, keep: list[str] | None = None, dry_run: bool = True)
```

Find nodes that do not contribute to the result and, with dry_run=False, delete them. By default it only lists them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network path to clean up. E.g. /obj/castle |
| `keep` | `list[str] \| None` | `None` | Node names to always keep. |
| `dry_run` | `bool` | `True` | True (default) only returns the list to delete. Review it, then call again with False. |

### `anim`

Parameter expressions and keyframes: get/set expressions, set/get/delete keyframes, list animated parms.

#### get_expression

```python
get_expression(path: str, name: str)
```

Read the expression set on a parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |

#### set_expression

```python
set_expression(path: str, name: str, expression: str, language: Language = 'hscript')
```

Set an expression on a parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |
| `expression` | `str` | required | Expression string. |
| `language` | `Language` | `'hscript'` | hscript or python. |

#### clear_expression

```python
clear_expression(path: str, name: str, keep_value: bool = True)
```

Remove a parameter's expression and keyframes and turn it back into a plain value. **Keyframe animation is deleted too.**

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |
| `keep_value` | `bool` | `True` | Keep the value the expression gave at the current frame. |

#### set_keyframes

```python
set_keyframes(path: str, keys: list[dict[str, Any]])
```

Set many keyframes at once. Several parameters and frames form one undo step.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `keys` | `list[dict[str, Any]]` | required | List of keys. Max 500. Each item needs parm and frame. |

#### get_keyframes

```python
get_keyframes(path: str, name: str)
```

List a parameter's keyframes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |

#### delete_keyframes

```python
delete_keyframes(path: str, name: str, start: float | None = None, end: float | None = None)
```

Delete keyframes. With a range, only that range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |
| `start` | `float \| None` | `None` | First frame of the range to delete. Default: delete all. |
| `end` | `float \| None` | `None` | Last frame of the range to delete. |

#### list_animated_parms

```python
list_animated_parms(path: str)
```

Find parameters on a node that have keyframes or expressions.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |

### `history`

Undo and redo scene changes, and switch the cook update mode.

#### undo

```python
undo(steps: int = 1, allow_user_changes: bool = False)
```

Undo the most recent scene change(s), newest first. One tool call is one undo step.

| Argument | Type | Default | Description |
|---|---|---|---|
| `steps` | `int` | `1` | How many steps to undo. 0 = just list the history. Max 20. |
| `allow_user_changes` | `bool` | `False` | Also undo steps the user made by hand. Ask the user first. |

#### redo

```python
redo(steps: int = 1)
```

Redo change(s) that were just undone, in the order they were originally made.

| Argument | Type | Default | Description |
|---|---|---|---|
| `steps` | `int` | `1` | How many steps to redo. 0 = just list the history. Max 20. |

#### set_update_mode

```python
set_update_mode(mode: UpdateMode | None = None)
```

Read or set Houdini's cook update mode (Auto Update / On Mouse Up / Manual).

| Argument | Type | Default | Description |
|---|---|---|---|
| `mode` | `UpdateMode \| None` | `None` | auto / on_mouse_up / manual. Omit to only read the current mode. |

### `execute`

Escape hatch for what no tool covers: run Python inside Houdini. A last resort.

#### run_python

```python
run_python(code: str, comment: str)
```

Run Python inside Houdini. Use only when no dedicated tool can do the job.

| Argument | Type | Default | Description |
|---|---|---|---|
| `code` | `str` | required | Python code to run. |
| `comment` | `str` | required | What and why, in English. Logged together with the code. Required. |
