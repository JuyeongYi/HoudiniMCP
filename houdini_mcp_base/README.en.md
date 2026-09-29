# houdini_mcp_base

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_base.json` |
| requires | `houdini_mcp` |
| Tools | 103 |
| Modules (`TOOL_MODULES`) | `info`, `edit`, `parms`, `parmedit`, `presets`, `transform`, `context`, `explain`, `analyze`, `geometry`, `geostats`, `cache`, `rop`, `jobs`, `viewport`, `video`, `visualize`, `nodetypes`, `catalog`, `scene`, `deps`, `takes`, `diagnose`, `anim`, `execute` |

## Overview

```text
The tool pack every task builds on.

Holds what is used regardless of context or task. Split into modules only.

    info       scene, node and graph queries - ports, direct connections and indirect references in one graph
    edit       node creation, manipulation, wiring, flags and locks for any network type
    parms      parameter queries - search by name/label, instance menus, ramp values
    parmedit   changes parameters themselves - spares, links, locks, revert, buttons, ramps
    presets    finding and applying node parameter presets
    transform  node transforms and the OBJ hierarchy - world/parm/local/pre shown separately
    context    dependencies of one node - indirect references as well as direct connections, both directions
    explain    a combined explanation of one node - one call instead of five
    analyze    scans a whole network - summary, cook order, expensive nodes, snapshot comparison
    geometry   geometry counts, attributes and groups - a frame can be given
    geostats   distribution statistics, group members, prim intrinsics, trends over time
    cache      disk caches - write them, check they are current, delete them
    rop        running ROPs - bake regardless of type and check the output files. Long jobs go to the background
    jobs       background job status and cancellation - read from job files whichever pack launched them
    viewport   viewport capture, view and display options - see the result with your own eyes
    video      bakes frames into videos and makes A/B comparison videos - external ffmpeg from FFMPEG_BIN_PATH
    visualize  attribute visualizers - see how values are distributed as colors
    nodetypes  node type catalogue and help - see what can be created first
    catalog    tool pack and tool catalogue - what features exist
    scene      saving and opening scene files, frame range
    deps       the scene's file references - listing, portability check, collecting, path remapping
    takes      takes - keep parameter variations apart and switch between them
    diagnose   error/warning queries and cooking, cleaning up unused nodes
    anim       parameter expressions and keyframes
    execute    escape hatch for what the tools cannot do. A last resort

Modules without tools are not in TOOL_MODULES.

    _common       helpers shared by the base modules (finding nodes, traversal, suggestions, geometry)
    _ports        node input/output ports (names, labels, data types, connections), name->index, VOP/COP type checks
    parmset       the engine that sets parameter values (menu validation, vectors, suggestions, warnings)
    helpdocs      node help from $HFS/houdini/help/nodes.zip and the Tab menu index
    parmtemplate  shared helper that builds hou.ParmTemplate
    paths         path expansion, keeping raw strings, sequences, $HFS
    ffmpeg        finding and running external ffmpeg, encoder selection, drawtext, ffprobe verification

Other tool packs do not import this pack (packs are independent of each other). A pack that needs
helpers such as paths, rop or parmtemplate copies them into itself.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`scene_info`](#scene_info) | `info` | The current scene file, save state, FPS, frame range, Houdini version and license. Call it when starting work. |  |
| [`list_children`](#list_children) | `info` | Lists the child nodes under a network, with their comments. |  |
| [`node_info`](#node_info) | `info` | Type, parent, child count, flags, connections and input/output ports of one node. |  |
| [`find_nodes`](#find_nodes) | `info` | Finds nodes by pattern. Comments are included. |  |
| [`network_graph`](#network_graph) | `info` | Scans the nodes of a network and their connections in one call, optionally including indirect references. |  |
| [`create_node`](#create_node) | `edit` | Creates a node inside a network. Sets parameters, wires inputs and checks the result in one call. | ✓ |
| [`set_comment`](#set_comment) | `edit` | Changes a node's comment. | ✓ |
| [`delete_node`](#delete_node) | `edit` | Deletes a node. | ✓ |
| [`rename_node`](#rename_node) | `edit` | Renames a node. | ✓ |
| [`set_parms`](#set_parms) | `edit` | Sets node parameters. Returns the values that actually went in. | ✓ |
| [`connect_nodes`](#connect_nodes) | `edit` | Connects the output of source to an input of target. Ports are given by index or **name**. | ✓ |
| [`disconnect_input`](#disconnect_input) | `edit` | Disconnects one input of a node, given by index or name. | ✓ |
| [`set_flags`](#set_flags) | `edit` | Sets node flags. Only the ones given change. | ✓ |
| [`set_node_lock`](#set_node_lock) | `edit` | Freezes a node's cook result (hard/soft lock). Parameter locks are lock_parm, HDA locks are set_hda_editable. | ✓ |
| [`layout_children`](#layout_children) | `edit` | Lays out the nodes in a network neatly. | ✓ |
| [`copy_node`](#copy_node) | `edit` | Duplicates a node. Parameters and the internal network are copied too. | ✓ |
| [`reorder_inputs`](#reorder_inputs) | `edit` | Reorders a node's inputs. | ✓ |
| [`set_node_appearance`](#set_node_appearance) | `edit` | Sets a node's color, position and shape in the network view. | ✓ |
| [`get_selection`](#get_selection) | `edit` | The nodes the user has currently selected in the network view. |  |
| [`set_selection`](#set_selection) | `edit` | Changes the network view selection - by a list of paths, or picked by pattern and type. | ✓ |
| [`list_parms`](#list_parms) | `parms` | Lists a node's parameters with name, label, type and current value. The node comment is included. |  |
| [`parm_info`](#parm_info) | `parms` | Looks at one parameter in detail: default, range, menu items and kind, help, ramp keys. |  |
| [`add_spare_parm`](#add_spare_parm) | `parmedit` | Adds a spare parameter to a node. | ✓ |
| [`remove_spare_parm`](#remove_spare_parm) | `parmedit` | Removes a spare parameter. | ✓ |
| [`link_parms`](#link_parms) | `parmedit` | Sets an expression so the target parameter follows the source parameter. | ✓ |
| [`lock_parm`](#lock_parm) | `parmedit` | Locks or unlocks parameters. | ✓ |
| [`revert_parm`](#revert_parm) | `parmedit` | Reverts parameters to their defaults. Returns the values before reverting. | ✓ |
| [`press_button`](#press_button) | `parmedit` | Presses a button parameter. Returns the node's errors and warnings afterwards. | ✓ |
| [`set_ramp`](#set_ramp) | `parmedit` | Sets a ramp parameter from a whole list of keys. Returns the resulting ramp in the same shape. | ✓ |
| [`list_node_presets`](#list_node_presets) | `presets` | Names of the parameter presets for a node type, both installed and user-saved. |  |
| [`apply_node_preset`](#apply_node_preset) | `presets` | Applies a parameter preset to a node. Returns the parameters that changed. | ✓ |
| [`get_transform`](#get_transform) | `transform` | Shows a node's transform in all four spaces. |  |
| [`set_transform`](#set_transform) | `transform` | Sets an OBJ node's transform (t/r/s parameters). Only what is given changes. | ✓ |
| [`set_pivot`](#set_pivot) | `transform` | Sets the pivot for rotation and scale. | ✓ |
| [`parent_node`](#parent_node) | `transform` | Parents an OBJ node to another OBJ node. The child follows when the parent moves. | ✓ |
| [`unparent_node`](#unparent_node) | `transform` | Removes the parent in the OBJ hierarchy. | ✓ |
| [`node_references`](#node_references) | `context` | Shows a node's dependencies - what it uses (uses) and who uses it (used_by). |  |
| [`explain_node`](#explain_node) | `explain` | A combined explanation of one node. Call this first to understand a node. |  |
| [`network_overview`](#network_overview) | `analyze` | Shows at a glance what a network looks like. Call it when first looking at a scene. |  |
| [`cook_chain`](#cook_chain) | `analyze` | Shows what cooks, and in what order, to produce this node. |  |
| [`find_expensive_nodes`](#find_expensive_nodes) | `analyze` | Finds which nodes eat time, **from measured values**. |  |
| [`scene_snapshot`](#scene_snapshot) | `analyze` | Takes a snapshot of the current state. Later, `diff_scene` shows what changed. |  |
| [`diff_scene`](#diff_scene) | `analyze` | Compares a snapshot with now (or with another snapshot) to see what changed. |  |
| [`geometry_stats`](#geometry_stats) | `geometry` | Point, primitive and vertex counts, counts per prim type, and the bounding box. |  |
| [`list_attributes`](#list_attributes) | `geometry` | Lists geometry attributes by class (point/prim/vertex/detail). |  |
| [`list_groups`](#list_groups) | `geometry` | Lists geometry groups by type (point/prim/vertex/edge) with member counts. |  |
| [`attribute_values`](#attribute_values) | `geometry` | Reads a few attribute values. Point positions are name="P". |  |
| [`attrib_stats`](#attrib_stats) | `geostats` | Returns statistics on the distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count. |  |
| [`group_members`](#group_members) | `geostats` | Returns what a group contains. Consecutive numbers are folded into ranges such as "12-340". |  |
| [`prim_intrinsics`](#prim_intrinsics) | `geostats` | Reads a primitive's intrinsics - area, volume, the transform of packed geometry and so on. |  |
| [`geometry_over_time`](#geometry_over_time) | `geostats` | Shows element counts, bounding box, attribute ranges and NaN trends across several frames in one call. |  |
| [`write_cache`](#write_cache) | `cache` | Bakes geometry to a disk cache (File Cache SOP), then checks that the files were written. | ✓ |
| [`list_caches`](#list_caches) | `cache` | Finds every cache node in the scene. |  |
| [`cache_status`](#cache_status) | `cache` | Shows whether a cache exists and whether it is stale. |  |
| [`clear_cache`](#clear_cache) | `cache` | Clears caches. Memory and disk are handled separately. |  |
| [`run_rop`](#run_rop) | `rop` | Runs a ROP and opens the output files to verify them. Works for any type - caches, renders, exports. | ✓ |
| [`job_status`](#job_status) | `jobs` | Status of background jobs (ROPs, caches, renders, sims, TOP cooks): whether finished, percent done, whether files were written. |  |
| [`cancel_job`](#cancel_job) | `jobs` | Cancels a background job, whichever pack launched it - ROPs, caches, renders (start_render), TOP cooks. |  |
| [`viewport_snapshot`](#viewport_snapshot) | `viewport` | Captures the current viewport and returns it as an image. |  |
| [`viewport_sequence`](#viewport_sequence) | `viewport` | Captures several frames into one image. For seeing what happens over time. |  |
| [`frame_node`](#frame_node) | `viewport` | Frames the viewport on a specific node's geometry, or on the whole scene when path is empty. |  |
| [`viewport_info`](#viewport_info) | `viewport` | The current viewport's name, size, camera state and current view (pivot, distance, azimuth, elevation). |  |
| [`set_viewport_camera`](#set_viewport_camera) | `viewport` | Looks through a camera in the viewport. Used to check what the render actually captures. |  |
| [`set_viewport_direction`](#set_viewport_direction) | `viewport` | Switches the viewport to a fixed orthographic direction (top/front/...) or the persp/uv view. For free angles use set_view. |  |
| [`set_viewport_display`](#set_viewport_display) | `viewport` | Sets how the viewport draws geometry: shading and number, normal and backface display. |  |
| [`set_view`](#set_view) | `viewport` | Sets the free view by angles, distance and look-at target. Creates no camera node. |  |
| [`set_viewport_renderer`](#set_viewport_renderer) | `viewport` | Changes the viewport's Hydra renderer. If the name is omitted, lists the available ones. |  |
| [`list_panes`](#list_panes) | `viewport` | The pane tabs currently open. Shows what the user is looking at. |  |
| [`set_current_network`](#set_current_network) | `viewport` | Changes the network the network editor shows. |  |
| [`make_video`](#make_video) | `video` | Bakes a camera OpenGL render or an image sequence into one video, then reads it back to verify. |  |
| [`compare_videos`](#compare_videos) | `video` | Bakes an A/B comparison video with two sources side by side (or stacked), then reads it back to verify. |  |
| [`visualize_attribute`](#visualize_attribute) | `visualize` | Shows an attribute as color in the viewport. | ✓ |
| [`list_visualizers`](#list_visualizers) | `visualize` | Lists the scene-wide visualizers. |  |
| [`set_visualizer_active`](#set_visualizer_active) | `visualize` | Turns a visualizer on or off. | ✓ |
| [`remove_visualizer`](#remove_visualizer) | `visualize` | Removes a visualizer. | ✓ |
| [`list_node_types`](#list_node_types) | `nodetypes` | Finds the node types available in a category. Call it first when you do not know which node to use. |  |
| [`node_type_info`](#node_type_info) | `nodetypes` | Shows a type's parameters, inputs/outputs and help before creating the node. |  |
| [`list_packs`](#list_packs) | `catalog` | Lists the loaded tool packs, their tool names and the modules that failed to load. |  |
| [`describe_tool`](#describe_tool) | `catalog` | Shows one tool's full description, argument schema, owning pack and whether it is undoable. |  |
| [`save_scene`](#save_scene) | `scene` | Saves the scene. |  |
| [`load_scene`](#load_scene) | `scene` | Opens a scene file. |  |
| [`new_scene`](#new_scene) | `scene` | Clears the scene and starts fresh. |  |
| [`set_frame_range`](#set_frame_range) | `scene` | Sets the playbar frame range. |  |
| [`list_dependencies`](#list_dependencies) | `deps` | Lists every external file the scene references and checks that each exists. Also judges portability. |  |
| [`collect_dependencies`](#collect_dependencies) | `deps` | Gathers the files the scene uses into one directory, and optionally points the scene at them. | ✓ |
| [`remap_paths`](#remap_paths) | `deps` | Replaces part of file reference paths. Used when moving a scene to another machine. | ✓ |
| [`list_takes`](#list_takes) | `takes` | Lists the scene's takes and which one is current. Given a name, shows the parameters that take holds. |  |
| [`create_take`](#create_take) | `takes` | Creates a take. | ✓ |
| [`set_current_take`](#set_current_take) | `takes` | Changes the current take. | ✓ |
| [`delete_take`](#delete_take) | `takes` | Deletes a take. Parameter values that existed only in that take are lost. | ✓ |
| [`take_include`](#take_include) | `takes` | Chooses which parameters vary separately in this take. | ✓ |
| [`node_errors`](#node_errors) | `diagnose` | Only reads one node's errors and warnings. Does not cook - the lightest check. |  |
| [`find_error_nodes`](#find_error_nodes) | `diagnose` | Finds nodes with errors or warnings within a range. Call it first when the scene looks wrong and you do not know where. |  |
| [`cook_node`](#cook_node) | `diagnose` | Cooks a node to confirm it actually computes. With cook=False, only reads the cook state without cooking. |  |
| [`delete_unused`](#delete_unused) | `diagnose` | Finds nodes that do not contribute to the result and deletes them when dry_run=False. By default it only lists them. | ✓ |
| [`get_expression`](#get_expression) | `anim` | Reads the expression set on a parameter. |  |
| [`set_expression`](#set_expression) | `anim` | Sets an expression on a parameter. | ✓ |
| [`clear_expression`](#clear_expression) | `anim` | Removes a parameter's expression and keyframes and returns it to a plain value. **Key animation is deleted too.** | ✓ |
| [`set_keyframes`](#set_keyframes) | `anim` | Sets several keyframes at once. Multiple parameters and frames are grouped into one Undo. | ✓ |
| [`get_keyframes`](#get_keyframes) | `anim` | A parameter's keyframe list. |  |
| [`delete_keyframes`](#delete_keyframes) | `anim` | Deletes keyframes. Given a range, only that span. | ✓ |
| [`list_animated_parms`](#list_animated_parms) | `anim` | Finds the parameters on a node that have keyframes or expressions. |  |
| [`run_python`](#run_python) | `execute` | Runs Python inside Houdini. Use it only when no dedicated tool can do the job. | ✓ |

## Details by module

### `info`

Tools that read information about the scene and the node graph.

#### scene_info

```python
scene_info()
```

The current scene file, save state, FPS, frame range, Houdini version and license. Call it when starting work.

#### list_children

```python
list_children(path: str = '/obj')
```

Lists the child nodes under a network, with their comments.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Parent node path. Default /obj. |

#### node_info

```python
node_info(path: str, include_parameters: bool = False)
```

Type, parent, child count, flags, connections and input/output ports of one node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Examples: /obj/geo1, /mat/wall_stone/mtlxstandard_surface |
| `include_parameters` | `bool` | `False` | If True, also returns the list of parameter names. Some nodes have hundreds, so the default is False. |

#### find_nodes

```python
find_nodes(pattern: str, root: str = '/obj')
```

Finds nodes by pattern. Comments are included.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | required | e.g. "*geo*", "**/*box*" |
| `root` | `str` | `'/obj'` | Network path to start searching from. Also accepts paths outside /obj (/out, /stage, /mat). |

#### network_graph

```python
network_graph(path: str = '/obj', depth: int = 1, include_references: bool = False)
```

Scans the nodes of a network and their connections in one call, optionally including indirect references.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Network path. Examples: /obj/geo1, /mat/wall_stone |
| `depth` | `int` | `1` | How many levels of subnetworks to follow. 1 means only the direct children. |
| `include_references` | `bool` | `False` | If True, indirect references such as Object Merge and parameter expressions are added to edges as well. Scans every parameter, so it is slower on large networks. |

### `edit`

Node creation, manipulation and wiring tools used regardless of network type.

#### create_node

```python
create_node(parent: str, node_type: str, comment: str, name: str | None = None, parms: dict[str, ParmValue] | None = None, inputs: list[str | None] | None = None, report: bool = False, display: bool = False)
```

Creates a node inside a network. Sets parameters, wires inputs and checks the result in one call.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network path. Examples: /obj, /obj/geo1 |
| `node_type` | `str` | required | Node type name. Examples: geo, box, merge, copytopoints |
| `comment` | `str` | required | What this node is for. Required. Stored in the scene file and read by other tools, so write it in English. Example: "Wall body, 20 x 4 x 1.2" |
| `name` | `str \| None` | `None` | Node name, showing its role, in English. Houdini picks one if omitted. |
| `parms` | `dict[str, ParmValue] \| None` | `None` | Parameters to set right after creation. Vectors can be given whole as a list; menus accept a token, label or index. Example: {"size": [2, 1, 2], "ty": 1.5, "type": "poly"} |
| `inputs` | `list[str \| None] \| None` | `None` | Node paths to plug into the inputs, in input order; null leaves a slot empty. Example: ["/obj/geo1/wall_body", null, "/obj/geo1/points"] |
| `report` | `bool` | `False` | If True, cooks and returns point/prim counts, bounding boxes and errors for the inputs (before) and the result (after). For a CHOP node, returns a channel summary instead (name, sample count, first/last, min/max, std). |
| `display` | `bool` | `False` | If True, moves the display and render flags to this node (for nodes with flags, such as SOPs). |

#### set_comment

```python
set_comment(path: str, comment: str)
```

Changes a node's comment.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `comment` | `str` | required | New comment. Stored in the scene, so write it in English. |

#### delete_node

```python
delete_node(path: str)
```

Deletes a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to delete. |

#### rename_node

```python
rename_node(path: str, name: str)
```

Renames a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | New name, showing its role, in English. |

#### set_parms

```python
set_parms(path: str, parms: dict[str, ParmValue])
```

Sets node parameters. Returns the values that actually went in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `parms` | `dict[str, ParmValue]` | required | Names and values. Example: {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"} |

#### connect_nodes

```python
connect_nodes(source: str, target: str, input_index: Port = 0, output_index: Port = 0)
```

Connects the output of source to an input of target. Ports are given by index or **name**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | Path of the output-side node. |
| `target` | `str` | required | Path of the input-side node. |
| `input_index` | `Port` | `0` | Input of target. A 0-based index or the input name (labels are accepted too). Examples: 1, "base_color", "input2" |
| `output_index` | `Port` | `0` | Output of source. An index or a name. MaterialX nodes usually use "out". |

#### disconnect_input

```python
disconnect_input(path: str, input_index: Port = 0)
```

Disconnects one input of a node, given by index or name.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `input_index` | `Port` | `0` | Input to disconnect. A 0-based index or the input name. Examples: 1, "base_color" |

#### set_flags

```python
set_flags(path: str, display: bool | None = None, render: bool | None = None, bypass: bool | None = None, template: bool | None = None)
```

Sets node flags. Only the ones given change.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `display` | `bool \| None` | `None` | Viewport display flag. |
| `render` | `bool \| None` | `None` | Render flag. |
| `bypass` | `bool \| None` | `None` | Bypass flag. |
| `template` | `bool \| None` | `None` | Template flag (grey reference display). |

#### set_node_lock

```python
set_node_lock(path: str, hard: bool | None = None, soft: bool | None = None)
```

Freezes a node's cook result (hard/soft lock). Parameter locks are lock_parm, HDA locks are set_hda_editable.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Nodes that support locks are usually SOPs. |
| `hard` | `bool \| None` | `None` | Sets or clears the hard lock. |
| `soft` | `bool \| None` | `None` | Sets or clears the soft lock. |

#### layout_children

```python
layout_children(path: str)
```

Lays out the nodes in a network neatly.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Network path. |

#### copy_node

```python
copy_node(path: str, parent: str | None = None, name: str | None = None)
```

Duplicates a node. Parameters and the internal network are copied too.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to copy. |
| `parent` | `str \| None` | `None` | Network to paste into. Defaults to the source's parent. |
| `name` | `str \| None` | `None` | New name, showing its role, in English. Houdini picks one if omitted. |

#### reorder_inputs

```python
reorder_inputs(path: str, order: list[int])
```

Reorders a node's inputs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `order` | `list[int]` | required | The new order, as current input numbers in the desired order. |

#### set_node_appearance

```python
set_node_appearance(path: str, color: list[float] | None = None, position: list[float] | None = None, shape: str | None = None)
```

Sets a node's color, position and shape in the network view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `color` | `list[float] \| None` | `None` | Three RGB values 0-1. Example: [0.9, 0.3, 0.3] |
| `position` | `list[float] \| None` | `None` | Two network view coordinates. Example: [3.0, -2.0] |
| `shape` | `str \| None` | `None` | Node shape name. Examples: circle, oval, rect, bulge, cloud |

#### get_selection

```python
get_selection()
```

The nodes the user has currently selected in the network view.

#### set_selection

```python
set_selection(paths: list[str] | None = None, pattern: str | None = None, root: str = '/obj', node_type: str | None = None, clear_existing: bool = True)
```

Changes the network view selection - by a list of paths, or picked by pattern and type.

| Argument | Type | Default | Description |
|---|---|---|---|
| `paths` | `list[str] \| None` | `None` | Paths of the nodes to select. An empty list selects nothing new (clears the selection). |
| `pattern` | `str \| None` | `None` | Node name pattern. `*` matches one level, `**` recurses. Examples: "*wall*", "**/*merlon*" |
| `root` | `str` | `'/obj'` | Network path where the pattern search starts. |
| `node_type` | `str \| None` | `None` | Filters the pattern matches by type as well. Version suffixes are ignored. Examples: box, copytopoints |
| `clear_existing` | `bool` | `True` | Clears the existing selection before selecting. |

### `parms`

Tools that inspect parameters.

#### list_parms

```python
list_parms(path: str, pattern: str = '*', changed_only: bool = False, names: list[str] | None = None, spare_only: bool = False, search: str | None = None, detailed: bool = False)
```

Lists a node's parameters with name, label, type and current value. The node comment is included.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `pattern` | `str` | `'*'` | Name wildcard, case-insensitive. Several patterns separated by spaces match if any one matches (OR). Examples: "size*", "t?", "*color* *pattern*" |
| `changed_only` | `bool` | `False` | If True, only parameters that differ from their defaults. |
| `names` | `list[str] \| None` | `None` | Parameter names to read. When given, pattern is ignored. Vector names (t) are accepted. |
| `spare_only` | `bool` | `False` | If True, only spare parameters. |
| `search` | `str \| None` | `None` | Words to look for in names, labels, folders and tooltips. Several separated by spaces (OR). Examples: "velocity", "sub step" |
| `detailed` | `bool` | `False` | If True, also returns each parameter's default, range, menu and help. |

#### parm_info

```python
parm_info(path: str, name: str)
```

Looks at one parameter in detail: default, range, menu items and kind, help, ramp keys.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. For vectors, the component name. Examples: sizex, type |

### `parmedit`

Tools that change parameters. They handle the parameters themselves, not values.

#### add_spare_parm

```python
add_spare_parm(path: str, kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator'], name: str, label: str, size: int = 1, default: Any = None, min_value: float | None = None, max_value: float | None = None, menu_items: list[str] | None = None, menu_labels: list[str] | None = None, string_type: Literal['regular', 'file', 'node', 'node_list'] = 'regular', help_text: str | None = None, folder: list[str] | None = None)
```

Adds a spare parameter to a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `kind` | `Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']` | required | float / int / string / toggle / menu / button / ramp_float / ramp_color / separator. |
| `name` | `str` | required | Internal name. Example: wall_height |
| `label` | `str` | required | Name shown in the UI, in English. Example: "Wall Height" |
| `size` | `int` | `1` | Number of components. Only meaningful for float/int/string. |
| `default` | `Any` | `None` | Default value. For vectors, give a list or one value to fill all components. |
| `min_value` | `float \| None` | `None` | Slider minimum. |
| `max_value` | `float \| None` | `None` | Slider maximum. |
| `menu_items` | `list[str] \| None` | `None` | Values to choose from, for the menu kind. |
| `menu_labels` | `list[str] \| None` | `None` | Display names of those values. |
| `string_type` | `Literal['regular', 'file', 'node', 'node_list']` | `'regular'` | For the string kind: regular / file (file path) / node (node path) / node_list. |
| `help_text` | `str \| None` | `None` | Parameter tooltip, in English. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in. Example: ["Controls"]. Created if missing. |

#### remove_spare_parm

```python
remove_spare_parm(path: str, name: str)
```

Removes a spare parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Name of the parameter to remove. For vectors, give the tuple name. |

#### link_parms

```python
link_parms(source: str, source_parm: str, target: str, target_parm: str, relative: bool = True)
```

Sets an expression so the target parameter follows the source parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | Path of the node providing the value. |
| `source_parm` | `str` | required | Parameter name on that node. |
| `target` | `str` | required | Path of the node receiving the value. |
| `target_parm` | `str` | required | Parameter name on that node. |
| `relative` | `bool` | `True` | If True, uses a relative path. |

#### lock_parm

```python
lock_parm(path: str, names: list[str], locked: bool = True)
```

Locks or unlocks parameters.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `names` | `list[str]` | required | Parameter names. Vectors by component name. Example: ["tx", "ty"] |
| `locked` | `bool` | `True` | True locks, False unlocks. |

#### revert_parm

```python
revert_parm(path: str, names: list[str] | None = None)
```

Reverts parameters to their defaults. Returns the values before reverting.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `names` | `list[str] \| None` | `None` | Names of the parameters to revert. If omitted, every non-default parameter. |

#### press_button

```python
press_button(path: str, name: str)
```

Presses a button parameter. Returns the node's errors and warnings afterwards.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Button parameter name. Examples: reload, execute |

#### set_ramp

```python
set_ramp(path: str, name: str, keys: list[dict[str, Any]], default_interp: RampInterp = 'linear')
```

Sets a ramp parameter from a whole list of keys. Returns the resulting ramp in the same shape.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Ramp parameter name. Examples: remap, ramp |
| `keys` | `list[dict[str, Any]]` | required | Key list. Example: [{"pos": 0, "value": 0}, {"pos": 1, "value": 1, "interp": "linear"}]. interp is constant / linear / catmull-rom / monotonecubic / bezier / bspline / hermite. |
| `default_interp` | `RampInterp` | `'linear'` | Interpolation used when a key has no interp. |

### `presets`

Node parameter presets - find and apply installed and user presets.

#### list_node_presets

```python
list_node_presets(path: str)
```

Names of the parameter presets for a node type, both installed and user-saved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Presets belong to the type, so any node of that type will do. |

#### apply_node_preset

```python
apply_node_preset(path: str, preset: str)
```

Applies a parameter preset to a node. Returns the parameters that changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `preset` | `str` | required | Preset name, exactly as list_node_presets gave it. Example: "LSystem Settings" |

### `transform`

Tools for node transforms and hierarchy.

#### get_transform

```python
get_transform(path: str)
```

Shows a node's transform in all four spaces.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. Example: /obj/castle |

#### set_transform

```python
set_transform(path: str, translate: list[float] | None = None, rotate: list[float] | None = None, scale: list[float] | None = None, space: Literal['parm', 'world'] = 'parm')
```

Sets an OBJ node's transform (t/r/s parameters). Only what is given changes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. |
| `translate` | `list[float] \| None` | `None` | Three position values. Example: [0, 2, 0] |
| `rotate` | `list[float] \| None` | `None` | Three rotation values (degrees). Example: [0, 45, 0] |
| `scale` | `list[float] \| None` | `None` | Three scale values. Example: [1, 2, 1] |
| `space` | `Literal['parm', 'world']` | `'parm'` | parm (set the parameters as given) or world (solve backwards from the final position). |

#### set_pivot

```python
set_pivot(path: str, pivot: list[float] | None = None, pivot_rotate: list[float] | None = None)
```

Sets the pivot for rotation and scale.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OBJ node path. |
| `pivot` | `list[float] \| None` | `None` | Three pivot values. Example: [0, 0, -1] |
| `pivot_rotate` | `list[float] \| None` | `None` | Three pivot orientation values (degrees). |

#### parent_node

```python
parent_node(path: str, parent: str, keep_position: bool = True)
```

Parents an OBJ node to another OBJ node. The child follows when the parent moves.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node that becomes the child. |
| `parent` | `str` | required | Path of the node that becomes the parent. |
| `keep_position` | `bool` | `True` | Keeps the visible position after parenting. |

#### unparent_node

```python
unparent_node(path: str, keep_position: bool = True)
```

Removes the parent in the OBJ hierarchy.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the node to detach. |
| `keep_position` | `bool` | `True` | Keeps the visible position after detaching. |

### `context`

Tools that read node trees and dependencies in one pass and build context from them.

#### node_references

```python
node_references(path: str, direction: Direction = 'uses', root: str = '/', depth: int = 6)
```

Shows a node's dependencies - what it uses (uses) and who uses it (used_by).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `direction` | `Direction` | `'uses'` | uses (what this node references) / used_by (what references this node) / both. |
| `root` | `str` | `'/'` | Range to scan when finding used_by. Default is the whole scene. |
| `depth` | `int` | `6` | How many levels to descend when finding used_by. |

### `explain`

Tool that explains one node in one call.

#### explain_node

```python
explain_node(path: str, max_help_chars: int = MAX_HELP)
```

A combined explanation of one node. Call this first to understand a node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. Example: /obj/castle/wall_body |
| `max_help_chars` | `int` | `MAX_HELP` | How many characters of the type help summary to include. |

### `analyze`

Tools that scan a whole network to find out what is going on.

#### network_overview

```python
network_overview(path: str = '/obj', depth: int = 1)
```

Shows at a glance what a network looks like. Call it when first looking at a scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | `'/obj'` | Network path. Examples: /obj, /obj/castle |
| `depth` | `int` | `1` | How many levels of subnetworks to follow. |

#### cook_chain

```python
cook_chain(path: str)
```

Shows what cooks, and in what order, to produce this node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the result node. Example: /obj/castle/OUT |

#### find_expensive_nodes

```python
find_expensive_nodes(root: str = '/', depth: int = 4, top: int = 15)
```

Finds which nodes eat time, **from measured values**.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. Default is the whole scene (/obj, /out, /stage ...). |
| `depth` | `int` | `4` | How many levels of subnetworks to follow. |
| `top` | `int` | `15` | How many of the slowest to show. |

#### scene_snapshot

```python
scene_snapshot(label: str, root: str = '/obj', depth: int = 3)
```

Takes a snapshot of the current state. Later, `diff_scene` shows what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `label` | `str` | required | Name to refer to this snapshot by. Example: "before_bevel" |
| `root` | `str` | `'/obj'` | Range to capture. |
| `depth` | `int` | `3` | How many levels of subnetworks to follow. |

#### diff_scene

```python
diff_scene(label: str, other: str | None = None)
```

Compares a snapshot with now (or with another snapshot) to see what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `label` | `str` | required | Name of the baseline snapshot. |
| `other` | `str \| None` | `None` | Name of the snapshot to compare with. If omitted, compares with the current scene. |

### `geometry`

Tools that inspect geometry - counts, bounding box, attributes, groups.

#### geometry_stats

```python
geometry_stats(path: str, output: int = 0, frame: float | None = None)
```

Point, primitive and vertex counts, counts per prim type, and the bounding box.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. Example: /obj/castle/castle_wall |
| `output` | `int` | `0` | Output port to read. Default 0. Used on nodes with several outputs (constraints on an RBD solver are 1). |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. The user's frame is not changed. |

#### list_attributes

```python
list_attributes(path: str, output: int = 0, frame: float | None = None)
```

Lists geometry attributes by class (point/prim/vertex/detail).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `output` | `int` | `0` | Output port to read. Default 0. Used on nodes with several outputs (constraints on an RBD solver are 1). |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

#### list_groups

```python
list_groups(path: str, output: int = 0, frame: float | None = None)
```

Lists geometry groups by type (point/prim/vertex/edge) with member counts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

#### attribute_values

```python
attribute_values(path: str, name: str, owner: Owner = 'point', count: int = 10, start: int = 0, output: int = 0, frame: float | None = None)
```

Reads a few attribute values. Point positions are name="P".

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `name` | `str` | required | Attribute name. Examples: P, Cd, name |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. UVs are usually vertex. |
| `count` | `int` | `10` | How many to read. At most 200. Ignored for detail, which has only one. |
| `start` | `int` | `0` | Index of the first element to read. |
| `output` | `int` | `0` | Output port to read. Default 0. Used on nodes with several outputs (constraints on an RBD solver are 1). |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

### `geostats`

Geometry analysis - distribution statistics, group members, prim intrinsics, trends over time.

#### attrib_stats

```python
attrib_stats(path: str, name: str, owner: Owner = 'point', bins: int = 16, output: int = 0, frame: float | None = None)
```

Returns statistics on the distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `name` | `str` | required | Attribute name. Examples: P, N, Cd, pscale, v |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. |
| `bins` | `int` | `16` | Number of histogram bins. At most 64. |
| `output` | `int` | `0` | Output port to read. Default 0. For data on output 1, such as the constraints of an RBD solver. |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

#### group_members

```python
group_members(path: str, group_name: str, group_type: GroupType = 'point', max_ranges: int = 50, output: int = 0, frame: float | None = None)
```

Returns what a group contains. Consecutive numbers are folded into ranges such as "12-340".

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `group_name` | `str` | required | Group name. |
| `group_type` | `GroupType` | `'point'` | point / prim / edge / vertex. |
| `max_ranges` | `int` | `50` | Maximum number of ranges to return. At most 100. |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

#### prim_intrinsics

```python
prim_intrinsics(path: str, prim_number: int = 0, names: list[str] | None = None, output: int = 0, frame: float | None = None)
```

Reads a primitive's intrinsics - area, volume, the transform of packed geometry and so on.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `prim_number` | `int` | `0` | Number of the primitive to look at. |
| `names` | `list[str] \| None` | `None` | Names of the intrinsics to read. If omitted, all (at most 60). |
| `output` | `int` | `0` | Output port to read. Default 0. |
| `frame` | `float \| None` | `None` | Cooks and reads this frame. Defaults to the current frame. |

#### geometry_over_time

```python
geometry_over_time(path: str, frames: list[float], attribs: list[str] | None = None, output: int = 0)
```

Shows element counts, bounding box, attribute ranges and NaN trends across several frames in one call.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path, or an OBJ node whose display SOP is read. |
| `frames` | `list[float]` | required | Frames to look at. At most 48. Example: [1, 12, 24, 48] |
| `attribs` | `list[str] \| None` | `None` | Attributes whose ranges to show. Default ["v"] (if present). Example: ["v", "pscale", "density"] |
| `output` | `int` | `0` | Output port to read. Default 0. |

### `cache`

Tools that write disk caches, check their status and clear them.

#### write_cache

```python
write_cache(source: str, comment: str, file_path: str | None = None, frame_start: float | None = None, frame_end: float | None = None, name: str | None = None, background: bool = False)
```

Bakes geometry to a disk cache (File Cache SOP), then checks that the files were written.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path to bake, or the path of an existing cache node. |
| `comment` | `str` | required | What this cache is. Required. Stored in the scene, so in English. Example: "Baked wall geometry, 1.2M points" |
| `file_path` | `str \| None` | `None` | File path to write. If omitted, Houdini picks one under $HIP/geo. |
| `frame_start` | `float \| None` | `None` | Start frame. If omitted, only the current frame. |
| `frame_end` | `float \| None` | `None` | End frame. |
| `name` | `str \| None` | `None` | Node name to use when creating one, showing its role, in English. |
| `background` | `bool` | `False` | If True, hands a scene snapshot to a separate hython process to bake. Use it for long ranges, which hit the 120-second main-thread limit in the foreground. The scene must have been saved once, and the user's scene file is not overwritten. This call does not wait for completion; check with job_status(job) or cache_status. |

#### list_caches

```python
list_caches(root: str = '/', depth: int = 5)
```

Finds every cache node in the scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. |
| `depth` | `int` | `5` | How many levels of subnetworks to follow. |

#### cache_status

```python
cache_status(path: str)
```

Shows whether a cache exists and whether it is stale.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Cache node path. |

#### clear_cache

```python
clear_cache(path: str | None = None, memory: bool = True, delete_files: bool = False)
```

Clears caches. Memory and disk are handled separately.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Path of the cache node whose disk files are deleted. Used with delete_files. |
| `memory` | `bool` | `True` | Clears Houdini's memory cache. |
| `delete_files` | `bool` | `False` | **Permanently deletes** the disk files of the cache that path points to. |

### `rop`

Run ROPs - one generic tool plus the helpers the packs share.

#### run_rop

```python
run_rop(path: str, frame_range: list[float] | None = None, background: bool = False, output: str | None = None, inspect_outputs: bool = True, ignore_inputs: bool = False)
```

Runs a ROP and opens the output files to verify them. Works for any type - caches, renders, exports.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | ROP node path. Examples: /out/wall_geo_rop, /stage/usdrender_rop1 |
| `frame_range` | `list[float] \| None` | `None` | [start, end] or [start, end, step]. If omitted, the range set on the ROP. It also stays in the ROP's f1/f2 parameters so a person can rerun the same range. |
| `background` | `bool` | `False` | If True, bakes in a separate process and does not wait for completion. |
| `output` | `str \| None` | `None` | Overrides the output path. Set verbatim (variables such as $HIP and $F4 can be used). |
| `inspect_outputs` | `bool` | `True` | Opens the output files afterwards and summarizes their contents. |
| `ignore_inputs` | `bool` | `False` | If True, runs only this ROP and skips ROPs wired into its inputs. |

### `jobs`

Background job status and cancellation - seen in one place, whichever pack launched the job.

#### job_status

```python
job_status(job: str | None = None, pack: str | None = None)
```

Status of background jobs (ROPs, caches, renders, sims, TOP cooks): whether finished, percent done, whether files were written.

| Argument | Type | Default | Description |
|---|---|---|---|
| `job` | `str \| None` | `None` | Job id. Example: houdini_mcp_base-1a2b3c4d. If omitted, a list. |
| `pack` | `str \| None` | `None` | Filters the list to jobs from this pack. Example: houdini_mcp_render |

#### cancel_job

```python
cancel_job(job: str)
```

Cancels a background job, whichever pack launched it - ROPs, caches, renders (start_render), TOP cooks.

| Argument | Type | Default | Description |
|---|---|---|---|
| `job` | `str` | required | Job id returned by the background tool. Example: houdini_mcp_render-1a2b3c4d. If unknown, list them with job_status(). |

### `viewport`

Tools that look at and control the viewport.

#### viewport_snapshot

```python
viewport_snapshot(width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT, frame: float | None = None, crop_to_camera: bool = False)
```

Captures the current viewport and returns it as an image.

| Argument | Type | Default | Description |
|---|---|---|---|
| `width` | `int` | `DEFAULT_WIDTH` | Width in pixels. |
| `height` | `int` | `DEFAULT_HEIGHT` | Height in pixels. |
| `frame` | `float \| None` | `None` | Frame to capture. Defaults to the current frame. |
| `crop_to_camera` | `bool` | `False` | Crops outside the camera mask. Only meaningful when looking through a camera. |

#### viewport_sequence

```python
viewport_sequence(frames: list[float], columns: int = 4, tile_width: int = 480, tile_height: int = 270)
```

Captures several frames into one image. For seeing what happens over time.

| Argument | Type | Default | Description |
|---|---|---|---|
| `frames` | `list[float]` | required | Frames to capture. At most 16. Example: [1, 12, 20, 24, 36, 48] |
| `columns` | `int` | `4` | Number of tiles per row. |
| `tile_width` | `int` | `480` | Width of one tile in pixels. |
| `tile_height` | `int` | `270` | Height of one tile in pixels. |

#### frame_node

```python
frame_node(path: str | None = None)
```

Frames the viewport on a specific node's geometry, or on the whole scene when path is empty.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | SOP or OBJ node path. Examples: /obj/castle/castle_wall, /obj/castle. If omitted, frames the whole scene (Frame All). |

#### viewport_info

```python
viewport_info()
```

The current viewport's name, size, camera state and current view (pivot, distance, azimuth, elevation).

#### set_viewport_camera

```python
set_viewport_camera(path: str | None = None, lock: bool = False)
```

Looks through a camera in the viewport. Used to check what the render actually captures.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Camera node path or USD camera prim path. Examples: /obj/shot_cam, /cameras/shot_cam |
| `lock` | `bool` | `False` | If True, locks the view to the camera so the view does not move by accident. |

#### set_viewport_direction

```python
set_viewport_direction(direction: Direction = 'persp')
```

Switches the viewport to a fixed orthographic direction (top/front/...) or the persp/uv view. For free angles use set_view.

| Argument | Type | Default | Description |
|---|---|---|---|
| `direction` | `Direction` | `'persp'` | top / bottom / front / back / left / right / persp / uv |

#### set_viewport_display

```python
set_viewport_display(shading: Shading | None = None, ghost_others: bool = False, point_numbers: bool | None = None, prim_numbers: bool | None = None, vertex_numbers: bool | None = None, point_markers: bool | None = None, point_normals: bool | None = None, prim_normals: bool | None = None, vertex_normals: bool | None = None, backfaces: bool | None = None)
```

Sets how the viewport draws geometry: shading and number, normal and backface display.

| Argument | Type | Default | Description |
|---|---|---|---|
| `shading` | `Shading \| None` | `None` | wire / wire_ghost / hidden_line / hidden_line_ghost / flat / flat_wire / smooth / smooth_wire / bbox. Unchanged if omitted. |
| `ghost_others` | `bool` | `False` | Draws objects not being worked on as semi-transparent. |
| `point_numbers` | `bool \| None` | `None` | Show point numbers. |
| `prim_numbers` | `bool \| None` | `None` | Show primitive numbers. |
| `vertex_numbers` | `bool \| None` | `None` | Show vertex numbers. |
| `point_markers` | `bool \| None` | `None` | Show point markers. |
| `point_normals` | `bool \| None` | `None` | Show point normals. |
| `prim_normals` | `bool \| None` | `None` | Show primitive (face) normals. |
| `vertex_normals` | `bool \| None` | `None` | Show vertex normals. |
| `backfaces` | `bool \| None` | `None` | Shows back faces in a different color (to find flipped faces). |

#### set_view

```python
set_view(azimuth: float = 45.0, elevation: float = 30.0, distance: float | None = None, target: str | list[float] | None = None)
```

Sets the free view by angles, distance and look-at target. Creates no camera node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `azimuth` | `float` | `45.0` | Azimuth seen from above (degrees). 0 looks from the +Z side (front), 90 from the +X side. |
| `elevation` | `float` | `30.0` | Elevation (degrees). Positive looks down from above. -89 to 89. |
| `distance` | `float \| None` | `None` | Distance to the target. If omitted, chosen from the target's size. |
| `target` | `str \| list[float] \| None` | `None` | Node path to look at (SOP/OBJ) or [x, y, z]. If omitted, the current pivot. |

#### set_viewport_renderer

```python
set_viewport_renderer(name: str | None = None)
```

Changes the viewport's Hydra renderer. If the name is omitted, lists the available ones.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Renderer name. If omitted, returns only the current one and the available ones. |

#### list_panes

```python
list_panes()
```

The pane tabs currently open. Shows what the user is looking at.

#### set_current_network

```python
set_current_network(path: str)
```

Changes the network the network editor shows.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Network path to open. Example: /obj/castle |

### `video`

Video tools - bake frames into one video, and put two sources side by side to compare them.

#### make_video

```python
make_video(output: str, source: str | None = None, start: float | None = None, end: float | None = None, fps: float = 24.0, width: int = 1280, height: int = 720, camera: str | None = None, label: str | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

Bakes a camera OpenGL render or an image sequence into one video, then reads it back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `output` | `str` | required | Video path to write. .mp4 / .mov / .mkv / .webm. Variables such as $HIP can be used. |
| `source` | `str \| None` | `None` | If omitted, renders through an OpenGL ROP (`/out/<name>_flipbook`) with camera. An image sequence is a path containing a frame token, such as `$HIP/render/beauty.$F4.exr` or `.../frame.%04d.png`. Given a video file (.mp4 and so on), only the label is added and it is re-encoded. |
| `start` | `float \| None` | `None` | Start frame. For the OpenGL render, defaults to the playbar start. For a sequence, if both start and end are omitted, every existing file is used. |
| `end` | `float \| None` | `None` | End frame (inclusive). |
| `fps` | `float` | `24.0` | Frames per second. |
| `width` | `int` | `1280` | Width in pixels of the OpenGL render. Sequences keep their original size. |
| `height` | `int` | `720` | Height in pixels of the OpenGL render. |
| `camera` | `str \| None` | `None` | Camera for the OpenGL render. Example: /obj/shot_cam. If omitted, the camera the viewport is looking through (GUI). With no camera, lists the scene's cameras and stops. |
| `label` | `str \| None` | `None` | Text to put at the top left. Example: "flag loop - after relax" |
| `font_file` | `str \| None` | `None` | Label font (.ttf/.ttc/.otf). If omitted, ffmpeg's default font for Latin text, or an OS Korean font when the label contains Hangul. |
| `exposure` | `float` | `0.0` | Exposure (stops) added to linear images such as EXR and HDR. Not applied to other images. |
| `crf` | `int` | `18` | Quality. Lower is better and gives larger files. At 18 differences are hard to see. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

#### compare_videos

```python
compare_videos(a: str, b: str, output: str, label_a: str | None = 'A', label_b: str | None = 'B', layout: Literal['horizontal', 'vertical'] = 'horizontal', start: float | None = None, end: float | None = None, fps: float = 24.0, size: int | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

Bakes an A/B comparison video with two sources side by side (or stacked), then reads it back to verify.

| Argument | Type | Default | Description |
|---|---|---|---|
| `a` | `str` | required | Left (top) source. A video file or an image sequence path with a `$F4` or `%04d` frame token. |
| `b` | `str` | required | Right (bottom) source. Same format as a. |
| `output` | `str` | required | Video path to write. .mp4 / .mov / .mkv / .webm. |
| `label_a` | `str \| None` | `'A'` | Text to put on a. An empty string or None adds none. Example: "before" |
| `label_b` | `str \| None` | `'B'` | Text to put on b. Example: "after relax x80" |
| `layout` | `Literal['horizontal', 'vertical']` | `'horizontal'` | "horizontal" (side by side) or "vertical" (stacked). |
| `start` | `float \| None` | `None` | Start frame for image sequence sources. Not used for video file sources. If omitted, every existing file. |
| `end` | `float \| None` | `None` | End frame (inclusive) for image sequence sources. |
| `fps` | `float` | `24.0` | Frames per second. Image sequences are read at this rate and the result is written at it. |
| `size` | `int \| None` | `None` | Common height for horizontal, common width for vertical (pixels). If omitted, the smaller of the two sources. |
| `font_file` | `str \| None` | `None` | Label font (.ttf/.ttc/.otf). If omitted, ffmpeg's default font for Latin text, or an OS Korean font when the label contains Hangul. |
| `exposure` | `float` | `0.0` | Exposure (stops) added to linear image sources such as EXR and HDR. |
| `crf` | `int` | `18` | Quality. Lower is better and gives larger files. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

### `visualize`

Tools for attribute visualizers.

#### visualize_attribute

```python
visualize_attribute(attribute: str, label: str, name: str | None = None, geometry_class: Literal['vertex', 'point', 'primitive', 'detail', 'auto'] = 'point', color_mode: Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom'] = 'attribramped', range_mode: Literal['auto', 'min-max', 'center-width'] = 'auto', min_value: float | None = None, max_value: float | None = None)
```

Shows an attribute as color in the viewport.

| Argument | Type | Default | Description |
|---|---|---|---|
| `attribute` | `str` | required | Name of the attribute to show. Examples: Cd, density, cluster |
| `label` | `str` | required | Name shown in the viewport toolbar. Write it in English. |
| `name` | `str \| None` | `None` | Internal name. Defaults to the attribute name. |
| `geometry_class` | `Literal['vertex', 'point', 'primitive', 'detail', 'auto']` | `'point'` | vertex / point / primitive / detail / auto. Must match the class the attribute actually lives on, or no color appears. |
| `color_mode` | `Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom']` | `'attribramped'` | attribasis (vector used directly as color) / attribramped (ramp) / constant / random / attribrandom |
| `range_mode` | `Literal['auto', 'min-max', 'center-width']` | `'auto'` | auto / min-max / center-width |
| `min_value` | `float \| None` | `None` | Lower bound when range_mode is min-max. |
| `max_value` | `float \| None` | `None` | Upper bound when range_mode is min-max. |

#### list_visualizers

```python
list_visualizers()
```

Lists the scene-wide visualizers.

#### set_visualizer_active

```python
set_visualizer_active(name: str, active: bool = True)
```

Turns a visualizer on or off.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Visualizer name. |
| `active` | `bool` | `True` | Whether to turn it on. |

#### remove_visualizer

```python
remove_visualizer(name: str)
```

Removes a visualizer.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Visualizer name. |

### `nodetypes`

Tools that look into node types before creating nodes.

#### list_node_types

```python
list_node_types(category: str = 'Sop', pattern: str = '*', query: str | None = None, offset: int = 0, limit: int = MAX_TYPES, parent: str | None = None, include_hidden: bool = False, match: QueryMode = 'any')
```

Finds the node types available in a category. Call it first when you do not know which node to use.

| Argument | Type | Default | Description |
|---|---|---|---|
| `category` | `str` | `'Sop'` | Sop / Object / Dop / Cop / Top / Chop / Driver / Lop / Vop and so on. If wrong, lists the valid ones. Ignored when parent is given. |
| `pattern` | `str` | `'*'` | Wildcard on name or label, case-insensitive. |
| `query` | `str \| None` | `None` | Keywords for what you want to do. Several separated by spaces. |
| `offset` | `int` | `0` | Index of the first result to return. If truncated, increase offset to see the next page. |
| `limit` | `int` | `MAX_TYPES` | How many to return at once. At most 200. |
| `parent` | `str \| None` | `None` | Network path where the node will be created. Example: /obj/geo1 -> Sop |
| `include_hidden` | `bool` | `False` | Includes hidden and deprecated nodes. |
| `match` | `QueryMode` | `'any'` | Whether a result must contain any or all of the query keywords. |

#### node_type_info

```python
node_type_info(category: str, type_name: str, parm_pattern: str = '*', detailed: bool = False, include_help: HelpPart = 'summary', search: str | None = None)
```

Shows a type's parameters, inputs/outputs and help before creating the node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `category` | `str` | required | Sop / Object / Dop / Vop / Cop and so on. |
| `type_name` | `str` | required | Node type name. Examples: tube, copytopoints::2.0, mtlxstandard_surface, worleynoise |
| `parm_pattern` | `str` | `'*'` | Parameter name wildcard; several can be separated by spaces. Example: "rad* height cols". Default is all. |
| `detailed` | `bool` | `False` | If True, also returns menu items, ranges, tooltips and conditional enable expressions (DisableWhen). |
| `include_help` | `HelpPart` | `'summary'` | none / summary (summary and tags) / parms (parameter descriptions) / inputs (input/output descriptions) / all. |
| `search` | `str \| None` | `None` | Words to look for in parameter names, labels, folders and help. Several separated by spaces (OR). Examples: "velocity", "substep" |

### `catalog`

Which packs and tools exist - the tool catalogue.

#### list_packs

```python
list_packs(pack: str | None = None)
```

Lists the loaded tool packs, their tool names and the modules that failed to load.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pack` | `str \| None` | `None` | Only this pack. Example: houdini_mcp_sop. All if omitted. |

#### describe_tool

```python
describe_tool(name: str)
```

Shows one tool's full description, argument schema, owning pack and whether it is undoable.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Tool name. Example: create_node |

### `scene`

Tools that save and open scene files.

#### save_scene

```python
save_scene(path: str | None = None, overwrite: bool = False)
```

Saves the scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | Path to save to. Defaults to the current scene path. |
| `overwrite` | `bool` | `False` | True to overwrite an existing file. |

#### load_scene

```python
load_scene(path: str, discard_changes: bool = False)
```

Opens a scene file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | .hip / .hipnc / .hiplc path to open. |
| `discard_changes` | `bool` | `False` | Discards unsaved changes and opens. |

#### new_scene

```python
new_scene(discard_changes: bool = False)
```

Clears the scene and starts fresh.

| Argument | Type | Default | Description |
|---|---|---|---|
| `discard_changes` | `bool` | `False` | Discards unsaved changes. |

#### set_frame_range

```python
set_frame_range(start: float, end: float, current: float | None = None)
```

Sets the playbar frame range.

| Argument | Type | Default | Description |
|---|---|---|---|
| `start` | `float` | required | Start frame. |
| `end` | `float` | required | End frame. |
| `current` | `float \| None` | `None` | Current frame. Unchanged if omitted. |

### `deps`

What the scene depends on — listing, collecting, path remapping.

#### list_dependencies

```python
list_dependencies(kinds: Sequence[str] | None = None, missing_only: bool = False, include_outputs: bool = False, limit: int = MAX_LISTED, check: Literal['none', 'portability'] = 'none')
```

Lists every external file the scene references and checks that each exists. Also judges portability.

| Argument | Type | Default | Description |
|---|---|---|---|
| `kinds` | `Sequence[str] \| None` | `None` | Filters by hou.fileType name: Geometry / Image / Otl / Usd / Alembic / Fbx / Hip / Directory / Any and so on. All if omitted. For textures only, ["Image"]. |
| `missing_only` | `bool` | `False` | If True, only missing files. |
| `include_outputs` | `bool` | `False` | If True, output path parameters are included too. |
| `limit` | `int` | `MAX_LISTED` | Maximum number of entries in the list. Totals cover everything. |
| `check` | `Literal['none', 'portability']` | `'none'` | none (list only) / portability (portability verdict and how to fix it). |

#### collect_dependencies

```python
collect_dependencies(target_dir: str, kinds: Sequence[str] | None = None, overwrite: bool = False, relink: bool = False, dry_run: bool = True)
```

Gathers the files the scene uses into one directory, and optionally points the scene at them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target_dir` | `str` | required | Directory to gather into. Created if missing. |
| `kinds` | `Sequence[str] \| None` | `None` | Filters by hou.fileType name. If omitted, every input reference such as images, geometry and HDAs. |
| `overwrite` | `bool` | `False` | Overwrites files of the same name already in the target directory. |
| `relink` | `bool` | `False` | If True, rewrites the scene's parameters to the new paths after copying. Sequence tokens ($F4, <UDIM>) are preserved. |
| `dry_run` | `bool` | `True` | If True (default), copies nothing and returns only the plan. |

#### remap_paths

```python
remap_paths(find: str, replace: str, kinds: Sequence[str] | None = None, dry_run: bool = True)
```

Replaces part of file reference paths. Used when moving a scene to another machine.

| Argument | Type | Default | Description |
|---|---|---|---|
| `find` | `str` | required | String to find. Part of a path is enough. |
| `replace` | `str` | required | Replacement string. Houdini variables such as $HIP can be used as-is. |
| `kinds` | `Sequence[str] \| None` | `None` | Filters by hou.fileType name. All if omitted. |
| `dry_run` | `bool` | `True` | If True (default), changes nothing and returns only the plan. |

### `takes`

Tools for takes.

#### list_takes

```python
list_takes(name: str | None = None)
```

Lists the scene's takes and which one is current. Given a name, shows the parameters that take holds.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Take name. When given, returns the parameters (node, name, value) held in that take. |

#### create_take

```python
create_take(name: str, parent: str | None = None, set_current: bool = True)
```

Creates a take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | New take name, in English. Example: "night_lighting" |
| `parent` | `str \| None` | `None` | Parent take name. Defaults to the current take. |
| `set_current` | `bool` | `True` | Switches to this take after creating it. |

#### set_current_take

```python
set_current_take(name: str)
```

Changes the current take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Name of the take to switch to. |

#### delete_take

```python
delete_take(name: str, recurse: bool = False)
```

Deletes a take. Parameter values that existed only in that take are lost.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Name of the take to delete. |
| `recurse` | `bool` | `False` | Also deletes child takes. |

#### take_include

```python
take_include(name: str, path: str, parms: list[str] | None = None, include: bool = True)
```

Chooses which parameters vary separately in this take.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Take name. |
| `path` | `str` | required | Node path. |
| `parms` | `list[str] \| None` | `None` | Names of the parameters to include. If omitted, every non-default parameter. |
| `include` | `bool` | `True` | If False, removes them from the take again. |

### `diagnose`

Tools that find out what went wrong.

#### node_errors

```python
node_errors(path: str)
```

Only reads one node's errors and warnings. Does not cook - the lightest check.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |

#### find_error_nodes

```python
find_error_nodes(root: str = '/', depth: int = 4)
```

Finds nodes with errors or warnings within a range. Call it first when the scene looks wrong and you do not know where.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/'` | Path to start scanning from. Examples: "/", "/obj/castle", "/stage" |
| `depth` | `int` | `4` | How many levels of subnetworks to follow. |

#### cook_node

```python
cook_node(path: str, force: bool = False, cook: bool = True)
```

Cooks a node to confirm it actually computes. With cook=False, only reads the cook state without cooking.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `force` | `bool` | `False` | Recooks even nodes that are already cooked. |
| `cook` | `bool` | `True` | If False, does not cook and only reads the current state (cook count, time taken, errors). |

#### delete_unused

```python
delete_unused(parent: str, keep: list[str] | None = None, dry_run: bool = True)
```

Finds nodes that do not contribute to the result and deletes them when dry_run=False. By default it only lists them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network path to clean up. Example: /obj/castle |
| `keep` | `list[str] \| None` | `None` | Names of nodes to always keep. |
| `dry_run` | `bool` | `True` | If True (default), deletes nothing and returns only the list. Check it, then call again with False. |

### `anim`

Tools that put expressions and keyframes on parameters.

#### get_expression

```python
get_expression(path: str, name: str)
```

Reads the expression set on a parameter.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |

#### set_expression

```python
set_expression(path: str, name: str, expression: str, language: Language = 'hscript')
```

Sets an expression on a parameter.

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

Removes a parameter's expression and keyframes and returns it to a plain value. **Key animation is deleted too.**

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |
| `keep_value` | `bool` | `True` | Keeps the value the expression produced at the current frame. |

#### set_keyframes

```python
set_keyframes(path: str, keys: list[dict[str, Any]])
```

Sets several keyframes at once. Multiple parameters and frames are grouped into one Undo.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `keys` | `list[dict[str, Any]]` | required | Key list. At most 500. parm and frame are required in each entry. |

#### get_keyframes

```python
get_keyframes(path: str, name: str)
```

A parameter's keyframe list.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |

#### delete_keyframes

```python
delete_keyframes(path: str, name: str, start: float | None = None, end: float | None = None)
```

Deletes keyframes. Given a range, only that span.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |
| `name` | `str` | required | Parameter name. |
| `start` | `float \| None` | `None` | Start frame of the span to delete. All if omitted. |
| `end` | `float \| None` | `None` | End frame of the span to delete. |

#### list_animated_parms

```python
list_animated_parms(path: str)
```

Finds the parameters on a node that have keyframes or expressions.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path. |

### `execute`

Escape hatch for what the tools cannot do.

#### run_python

```python
run_python(code: str, comment: str)
```

Runs Python inside Houdini. Use it only when no dedicated tool can do the job.

| Argument | Type | Default | Description |
|---|---|---|---|
| `code` | `str` | required | Python code to run. |
| `comment` | `str` | required | What it does and why. Logged together with the code. Required. |
