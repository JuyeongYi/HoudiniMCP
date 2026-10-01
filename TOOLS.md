# Houdini MCP tool catalog

> Generated from the tool docstrings and signatures by `scripts/gen_pack_readmes.py`.
> Do not edit by hand: regenerate with `python scripts/gen_pack_readmes.py`.
> `--check` (and `tests/core/test_tools_catalog.py`) fail when this file is stale or a tool
> name appears twice.
>
> **Before adding a tool, search this file for the same concept.** Packs do not know each
> other's code, so this catalog is where duplicates show up. One concept, one tool.

Summaries are the first docstring paragraph. Argument docs and signatures with defaults are
in each pack README.

| Pack | Tools | Load |
|---|---|---|
| [houdini_mcp_base](#houdini_mcp_base) | 107 | default |
| [houdini_mcp](#houdini_mcp) | 4 | default |
| [houdini_mcp_chop](#houdini_mcp_chop) | 12 | default |
| [houdini_mcp_cop](#houdini_mcp_cop) | 4 | default |
| [houdini_mcp_dop](#houdini_mcp_dop) | 19 | default |
| [houdini_mcp_dop_rbd](#houdini_mcp_dop_rbd) | 3 | default |
| [houdini_mcp_groom](#houdini_mcp_groom) | 3 | default |
| [houdini_mcp_hda](#houdini_mcp_hda) | 24 | default |
| [houdini_mcp_io](#houdini_mcp_io) | 10 | default |
| [houdini_mcp_lop](#houdini_mcp_lop) | 27 | default |
| [houdini_mcp_mat](#houdini_mcp_mat) | 13 | default |
| [houdini_mcp_render](#houdini_mcp_render) | 10 | default |
| [houdini_mcp_rig](#houdini_mcp_rig) | 25 | default |
| [houdini_mcp_sop](#houdini_mcp_sop) | 29 | default |
| [houdini_mcp_top](#houdini_mcp_top) | 5 | default |
| [houdini_mcp_vex](#houdini_mcp_vex) | 9 | default |
| [houdini_mcp_example](#houdini_mcp_example) | 1 | optional (`.json.example`) |
| [houdini_mcp_jev_judge](#houdini_mcp_jev_judge) | 4 | optional (`.json.example`) |

## houdini_mcp_base

[README](houdini_mcp_base/README.md) · 107 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `scene_info` | `info` | Current scene file, save state, FPS, frame range, Houdini version and license. Call at the start of a task. |  |  |
| `list_children` | `info` | List the child nodes of a network with their comments. | `path: str` |  |
| `node_info` | `info` | One node's type, parent, child count, flags, connections and input/output ports. | `path: str`<br>`include_parameters: bool` |  |
| `find_nodes` | `info` | Find nodes by pattern, with their comments. | `pattern: str`<br>`root: str` |  |
| `network_graph` | `info` | Nodes and connections of a network in one call, optionally with indirect references. | `path: str`<br>`depth: int`<br>`include_references: bool` |  |
| `create_node` | `edit` | Create a node in a network, optionally setting parameters, wiring inputs and reporting the result in one call. | `parent: str`<br>`node_type: str`<br>`comment: str`<br>`name: str \| None`<br>`parms: dict[str, ParmValue] \| None`<br>`inputs: list[str \| None] \| None`<br>`report: bool`<br>`display: bool` |  |
| `set_comment` | `edit` | Change a node's comment. Update it whenever the node's role changes. | `path: str`<br>`comment: str` |  |
| `delete_node` | `edit` | Delete a node. | `path: str` |  |
| `rename_node` | `edit` | Rename a node. Pick a name that shows its role; defaults like box1, geo2 make the graph unreadable. | `path: str`<br>`name: str` |  |
| `set_parms` | `edit` | Set node parameters and return the values actually applied. | `path: str`<br>`parms: dict[str, ParmValue]`<br>`run_callbacks: bool` |  |
| `connect_nodes` | `edit` | Connect source's output to target's input. Ports are given by index or **name**. | `source: str`<br>`target: str`<br>`input_index: Port`<br>`output_index: Port` |  |
| `disconnect_input` | `edit` | Disconnect one input of a node, by index or name. | `path: str`<br>`input_index: Port` |  |
| `set_flags` | `edit` | Set node flags. Only the ones passed change. | `path: str`<br>`display: bool \| None`<br>`render: bool \| None`<br>`bypass: bool \| None`<br>`template: bool \| None` |  |
| `set_node_lock` | `edit` | Freeze a node's cook result (hard/soft lock). Parameter locking is lock_parm; HDA locking is set_hda_editable (hda package). | `path: str`<br>`hard: bool \| None`<br>`soft: bool \| None` |  |
| `layout_children` | `edit` | Auto-arrange the nodes in a network. Nodes created by tools overlap, so call this once after building. | `path: str` |  |
| `copy_node` | `edit` | Duplicate a node, including its parameters and internal network. | `path: str`<br>`parent: str \| None`<br>`name: str \| None` |  |
| `reorder_inputs` | `edit` | Reorder a node's inputs. Use it on nodes where input order affects the result, such as merge. | `path: str`<br>`order: list[int]` |  |
| `set_node_appearance` | `edit` | Set a node's color, position and shape in the network view. | `path: str`<br>`color: list[float] \| None`<br>`position: list[float] \| None`<br>`shape: str \| None` |  |
| `get_selection` | `edit` | Nodes the user currently has selected in the network view. |  |  |
| `set_selection` | `edit` | Change the network-view selection, by path list or by pattern/type. | `paths: list[str] \| None`<br>`pattern: str \| None`<br>`root: str`<br>`node_type: str \| None`<br>`clear_existing: bool` |  |
| `create_network` | `build` | Create several nodes with their parameters and wiring in one atomic call. | `parent: str`<br>`nodes: list[dict[str, Any]]`<br>`dry_run: bool`<br>`layout: bool`<br>`report: bool` |  |
| `list_parms` | `parms` | List a node's parameters with name, label, type and current value, plus the node comment. | `path: str`<br>`pattern: str`<br>`changed_only: bool`<br>`names: list[str] \| None`<br>`spare_only: bool`<br>`search: str \| None`<br>`detailed: bool` |  |
| `parm_info` | `parms` | One parameter in detail: default, range, menu items and kind, help, ramp keys. | `path: str`<br>`name: str` |  |
| `add_spare_parm` | `parmedit` | Add a spare parameter to a node. | `path: str`<br>`kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']`<br>`name: str`<br>`label: str`<br>`size: int`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`menu_items: list[str] \| None`<br>`menu_labels: list[str] \| None`<br>`string_type: Literal['regular', 'file', 'node', 'node_list']`<br>`help_text: str \| None`<br>`folder: list[str] \| None` |  |
| `remove_spare_parm` | `parmedit` | Remove a spare parameter. Only spare parameters can be removed, not the node's built-in ones. | `path: str`<br>`name: str` |  |
| `link_parms` | `parmedit` | Set an expression so the target parameter follows the source parameter. | `source: str`<br>`source_parm: str`<br>`target: str`<br>`target_parm: str`<br>`relative: bool` |  |
| `lock_parm` | `parmedit` | Lock or unlock parameters. | `path: str`<br>`names: list[str]`<br>`locked: bool` |  |
| `revert_parm` | `parmedit` | Revert parameters to their defaults, returning the previous values. | `path: str`<br>`names: list[str] \| None` |  |
| `press_button` | `parmedit` | Press a button parameter and return the node's errors and warnings afterwards. | `path: str`<br>`name: str` |  |
| `set_ramp` | `parmedit` | Set a whole ramp parameter from a key list and return the resulting ramp in the same shape. | `path: str`<br>`name: str`<br>`keys: list[dict[str, Any]]`<br>`default_interp: Literal['constant', 'linear', 'catmull-rom', 'monotonecubic', 'bezier', 'bspline', 'hermite']` |  |
| `list_node_presets` | `presets` | Names of the parameter presets belonging to a node type, shipped and user-saved. | `path: str` |  |
| `apply_node_preset` | `presets` | Apply a parameter preset to a node and return the parameters it changed. | `path: str`<br>`preset: str` |  |
| `get_transform` | `transform` | Read a node's transform in all four spaces. | `path: str` |  |
| `set_transform` | `transform` | Set an OBJ node's transform (t/r/s parameters). Only the values you pass change. | `path: str`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`scale: list[float] \| None`<br>`space: Literal['parm', 'world']` |  |
| `set_pivot` | `transform` | Set the pivot for rotation and scale. | `path: str`<br>`pivot: list[float] \| None`<br>`pivot_rotate: list[float] \| None` |  |
| `parent_node` | `transform` | Attach an OBJ node to another OBJ node. When the parent moves, the child follows. | `path: str`<br>`parent: str`<br>`keep_position: bool` |  |
| `unparent_node` | `transform` | Detach an OBJ node from its parent. | `path: str`<br>`keep_position: bool` |  |
| `node_references` | `context` | Show a node's dependencies: what it uses (uses) and what uses it (used_by). | `path: str`<br>`direction: Literal['uses', 'used_by', 'both']`<br>`root: str`<br>`depth: int` |  |
| `explain_node` | `explain` | Explain one node comprehensively. Call this first when you need to understand a node. | `path: str`<br>`max_help_chars: int` |  |
| `network_overview` | `analyze` | Get an overview of a network at a glance. Call it when first looking at a scene. | `path: str`<br>`depth: int` | - node count and type distribution: what the network is made of - output chain: nodes actually connected to the result (display/render flag) - orphan nodes: not connected anywhere, so they do not contribute to the result - problem nodes: those with errors or warnings |
| `cook_chain` | `analyze` | Show what cooks, and in what order, to produce this node. | `path: str` |  |
| `find_expensive_nodes` | `analyze` | Find which nodes take the most time, using **measured values**. | `root: str`<br>`depth: int`<br>`top: int` |  |
| `scene_snapshot` | `analyze` | Capture the current state. Later, `diff_scene` shows what changed. | `label: str`<br>`root: str`<br>`depth: int` |  |
| `diff_scene` | `analyze` | Compare a snapshot with the current scene (or another snapshot) to see what changed. | `label: str`<br>`other: str \| None` |  |
| `geometry_stats` | `geometry` | Point, primitive and vertex counts, per-primitive-type counts, and bounding box. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `list_attributes` | `geometry` | List the geometry's attributes by class (point/prim/vertex/detail) with type and size. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `list_groups` | `geometry` | List the geometry's groups by class (point/prim/vertex/edge) with member counts. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `attribute_values` | `geometry` | Read a few attribute values. Point positions: name="P". | `path: str`<br>`name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`count: int`<br>`start: int`<br>`output: int`<br>`frame: float \| None` |  |
| `attrib_stats` | `geostats` | Distribution of a whole attribute: min/max/mean/std, quantiles, histogram, NaN count. | `path: str`<br>`name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`bins: int`<br>`output: int`<br>`frame: float \| None`<br>`percentiles: list[float] \| None`<br>`paths: list[str] \| None`<br>`frames: list[float] \| None` |  |
| `group_members` | `geostats` | List a group's members. Consecutive indices are folded into ranges like "12-340". | `path: str`<br>`group_name: str`<br>`group_type: Literal['point', 'prim', 'edge', 'vertex']`<br>`max_ranges: int`<br>`output: int`<br>`frame: float \| None` |  |
| `prim_intrinsics` | `geostats` | Read a primitive's intrinsics: area, volume, packed-geometry transform and the like. | `path: str`<br>`prim_number: int`<br>`names: list[str] \| None`<br>`output: int`<br>`frame: float \| None` |  |
| `geometry_over_time` | `geostats` | Track element counts, bounding box, attribute ranges and NaNs across several frames at once. | `path: str`<br>`frames: list[float]`<br>`attribs: list[str] \| None`<br>`output: int` |  |
| `sample_volume` | `volumes` | Read volume fields at given positions, with a chosen sampling method. | `path: str`<br>`positions: list[list[float]] \| None`<br>`from_points: str \| None`<br>`fields: list[str] \| None`<br>`sampling: Literal['index', 'linear', 'smooth', 'cubic']`<br>`space: Literal['world', 'index', 'pixel', 'image', 'texture']`<br>`output: int`<br>`frame: float \| None` |  |
| `compare_volumes` | `volumes` | Show how one volume field is distributed over the value bands of another field. | `path: str`<br>`field: str`<br>`against: str`<br>`against_path: str \| None`<br>`bands: int`<br>`sampling: Literal['index', 'linear', 'smooth', 'cubic']`<br>`output: int`<br>`frame: float \| None` |  |
| `write_cache` | `cache` | Bake geometry to a disk cache (File Cache SOP) and verify that the files were written. | `source: str`<br>`comment: str`<br>`file_path: str \| None`<br>`frame_start: float \| None`<br>`frame_end: float \| None`<br>`name: str \| None`<br>`background: bool` |  |
| `list_caches` | `cache` | Find every cache node in the scene. | `root: str`<br>`depth: int` |  |
| `cache_status` | `cache` | Check whether a cache exists and whether it is stale. | `path: str` |  |
| `clear_cache` | `cache` | Clear caches. Memory and disk are handled separately. | `path: str \| None`<br>`memory: bool`<br>`delete_files: bool` |  |
| `run_rop` | `rop` | Run any ROP and open the resulting files to verify them: caches, renders, exports. | `path: str`<br>`frame_range: list[float] \| None`<br>`background: bool`<br>`output: str \| None`<br>`inspect_outputs: bool`<br>`ignore_inputs: bool` |  |
| `job_status` | `jobs` | Status of background jobs (ROP, cache, render, sim, TOP cook): finished or not, percent done, output files present. | `job: str \| None`<br>`pack: str \| None` |  |
| `cancel_job` | `jobs` | Cancel a background job, whichever pack started it: ROP, cache, render (start_render), TOP cook. | `job: str` |  |
| `viewport_snapshot` | `viewport` | Capture the current viewport and return it as an image. | `width: int`<br>`height: int`<br>`frame: float \| None`<br>`crop_to_camera: bool` |  |
| `viewport_sequence` | `viewport` | Capture several frames into one contact-sheet image, to see what happens over time. | `frames: list[float]`<br>`columns: int`<br>`tile_width: int`<br>`tile_height: int` |  |
| `frame_node` | `viewport` | Frame the viewport on a node's geometry, or on the whole scene when path is empty. | `path: str \| None` |  |
| `viewport_info` | `viewport` | Current viewport name, size, camera state and view (target, distance, azimuth, elevation). |  |  |
| `set_viewport_camera` | `viewport` | Look through a camera in the viewport, to check what a render will actually contain. | `path: str \| None`<br>`lock: bool` |  |
| `set_viewport_direction` | `viewport` | Switch the viewport to a fixed direction (top/front/...) or the persp or uv view. For free angles use set_view. | `direction: Literal['top', 'bottom', 'front', 'back', 'left', 'right', 'persp', 'uv']` |  |
| `set_viewport_display` | `viewport` | Set how the viewport draws geometry: shading, numbers, normals and backfaces. | `shading: Literal['wire', 'wire_ghost', 'hidden_line', 'hidden_line_ghost', 'flat', 'flat_wire', 'smooth', 'smooth_wire', 'bbox'] \| None`<br>`ghost_others: bool`<br>`point_numbers: bool \| None`<br>`prim_numbers: bool \| None`<br>`vertex_numbers: bool \| None`<br>`point_markers: bool \| None`<br>`point_normals: bool \| None`<br>`prim_normals: bool \| None`<br>`vertex_normals: bool \| None`<br>`backfaces: bool \| None` |  |
| `set_view` | `viewport` | Set the free view by angles, distance and target. Creates no camera node. | `azimuth: float`<br>`elevation: float`<br>`distance: float \| None`<br>`target: str \| list[float] \| None` |  |
| `set_viewport_renderer` | `viewport` | Switch the viewport's Hydra renderer. Omit name to list the available ones. | `name: str \| None` |  |
| `list_panes` | `viewport` | List the open pane tabs, to see what the user is looking at. |  |  |
| `set_current_network` | `viewport` | Change which network the network editors show. | `path: str` |  |
| `make_video` | `video` | Encode a camera OpenGL render or an image sequence into one video, then re-read it to verify. | `output: str`<br>`source: str \| None`<br>`start: float \| None`<br>`end: float \| None`<br>`fps: float`<br>`width: int`<br>`height: int`<br>`camera: str \| None`<br>`label: str \| None`<br>`font_file: str \| None`<br>`exposure: float`<br>`crf: int`<br>`overwrite: bool` |  |
| `compare_videos` | `video` | Encode an A/B comparison video with two sources side by side (or stacked), then re-read it to verify. | `a: str`<br>`b: str`<br>`output: str`<br>`label_a: str \| None`<br>`label_b: str \| None`<br>`layout: Literal['horizontal', 'vertical']`<br>`start: float \| None`<br>`end: float \| None`<br>`fps: float`<br>`size: int \| None`<br>`font_file: str \| None`<br>`exposure: float`<br>`crf: int`<br>`overwrite: bool` |  |
| `visualize_attribute` | `visualize` | Show an attribute as colour in the viewport. | `attribute: str`<br>`label: str`<br>`name: str \| None`<br>`geometry_class: Literal['vertex', 'point', 'primitive', 'detail', 'auto']`<br>`color_mode: Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom']`<br>`range_mode: Literal['auto', 'min-max', 'center-width']`<br>`min_value: float \| None`<br>`max_value: float \| None` |  |
| `list_visualizers` | `visualize` | List the scene-wide visualizers. |  |  |
| `set_visualizer_active` | `visualize` | Turn a visualizer on or off. | `name: str`<br>`active: bool` |  |
| `remove_visualizer` | `visualize` | Delete a visualizer. | `name: str` |  |
| `list_node_types` | `nodetypes` | Find node types available in a category. Call it first when you do not know which node to use. | `category: str`<br>`pattern: str`<br>`query: str \| None`<br>`offset: int`<br>`limit: int`<br>`parent: str \| None`<br>`include_hidden: bool`<br>`match: Literal['any', 'all']` |  |
| `node_type_info` | `nodetypes` | Parameters, inputs/outputs and help of a node type, before creating any node. | `category: str`<br>`type_name: str`<br>`parm_pattern: str`<br>`detailed: bool`<br>`include_help: Literal['none', 'summary', 'parms', 'inputs', 'all']`<br>`search: str \| None` |  |
| `save_scene` | `scene` | Save the scene. | `path: str \| None`<br>`overwrite: bool` |  |
| `load_scene` | `scene` | Open a scene file. | `path: str`<br>`discard_changes: bool` |  |
| `new_scene` | `scene` | Clear the scene and start a new one. | `discard_changes: bool` |  |
| `set_frame_range` | `scene` | Set the playbar frame range. | `start: float`<br>`end: float`<br>`current: float \| None` |  |
| `list_dependencies` | `deps` | List every external file the scene references and check that it exists. Can also judge portability. | `kinds: Sequence[str] \| None`<br>`missing_only: bool`<br>`include_outputs: bool`<br>`limit: int`<br>`check: Literal['none', 'portability']` |  |
| `collect_dependencies` | `deps` | Gather the files the scene uses into one directory, optionally repointing the scene at it. | `target_dir: str`<br>`kinds: Sequence[str] \| None`<br>`overwrite: bool`<br>`relink: bool`<br>`dry_run: bool` |  |
| `remap_paths` | `deps` | Replace part of file reference paths. Use it when moving a scene to another machine. | `find: str`<br>`replace: str`<br>`kinds: Sequence[str] \| None`<br>`dry_run: bool` |  |
| `list_takes` | `takes` | List the scene's takes and which one is current. With name, show the parameters that take includes. | `name: str \| None` |  |
| `create_take` | `takes` | Create a take. | `name: str`<br>`parent: str \| None`<br>`set_current: bool` |  |
| `set_current_take` | `takes` | Switch the current take. | `name: str` |  |
| `delete_take` | `takes` | Delete a take. Parameter values that existed only in that take are lost. | `name: str`<br>`recurse: bool` |  |
| `take_include` | `takes` | Choose which parameters vary independently in this take. | `name: str`<br>`path: str`<br>`parms: list[str] \| None`<br>`include: bool` |  |
| `node_errors` | `diagnose` | Read one node's errors and warnings without cooking it - the lightest check. | `path: str` |  |
| `find_error_nodes` | `diagnose` | Find nodes with errors or warnings under a root. Call it first when the scene is wrong and you do not know where. | `root: str`<br>`depth: int` |  |
| `cook_node` | `diagnose` | Cook a node to check that it actually computes. With cook=False it only reads the cook state. | `path: str`<br>`force: bool`<br>`cook: bool` |  |
| `delete_unused` | `diagnose` | Find nodes that do not contribute to the result and, with dry_run=False, delete them. By default it only lists them. | `parent: str`<br>`keep: list[str] \| None`<br>`dry_run: bool` |  |
| `get_expression` | `anim` | Read the expression set on a parameter. | `path: str`<br>`name: str` |  |
| `set_expression` | `anim` | Set an expression on a parameter. | `path: str`<br>`name: str`<br>`expression: str`<br>`language: Literal['hscript', 'python']` |  |
| `clear_expression` | `anim` | Remove a parameter's expression and keyframes and turn it back into a plain value. **Keyframe animation is deleted too.** | `path: str`<br>`name: str`<br>`keep_value: bool` |  |
| `set_keyframes` | `anim` | Set many keyframes at once. Several parameters and frames form one undo step. | `path: str`<br>`keys: list[dict[str, Any]]` |  |
| `get_keyframes` | `anim` | List a parameter's keyframes. | `path: str`<br>`name: str` |  |
| `delete_keyframes` | `anim` | Delete keyframes. With a range, only that range. | `path: str`<br>`name: str`<br>`start: float \| None`<br>`end: float \| None` |  |
| `list_animated_parms` | `anim` | Find parameters on a node that have keyframes or expressions. | `path: str` |  |
| `undo` | `history` | Undo the most recent scene change(s), newest first. One tool call is one undo step. | `steps: int`<br>`allow_user_changes: bool` |  |
| `redo` | `history` | Redo change(s) that were just undone, in the order they were originally made. | `steps: int` |  |
| `set_update_mode` | `history` | Read or set Houdini's cook update mode (Auto Update / On Mouse Up / Manual). | `mode: Literal['auto', 'on_mouse_up', 'manual'] \| None` |  |
| `run_python` | `execute` | Run Python inside Houdini. Use only when no dedicated tool can do the job. | `code: str`<br>`comment: str` |  |

## houdini_mcp

[README](houdini_mcp/README.md) · 4 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `get_entries` | `entries` | List the tool packages: key, description, whether loaded, and the tools each one contains. | `package: str \| None` |  |
| `load_package` | `entries` | Load a tool package so its tools become callable. Returns the tools that were added. | `package: str` |  |
| `unload_package` | `entries` | Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable. | `package: str` |  |
| `describe_tool` | `entries` | Show one loaded tool's full description, argument schema, package and undo behaviour. | `name: str` |  |

## houdini_mcp_chop

[README](houdini_mcp_chop/README.md) · 12 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `apply_chop_filter` | `build` | Add a filter CHOP after a CHOP and return before/after channel statistics. | `path: str`<br>`filter: str`<br>`comment: str`<br>`name: str \| None`<br>`strength: float \| None`<br>`parms: dict[str, Any] \| None` |  |
| `list_channels` | `data` | List a CHOP's channels: name, sample count and value range, one line each. | `path: str`<br>`output_index: int` |  |
| `channel_stats` | `data` | Full analysis of channels; the core tool of this pack. | `path: str`<br>`channels: Sequence[str] \| None`<br>`output_index: int`<br>`sections: Sequence[Literal['stats', 'spikes', 'still', 'loop', 'sparkline']] \| None`<br>`spike_threshold: float`<br>`still_tolerance: float \| None`<br>`loop_tolerance: float`<br>`sparkline_points: int` |  |
| `channel_samples` | `data` | Read the actual values of one channel, over a narrowed or thinned range. | `path: str`<br>`channel: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`max_points: int`<br>`output_index: int` |  |
| `export_to_keyframes` | `transfer` | Bake CHOP channels into parameter keyframes and verify the values match. | `path: str`<br>`targets: dict[str, str] \| None`<br>`channels: Sequence[str] \| None`<br>`interpolation: str`<br>`output_index: int` |  |
| `import_from_parms` | `transfer` | Import animated parameters into a Channel CHOP. | `parent: str`<br>`parms: Sequence[str]`<br>`comment: str`<br>`name: str \| None` |  |
| `set_chop_export` | `transfer` | Turn a CHOP's export flag on or off; it drives parameters live. | `path: str`<br>`enable: bool` |  |
| `export_channels` | `files` | Write a CHOP's output channels to a clip file (not parameter keyframes); channel names are kept. | `path: str`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`step: float` |  |
| `import_channels` | `files` | Read a channel file into a File CHOP and report what actually came in. | `parent: str`<br>`file_path: str`<br>`comment: str`<br>`name: str \| None`<br>`envelope_points: int`<br>`set_audio_flag: bool` |  |
| `export_parm_channels` | `files` | Write parameter keyframes (animation) to `.chan` / `.bchan` (not a CHOP node's output) for other DCCs. | `parms: Sequence[str]`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None` |  |
| `import_parm_channels` | `files` | Read a `.chan` / `.bchan` file into parameter keyframes (no CHOP node is created). | `parms: Sequence[str]`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None` |  |
| `bake_channels` | `bake` | Bake expressions on parameters into keyframes (no CHOP node is created) and verify the values are preserved. | `parms: Sequence[str]`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`step: float`<br>`interpolation: str`<br>`keep_expression: bool` |  |

## houdini_mcp_cop

[README](houdini_mcp_cop/README.md) · 4 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `cop_preview` | `preview` | View the images COP nodes produce, as one contact sheet (a replacement for the composite view). | `nodes: list[str]`<br>`frame: float \| None`<br>`tile_size: int`<br>`columns: int`<br>`normalize: Literal['auto', 'on', 'off']` |  |
| `cop_layer_info` | `preview` | Return numeric layer info for every output of a COP node. | `path: str`<br>`frame: float \| None` |  |
| `validate_cop_network` | `network` | Scan a copnet and report wiring mistakes. COP nodes nested in subnets/blocks are checked recursively. | `path: str`<br>`cook: bool` |  |
| `export_cop_layers` | `export` | Export COP node outputs to files through `image` ROPs, then read them back to verify. | `cop_path: str`<br>`outputs: list[str]`<br>`file_pattern: str`<br>`comment: str`<br>`frame_range: list[float] \| None`<br>`color: Literal['auto', 'raw', 'converted']`<br>`resolution: list[int] \| None` |  |

## houdini_mcp_dop

[README](houdini_mcp_dop/README.md) · 19 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_dopnet` | `setup` | Create an empty DOP network wired as solver_merge -> gravity -> output (display). | `parent: str`<br>`name: str`<br>`comment: str`<br>`gravity: float`<br>`start_frame: int \| None`<br>`substeps: int \| None`<br>`cache_size_mb: int \| None` |  |
| `dop_recipes` | `setup` | Recipe table per DOP object type: solver pairing, source parms, source node, readback method. | `object_type: str \| None` |  |
| `add_dop_object` | `setup` | Add an object to the simulation, wire its solver and readback, and describe everything created. | `dopnet: str`<br>`object_type: str`<br>`comment: str`<br>`source_object: str \| None`<br>`name: str \| None`<br>`solver_type: str \| None`<br>`parms: dict[str, Any] \| None`<br>`constraints_sop: str \| None`<br>`create_import: bool` |  |
| `add_dop_force` | `setup` | Insert a force node in the right place and report what changed. | `dopnet: str`<br>`force_type: str`<br>`comment: str`<br>`name: str \| None`<br>`parms: dict[str, Any] \| None`<br>`affect_objects: str \| None`<br>`target_solver: str \| None` |  |
| `add_sim_source` | `sources` | Wire a SOP source into a DOP object's solver sourcing input; returns the created node and its field rows. | `dopnet: str`<br>`source_sop: str`<br>`target_object: str`<br>`comment: str`<br>`fields_map: dict[str, str] \| None`<br>`op: Literal['copy', 'add', 'sub', 'mul', 'div', 'max', 'min', 'average', 'guide', 'blend', 'none'] \| None`<br>`name: str \| None`<br>`constraints_sop: str \| None`<br>`parms: dict[str, Any] \| None` |  |
| `list_dop_objects` | `objects` | List the objects in the cooked simulation with their state. | `dopnet: str`<br>`pattern: str` |  |
| `dop_object_info` | `objects` | Deep view of one simulation object: records, subdata, and the creating node with its comment. | `dopnet: str`<br>`name: str`<br>`group_subdata: bool` |  |
| `dop_relationships` | `objects` | Simulation relationships: what affects what, and which constraints exist. | `dopnet: str` |  |
| `simulation_info` | `objects` | Whole simulation setup: solvers, timestep, substeps, cache settings, and current state. | `dopnet: str` |  |
| `list_dop_fields` | `fields` | List the volume fields of a simulation object: kind, resolution, voxel count, memory. | `dopnet: str`<br>`name: str`<br>`include_temp: bool` |  |
| `field_stats` | `fields` | Value statistics of one field; never returns raw voxels. | `dopnet: str`<br>`name: str`<br>`field: str`<br>`deep: bool`<br>`bins: int` |  |
| `step_simulation` | `run` | Advance N frames from the current frame and return per-frame state. | `dopnet: str`<br>`frames: int`<br>`deep_fields: bool`<br>`speed_limit: float` |  |
| `test_simulation` | `run` | Run N frames at low resolution and return a per-frame report. | `dopnet: str`<br>`start: int`<br>`end: int`<br>`resolution_factor: float`<br>`substeps: int \| None`<br>`deep_fields: bool`<br>`speed_limit: float`<br>`extra_parms: list[str] \| None` |  |
| `reset_simulation` | `run` | Discard the simulation cache and return to the initial state; reports the memory freed. | `dopnet: str`<br>`cook_first_frame: bool` |  |
| `sim_memory` | `run` | Break simulation memory down by object and by subdata. | `dopnet: str`<br>`top: int` |  |
| `write_sim_cache` | `cache` | Bake the simulation to .sim files for a frame range through a Dynamics ROP in /out. | `dopnet: str`<br>`directory: str`<br>`start: int`<br>`end: int`<br>`comment: str`<br>`filename: str \| None`<br>`compress: bool`<br>`deep_fields: bool`<br>`speed_limit: float`<br>`background: bool` |  |
| `load_sim_cache` | `cache` | Make the sim read a baked .sim cache (enable=True) or turn the readback off (enable=False). | `dopnet: str`<br>`comment: str`<br>`pattern: str \| None`<br>`enable: bool` |  |
| `sim_cache_status` | `cache` | Cache status of this simulation: memory cache, Dynamics ROP output, and File DOP .sim files. | `dopnet: str`<br>`start: int \| None`<br>`end: int \| None` |  |
| `validate_simulation` | `check` | Check the simulation setup before running; reports what is missing and how to fix it. | `dopnet: str` |  |

## houdini_mcp_dop_rbd

[README](houdini_mcp_dop_rbd/README.md) · 3 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `rbd_piece_stats` | `diagnose` | Check RBD pieces before the sim and find pieces that would fall apart at the start. | `path: str`<br>`constraints: str \| None`<br>`constraints_output: int`<br>`density: float`<br>`sliver_volume: float`<br>`output: int`<br>`limit: int` |  |
| `rbd_sim_report` | `diagnose` | Read an RBD simulation frame by frame: what moves and what breaks, and when. | `path: str`<br>`frames: list[float] \| None`<br>`start: float`<br>`end: float`<br>`exclude: str`<br>`quiet_until: float \| None`<br>`constraints: str \| None`<br>`constraints_output: int \| None`<br>`moved_threshold: float`<br>`output: int`<br>`group_by: str`<br>`limit: int` |  |
| `rbd_constraint_stats` | `constraints` | Summarize RBD constraint geometry by kind, strength, and per-piece connection count. | `path: str`<br>`output: int`<br>`limit: int` |  |

## houdini_mcp_groom

[README](houdini_mcp_groom/README.md) · 3 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `card_fit_report` | `cards` | Measure how well a hair-card mesh covers the source strands (distance statistics, coverage). | `cards_path: str`<br>`strands_path: str`<br>`tolerance: float \| None`<br>`card_attrib: str \| None`<br>`skin_path: str \| None` |  |
| `groom_chain_info` | `groom` | Validate the Guides/Skin/Skin VDB 3-stream wiring of a groom chain and report violations. | `path: str` |  |
| `strand_stats` | `strands` | Summarize guide/hair curves: count, length distribution, points per curve, width range, root spread, anomalies. | `path: str`<br>`output: int`<br>`group: str \| None`<br>`width_attribs: Sequence[str]` |  |

## houdini_mcp_hda

[README](houdini_mcp_hda/README.md) · 24 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_hda` | `create` | Bake a subnet into a digital asset (HDA). | `path: str`<br>`name: str`<br>`hda_file: str`<br>`comment: str`<br>`namespace: str \| None`<br>`version: str \| None`<br>`label: str \| None`<br>`icon: str \| None`<br>`min_inputs: int`<br>`max_inputs: int` | The baked node path, definition summary, inputs, interface and next step. |
| `save_as_hda` | `create` | Copy an existing HDA definition to another .hda file, optionally renaming it. | `target: str`<br>`hda_file: str`<br>`name: str \| None`<br>`namespace: str \| None`<br>`version: str \| None`<br>`label: str \| None`<br>`install: bool` | Source summary, destination file, new type name and the definitions now in the file. |
| `hda_interface` | `interface` | Read the parameter interface of an HDA definition, expanded through folders. | `target: str` | Definition summary, version, icon, interface tree, top-level names and the supported parameter kinds. |
| `add_hda_parm` | `interface` | Add a new parameter to an HDA definition's interface and save the .hda file. | `target: str`<br>`kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']`<br>`name: str`<br>`label: str`<br>`size: int`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`menu_items: list[str] \| None`<br>`menu_labels: list[str] \| None`<br>`string_type: Literal['regular', 'file', 'node', 'node_list']`<br>`help_text: str \| None`<br>`folder: list[str] \| None`<br>`disable_when: str \| None`<br>`hide_when: str \| None`<br>`script_callback: str \| None`<br>`script_callback_language: Literal['python', 'hscript']` | Updated interface, the added entry, its component names, folder and saved file. |
| `promote_parm` | `interface` | Promote an inner node's parameter to the HDA interface and link it by expression. | `path: str`<br>`inner: str`<br>`parm: str`<br>`name: str \| None`<br>`label: str \| None`<br>`folder: list[str] \| None`<br>`link: bool`<br>`relock: bool` | Updated interface, promoted entry, component names, links, current values and saved file. |
| `remove_hda_parm` | `interface` | Remove a parameter or folder from the HDA interface. | `target: str`<br>`name: str` | Updated interface, the removed entry and saved file. |
| `reorder_hda_parms` | `interface` | Reorder the top-level entries of the HDA interface. | `target: str`<br>`order: list[str]` | Updated interface, the previous order and the new order. |
| `edit_hda_parm` | `interface` | Edit an existing HDA interface parameter in place. | `target: str`<br>`name: str`<br>`label: str \| None`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`disable_when: str \| None`<br>`hide_when: str \| None`<br>`help_text: str \| None`<br>`script_callback: str \| None`<br>`script_callback_language: Literal['python', 'hscript']` | Updated interface, the edited entry and saved file. |
| `collapse_to_subnet` | `edit_loop` | Collapse several nodes into one subnet, as preparation for baking an HDA. | `paths: list[str]`<br>`name: str`<br>`comment: str` | Subnet path, collapsed paths, children and next step. |
| `set_hda_editable` | `edit_loop` | Unlock or relock the contents of an HDA instance. | `path: str`<br>`editable: bool` | Instance path, definition summary and the editable state. |
| `save_hda_contents` | `edit_loop` | Bake an unlocked instance's contents into the definition and save the .hda file. | `path: str`<br>`note: str`<br>`relock: bool` | Instance path, definition summary, interface, note, saved file and next step. |
| `hda_sections` | `sections` | List the sections of an HDA definition with size, language and a content preview. | `target: str` | Definition summary, section entries, known event section names and extra file options. |
| `get_hda_section` | `sections` | Read the full contents of one section. | `target: str`<br>`name: str` | Definition summary, size, language and contents (None for binary sections). |
| `set_hda_section` | `sections` | Write a section's contents and save the .hda file; created if missing. | `target: str`<br>`name: str`<br>`contents: str`<br>`language: Literal['python', 'hscript', 'text'] \| None` | Definition summary, section name, created flag, size, language, section list, saved file and an optional warning. |
| `remove_hda_section` | `sections` | Remove a section and save the .hda file. | `target: str`<br>`name: str` | Definition summary, removed name and size, remaining sections and saved file. |
| `install_hda` | `manage` | Install an .hda library into this session and report what came in. | `file_path: str` | File, definitions now installed, `replaces` and loaded file count. |
| `uninstall_hda` | `manage` | Remove an .hda library from this session; the file itself is kept. | `file_path: str`<br>`force: bool` | File, uninstalled type names, broken instances and loaded file count. |
| `reload_hda` | `manage` | Re-read an .hda file from disk; scene instances update to the new definition. | `file_path: str` | File and its definitions with instance counts. |
| `list_installed_hdas` | `manage` | List the HDA libraries installed in this session and the assets inside them. | `pattern: str \| None`<br>`category: str \| None`<br>`limit: int` | Libraries with their definitions, totals and a truncated flag. |
| `hda_info` | `manage` | Read one HDA definition in detail: metadata, options, sections and instances. | `target: str` | Definition summary, version, icon, inputs, sections, options and instances. |
| `set_hda_options` | `manage` | Edit the metadata of an existing HDA definition (inputs, label, icon, Tab menu placement). | `target: str`<br>`preferred: bool \| None`<br>`hidden: bool \| None`<br>`tab_submenu: list[str] \| None`<br>`min_inputs: int \| None`<br>`max_inputs: int \| None`<br>`label: str \| None`<br>`icon: str \| None` | Definition summary, the changed values, saved file and session_hidden. |
| `expand_hda` | `vcs` | Expand an .hda file into a directory in a Git-friendly shape. | `file_path: str`<br>`directory: str`<br>`uncompress_contents: bool` | File, directory, uncompressed types, per-file list with kinds, diffable ratio, opaque files and an optional note. |
| `collapse_hda` | `vcs` | Collapse an expanded directory back into an .hda file. | `directory: str`<br>`file_path: str`<br>`install: bool` | Directory, file, size, installed flag and the definitions with their sections. |
| `validate_hda` | `check` | Instantiate and cook an HDA to check that it works; temporary nodes are deleted. | `target: str`<br>`parms: dict[str, Any] \| None`<br>`frame: float \| None`<br>`inputs: list[str] \| None`<br>`test_input: Literal['box', 'grid'] \| None` | ok flag, cook result, errors/warnings, missing_parms, applied_parms, wired_inputs and geometry stats. |

## houdini_mcp_io

[README](houdini_mcp_io/README.md) · 10 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `write_geometry` | `export` | Write SOP geometry to a native format through a Geometry ROP and re-read it to verify. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`verify: bool`<br>`background: bool` |  |
| `export_formats` | `export` | Tell which tool writes and reads each format and what works in this installation. |  |  |
| `export_usd` | `usd` | Export a SOP or LOP through a USD ROP and re-open it with pxr to verify. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`flatten: bool`<br>`set_metadata: bool`<br>`default_prim: str \| None`<br>`run_usdchecker: bool`<br>`background: bool` |  |
| `export_alembic` | `interchange` | Export a SOP through an Alembic ROP and re-read it to verify point count and hierarchy. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`background: bool` |  |
| `export_fbx` | `interchange` | Export an OBJ subtree or a single SOP through an FBX ROP and check the header. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`ascii_format: bool`<br>`convert_units: bool`<br>`axis: Literal['yupright', 'yupleft', 'zupright', 'currentup'] \| None`<br>`deforms_as_vertex_cache: bool`<br>`background: bool` |  |
| `export_gltf` | `interchange` | Export a SOP or OBJ to .gltf/.glb through a glTF ROP and read the file back to verify. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`export_materials: bool`<br>`draco_compression: bool`<br>`background: bool` |  |
| `probe_file` | `load` | **Actually open** a file and report what is in it. | `file_path: str`<br>`detail: bool` |  |
| `import_geometry` | `load` | Import a geometry file from disk as a SOP (file -> SOP) and cook it to report what came in. | `parent: str`<br>`file_path: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `import_fbx` | `load` | Import a scene FBX (cameras, lights, object hierarchy, animation) into /obj and count what came in. | `file_path: str`<br>`comment: str`<br>`as_subnet: bool`<br>`name: str \| None`<br>`import_animation: bool`<br>`import_materials: bool`<br>`convert_units: bool` |  |
| `import_scene` | `load` | Merge nodes from another .hip into the current scene and count what came in. | `file_path: str`<br>`node_pattern: str`<br>`overwrite_on_conflict: bool` |  |

## houdini_mcp_lop

[README](houdini_mcp_lop/README.md) · 27 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `stage_info` | `stage` | Summarize the stage: prim count, per-type distribution, layer count, up axis, units, time range. | `lop: str`<br>`frame: float \| None` |  |
| `list_prims` | `stage` | Walk the prim hierarchy with depth and count limits. | `lop: str`<br>`root: str`<br>`depth: int`<br>`limit: int`<br>`include_inactive: bool`<br>`frame: float \| None` |  |
| `find_prims` | `stage` | Find prims with a Houdini prim pattern. | `lop: str`<br>`pattern: str`<br>`limit: int`<br>`traversal: Literal['default', 'all', 'defined', 'active', 'loaded']` |  |
| `prim_info` | `stage` | Show everything about one prim: type, schemas, visibility, bounds, material binding, variants. | `lop: str`<br>`primpath: str`<br>`include_attributes: bool`<br>`frame: float \| None` |  |
| `prim_stats` | `stage` | Statistics under a prim: per-type counts, geometry amounts, kinds, payload load state. | `lop: str`<br>`primpath: str`<br>`geometry_counts: bool`<br>`frame: float \| None` |  |
| `usd_schema_info` | `schema` | List USD prim types / API schemas, or show the properties (name, type, default) one schema defines. | `name: str \| None`<br>`query: str \| None`<br>`kind: Literal['all', 'typed', 'api']`<br>`property_query: str \| None`<br>`limit: int` |  |
| `list_usd_attributes` | `attrs` | List a prim's attributes: name, type, whether authored, whether time-varying. | `lop: str`<br>`primpath: str`<br>`authored_only: bool`<br>`frame: float \| None` |  |
| `get_usd_attribute` | `attrs` | Read an attribute value from the composed stage. | `lop: str`<br>`primpath: str`<br>`name: str`<br>`frame: float \| None`<br>`max_array: int` |  |
| `set_usd_attribute` | `attrs` | Set an attribute value by inserting a `pythonscript` LOP. | `lop: str`<br>`primpath: str`<br>`name: str`<br>`value: UsdValue`<br>`comment: str`<br>`type_name: str \| None`<br>`frame: float \| None`<br>`node_name: str \| None` |  |
| `layer_stack` | `layers` | List the stage's root layer stack: which layers are stacked, in what order. | `lop: str`<br>`include_session: bool` |  |
| `layer_contents` | `layers` | Show a layer's own contents as USDA text. | `lop: str`<br>`identifier: str`<br>`primpath: str \| None`<br>`max_chars: int` |  |
| `prim_origin` | `layers` | Trace which layer and composition arc a prim's (or attribute's) value comes from. | `lop: str`<br>`primpath: str`<br>`attribute: str \| None`<br>`frame: float \| None` |  |
| `composition_arcs` | `composition` | List every composition arc on a prim: what was pulled in, and from where. | `lop: str`<br>`primpath: str`<br>`arc_types: list[Literal['reference', 'payload', 'variant', 'inherit', 'specialize', 'relocate', 'root']] \| None`<br>`include_ancestral: bool` |  |
| `set_variant` | `composition` | Select a variant by inserting a `setvariant` LOP. | `lop: str`<br>`primpath: str`<br>`variant_set: str`<br>`variant: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `add_reference` | `composition` | Add a reference, payload, inherit or specialize arc by inserting a `reference` LOP. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`file_path: str \| None`<br>`reference_type: Literal['file', 'payload', 'prim', 'inherit', 'specialize']`<br>`source_prim: str \| None`<br>`create_prims: bool`<br>`node_name: str \| None` |  |
| `add_sublayer` | `composition` | Add a USD file as a sublayer by inserting a `sublayer` LOP. | `lop: str`<br>`file_path: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `set_prim_transform` | `layout` | Place a prim at this position/rotation/scale (absolute) by inserting a `pythonscript` LOP. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`scale: list[float] \| None`<br>`space: Literal['local', 'world']`<br>`frame: float \| None`<br>`node_name: str \| None` |  |
| `set_prim_active` | `layout` | Deactivate or reactivate prims by inserting a `configureprimitive` LOP. | `lop: str`<br>`primpath: str`<br>`active: bool`<br>`comment: str`<br>`node_name: str \| None` |  |
| `import_sop` | `layout` | Import the geometry of a live **SOP node** into the stage by inserting a `sopimport` LOP. | `lop: str`<br>`sop_path: str`<br>`primpath: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `create_camera` | `camera` | Create a USD camera (camera LOP). With frame_prims, place it so those prims fill the view. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`frame_prims: str \| None`<br>`focal: float \| None`<br>`resolution: list[int] \| None`<br>`direction: list[float] \| None`<br>`padding: float`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`node_name: str \| None` |  |
| `list_lights` | `lights` | List all lights on the stage: type, intensity, color, position. | `lop: str`<br>`limit: int` |  |
| `light_info` | `lights` | Show everything about one light: intensity, color, shape, shaping, shadow, linking, transform. | `lop: str`<br>`primpath: str` |  |
| `create_light` | `lights` | Create a UsdLux light (light / domelight LOP). | `lop: str`<br>`light_type: LightType`<br>`primpath: str`<br>`comment: str`<br>`intensity: float \| None`<br>`exposure: float \| None`<br>`color: list[float] \| None`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`texture: str \| None`<br>`properties: dict[str, Any] \| None`<br>`node_name: str \| None` |  |
| `set_light` | `lights` | Change properties of an existing light prim by inserting a `pythonscript` LOP. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`properties: dict[str, Any] \| None`<br>`node_name: str \| None` |  |
| `set_light_link` | `lights` | Set which geometry a light illuminates (or casts shadows from): light linking. | `lop: str`<br>`light: str`<br>`comment: str`<br>`include: list[str] \| None`<br>`exclude: list[str] \| None`<br>`link: Literal['light', 'shadow']`<br>`node_name: str \| None` |  |
| `create_light_rig` | `lightrig` | Create a basic verification rig: 3-point lights (key/fill/rim) plus an environment dome, relative to a target and camera. | `lop: str`<br>`comment: str`<br>`target: str \| None`<br>`camera: str \| None`<br>`root: str`<br>`key_intensity: float`<br>`fill_intensity: float`<br>`rim_intensity: float`<br>`dome_texture: str \| None`<br>`dome_intensity: float` |  |
| `validate_stage` | `check` | Scan the stage for common problems: unresolved asset paths, empty prims, missing bindings, no lights. | `lop: str`<br>`check_materials: bool` |  |

## houdini_mcp_mat

[README](houdini_mcp_mat/README.md) · 13 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_material` | `build` | Create a material with its shader nodes and output wiring already in place. | `parent: str`<br>`name: str`<br>`comment: str`<br>`kind: Literal['materialx', 'karma', 'usdpreview', 'principled']` |  |
| `list_materials` | `query` | List the materials in the scene, with comment and kind. | `root: str`<br>`lop: str`<br>`max_results: int` |  |
| `material_info` | `query` | Show everything about one material: shaders, connections, textures and the nodes that assign it. | `path: str` |  |
| `validate_material` | `query` | Validate that a material is actually valid; the MaterialX library decides. | `path: str` |  |
| `assign_material` | `assign` | Assign a material to geometry and return whether it **actually took effect**. | `target: str`<br>`material: str`<br>`comment: str`<br>`group: str`<br>`prim_pattern: str` |  |
| `list_assignments` | `assign` | Show which material is assigned to what, reading the result rather than parameters. | `path: str`<br>`max_prims: int` |  |
| `assign_texture` | `texture` | Attach a texture to a shader input, **opening and checking the file first**. | `material: str`<br>`to_input: str`<br>`file: str`<br>`comment: str`<br>`usage: Literal['color', 'scalar', 'normal'] \| None`<br>`colorspace: str`<br>`name: str`<br>`output: Literal['surface', 'displacement']` |  |
| `reload_textures` | `texture` | Clear the texture caches. Use after changing a texture on disk. |  |  |
| `list_color_spaces` | `color` | List available colour spaces: the OCIO config, and the values a texture parameter menu accepts. | `pattern: str`<br>`path: str`<br>`parm: str` |  |
| `set_color_space` | `color` | Set the colour space of a texture node. Rejects values not in the parameter menu. | `path: str`<br>`colorspace: str`<br>`parm: str` |  |
| `save_material` | `preset` | Save a material as a MaterialX document (.mtlx), then reread and validate the saved file. | `material: str`<br>`file: str` |  |
| `list_material_presets` | `preset` | List the MaterialX (.mtlx) documents in a directory, including what each contains. | `directory: str` |  |
| `load_material` | `preset` | Read a MaterialX document and build it as a material. The inverse of save_material. | `file: str`<br>`parent: str`<br>`name: str`<br>`comment: str`<br>`nodegraph: str` |  |

## houdini_mcp_render

[README](houdini_mcp_render/README.md) · 10 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `render_settings` | `settings` | Read the render settings of a LOP node's stage through the UsdRender schema. | `path: str`<br>`settings_prim: str \| None` |  |
| `list_renderers` | `settings` | List the Hydra render delegates this installation can use for final renders with husk. |  |  |
| `list_aov_sources` | `configure` | List the AOV (RenderVar) names and sources that Karma in this installation can output. | `renderer: Literal['karma']`<br>`pattern: str \| None` |  |
| `set_render_settings` | `configure` | Create or edit a Karma Render Settings LOP, then reread the stage to verify it. | `lop: str`<br>`comment: str`<br>`camera: str \| None`<br>`resolution: list[int] \| None`<br>`samples: int \| None`<br>`output: str \| None`<br>`aovs: list[str] \| None`<br>`name: str \| None` |  |
| `validate_render` | `check` | Scan the stage and check it is ready to render. | `path: str`<br>`settings_prim: str \| None` |  |
| `start_render` | `run` | Put a USD Render ROP (Karma) in the scene and render it in a separate hython; Houdini does not block. | `target: str`<br>`comment: str`<br>`frame_range: list[float] \| None`<br>`output: str \| None`<br>`resolution: list[int] \| None`<br>`renderer: str \| None`<br>`settings_prim: str \| None`<br>`samples_percent: float \| None`<br>`rop_name: str \| None`<br>`skip_validation: bool` |  |
| `image_info` | `result` | Open an image or texture and report resolution, channels, AOVs, bit depth and per-channel pixel statistics. | `path: str`<br>`frame: float \| None`<br>`subimage: int`<br>`stats: bool`<br>`usage: Literal['color', 'scalar', 'normal'] \| None` |  |
| `image_preview` | `result` | Return a rendered image shrunk to a thumbnail as a picture, for checking by eye. | `path: str`<br>`width: int`<br>`frame: float \| None`<br>`subimage: int`<br>`exposure: float` |  |
| `compare_images` | `result` | Compare two renders pixel by pixel, to check that a change really made a difference. | `a: str`<br>`b: str`<br>`frame: float \| None`<br>`fail_threshold: float`<br>`warn_threshold: float` |  |
| `image_sequence_report` | `result` | Scan a whole rendered sequence for missing frames, black frames and flicker. | `path: str`<br>`start: float`<br>`end: float`<br>`inc: float` |  |

## houdini_mcp_rig

[README](houdini_mcp_rig/README.md) · 25 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_skeleton` | `skeleton` | Create a KineFX skeleton from a joint list. | `parent: str`<br>`joints: Sequence[dict[str, Any]]`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` | The rigdoctor node info plus definition_path (the Python SOP holding the joint list), joint count, roots, max depth, bbox. |
| `skeleton_info` | `skeleton` | Summarize a whole skeleton: joint count, roots, depth, bone lengths, attributes. | `path: str`<br>`attributes: bool`<br>`limit: int` |  |
| `list_joints` | `skeleton` | List joints with hierarchy info: name, parent, depth, child count, world position. | `path: str`<br>`pattern: str`<br>`limit: int` |  |
| `joint_info` | `skeleton` | Detail for one joint: chain to root, world position, rotation matrix, children, bone length. | `path: str`<br>`joint: str` |  |
| `pose_joints` | `skeleton` | Rotate or translate joints; descendants follow via FK. | `path: str`<br>`poses: Sequence[dict[str, Any]]`<br>`comment: str`<br>`name: str \| None`<br>`space: Literal['local', 'world']`<br>`display: bool` | The rigpose node info plus applied slots, moved/rotated joint counts and the joints moved most. |
| `compare_poses` | `skeleton` | Compare paired joints of two skeletons at one frame: how far apart are they. | `path: str`<br>`reference: str`<br>`limit: int`<br>`mapping: dict[str, str] \| None` |  |
| `capture_skin` | `skin` | Bind a mesh to a skeleton and return statistics on the result. | `mesh: str`<br>`skeleton: str`<br>`comment: str`<br>`name: str \| None`<br>`method: Literal['proximity', 'biharmonic']`<br>`max_influences: int`<br>`dropoff: float \| None`<br>`normalize: bool`<br>`display: bool` | Node info plus weight summary (sums, influence histogram) and unused_joints. Follow up with fix_weights if it shows problems. |
| `weight_stats` | `skin` | Report skin weight distribution: weight sums, influences per point, per-joint load. | `path: str`<br>`top: int` |  |
| `find_unweighted_points` | `skin` | Find points bound to no joint (they stay in place when deformed). | `path: str`<br>`limit: int` |  |
| `joint_influence` | `skin` | Show which points one joint drives and how strongly. | `path: str`<br>`joint: str`<br>`limit: int` |  |
| `deform_skin` | `skin` | Deform skin to a pose and measure whether it actually moved. | `rest: str`<br>`capture_pose: str`<br>`animated_pose: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `fix_weights` | `skin` | Fix skin weights: smooth, prune small weights, cap influences, normalize; returns before/after summaries. | `path: str`<br>`comment: str`<br>`normalize: bool`<br>`prune_below: float \| None`<br>`max_influences: int \| None`<br>`smooth_iterations: int`<br>`smooth_strength: float`<br>`name: str \| None`<br>`display: bool` | Node info plus the node chain built, before/after weight summaries and unused_joints_after. |
| `apex_graph_info` | `apexgraph` | Summarize an APEX rig graph: node/wire/port counts, callback distribution, errors; optionally list nodes. | `path: str`<br>`nodes: bool`<br>`pattern: str`<br>`limit: int`<br>`parms: bool` |  |
| `apex_rig_script` | `apexgraph` | Decompile an APEX graph into APEX script code. | `path: str` |  |
| `apex_callbacks` | `apexgraph` | Search the APEX callback/subgraph registry: the operations usable in a rig graph. | `pattern: str`<br>`limit: int`<br>`include_hidden: bool`<br>`kind: Literal['callback', 'subgraph']` |  |
| `apex_callback_info` | `apexgraph` | Signature of one APEX callback or subgraph: input/output names and types, parameter defaults. | `name: str` |  |
| `build_fk_rig` | `apexgraph` | Build an APEX FK rig graph from a skeleton (wraps `apex::buildfkgraph`). | `skeleton: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` | Node info plus base_graph, graph node count, callbacks used and graph errors. |
| `apex_script_apply` | `apexgraph` | Write code into an APEX Script SOP, compile it, and return errors and the resulting graph. | `path: str`<br>`code: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` | Node info plus created, ok, errors, error_lines (1-based lines within code), and on success graph stats (node count, callbacks, errors, warnings). |
| `import_character` | `character` | Import an FBX character (skin + skeleton + animation) into KineFX and verify its three outputs. | `fbx_file: str`<br>`comment: str`<br>`parent: str`<br>`name: str \| None`<br>`animation_file: str \| None`<br>`display: bool` | Importer info, output null paths, missing_outputs, per-output summaries (skeleton, rest_geometry weights, animated_pose clip/moving joints) and issues. |
| `export_character_fbx` | `character` | Export a character (skin + skeleton + animation) to FBX through a ROP FBX Character Output. | `path: str`<br>`file: str`<br>`comment: str`<br>`frame_range: Sequence[float] \| None`<br>`capture_pose: str \| None`<br>`animated_pose: str \| None`<br>`name: str \| None` | ROP info, reused flag, wired inputs, range, clip, joint count, output file report (exists, bytes) and errors. |
| `motionclip_info` | `motion` | Summarize a MotionClip: sample count, frame range, root travel, most-moving joints. | `path: str`<br>`limit: int` |  |
| `skeleton_to_motionclip` | `motion` | Bake an animated skeleton into a MotionClip (kinefx::motionclip) and summarize it. | `path: str`<br>`comment: str`<br>`frame_range: Sequence[float] \| None`<br>`name: str \| None`<br>`display: bool` | Node info, requested_range and the clip summary as in motionclip_info. |
| `retarget_skeleton` | `retarget` | Build a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton. | `source: str`<br>`target: str`<br>`comment: str`<br>`mapping: dict[str, str] \| None`<br>`name: str \| None`<br>`display: bool` | Result node info, chain paths, mapping_source, mapped joints and unmapped names on each side, node_errors, and a `next` call to retarget_report. |
| `retarget_report` | `retarget` | Measure per frame whether a retargeted result follows the source motion: rotation error, root travel, foot sliding. | `source: str`<br>`target: str`<br>`mapping: dict[str, str] \| None`<br>`frame_range: Sequence[float] \| None`<br>`feet: Sequence[str] \| None`<br>`contact_tolerance: float` | Frames evaluated, mapping info, height ratio, rotation_error_degrees, root drift and per-foot slide (with excess_slide versus the scaled source). |
| `validate_rig` | `check` | Validate a rig with numeric checks; run it before moving to the next rigging step. | `skeleton: str`<br>`skin: str \| None`<br>`max_influences: int` | ok (no errors), skeleton summary, skin summary, checks run, counts per severity and issues (check, severity, message, fix, plus joint names/counts). |

## houdini_mcp_sop

[README](houdini_mcp_sop/README.md) · 29 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_primitive` | `create` | Create a primitive-shape SOP, cook it and return result statistics. | `parent: str`<br>`shape: Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic']`<br>`comment: str`<br>`name: str \| None`<br>`size: Sequence[float] \| None`<br>`center: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`divisions: Sequence[int] \| None`<br>`prim_type: Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points']`<br>`platonic_solid: Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot']`<br>`display: bool` |  |
| `create_curve` | `create` | Create a curve from a list of points. | `parent: str`<br>`points: Sequence[Sequence[float]]`<br>`comment: str`<br>`name: str \| None`<br>`closed: bool`<br>`curve_type: Literal['poly', 'nurbs', 'bezier']`<br>`display: bool` |  |
| `copy_to_points` | `create` | Copy the source geometry onto each point of the target. | `source: str`<br>`target: str`<br>`comment: str`<br>`name: str \| None`<br>`target_group: str`<br>`pack: bool`<br>`pivot: Literal['origin', 'centroid']`<br>`use_target_orientation: bool`<br>`display: bool` |  |
| `merge_sops` | `create` | Merge several SOPs into one (Merge SOP), reporting per-input counts and attributes that differ between inputs. | `inputs: list[str]`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `bevel` | `polyedit` | Bevel edges or points (PolyBevel); returns before/after point and prim counts. | `path: str`<br>`comment: str`<br>`offset: float`<br>`group: str`<br>`group_type: Literal['edge', 'point', 'prim', 'guess']`<br>`divisions: int`<br>`shape: Literal['round', 'chamfer', 'crease', 'solid', 'none']`<br>`name: str \| None`<br>`display: bool` |  |
| `extrude_faces` | `polyedit` | Extrude faces (PolyExtrude). For an inset only, pass distance=0 and inset>0. | `path: str`<br>`comment: str`<br>`distance: float`<br>`inset: float`<br>`group: str`<br>`divisions: int`<br>`split_type: Literal['elements', 'components']`<br>`output_front: bool`<br>`output_side: bool`<br>`output_back: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `bridge_edges` | `polyedit` | Create faces between two edge loops (PolyBridge). | `path: str`<br>`comment: str`<br>`source_group: str`<br>`destination_group: str`<br>`divisions: int`<br>`keep_input: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `revolve_profile` | `polyedit` | Revolve a profile curve around an axis to make a surface of revolution (lathe). | `path: str`<br>`comment: str`<br>`axis: Sequence[float] \| None`<br>`origin: Sequence[float] \| None`<br>`divisions: int`<br>`begin_angle: float`<br>`end_angle: float`<br>`cap: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `boolean_op` | `polyedit` | Boolean operation on two meshes (Boolean SOP). | `path_a: str`<br>`path_b: str`<br>`comment: str`<br>`operation: Literal['union', 'intersect', 'subtract', 'shatter', 'seam']`<br>`subtract_order: Literal['aminusb', 'bminusa', 'both']`<br>`a_is_solid: bool`<br>`b_is_solid: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `convert_geometry` | `topology` | Convert primitive types (Convert SOP). | `path: str`<br>`comment: str`<br>`to_type: Literal['poly', 'polySoup', 'mesh', 'nurbCurve', 'nurbSurf', 'bezCurve', 'bezSurf', 'pasteSurf', 'circle', 'trimBezSurf', 'trimNurbSurf', 'tribez', 'volume', 'vdb']`<br>`from_type: Literal['all', 'sphere', 'tube', 'part', 'metaball', 'poly', 'mesh', 'bezCurve', 'bezSurf', 'nurbCurve', 'nurbSurf', 'pasteSurf', 'circle', 'tristrip', 'trifan', 'tribez', 'volume', 'polySoup', 'vdb']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `triangulate` | `topology` | Split polygons into triangles (or into polygons of at most a given side count) (Divide SOP). | `path: str`<br>`comment: str`<br>`max_sides: int`<br>`avoid_slivers: bool`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `remesh_geometry` | `topology` | Rebuild the mesh with even triangle size (Remesh SOP). | `path: str`<br>`comment: str`<br>`target_size: float`<br>`iterations: int`<br>`smoothing: float`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `reduce_polygons` | `topology` | Reduce the polygon count (PolyReduce SOP). | `path: str`<br>`comment: str`<br>`target: float`<br>`mode: Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `transform_geometry` | `topology` | Move, rotate and scale geometry, or part of it (Transform SOP). | `path: str`<br>`comment: str`<br>`translate: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`scale: Sequence[float] \| None`<br>`pivot: Sequence[float] \| None`<br>`group: str`<br>`group_type: Literal['guess', 'point', 'prim', 'edge', 'breakpoint']`<br>`name: str \| None`<br>`display: bool` |  |
| `delete_geometry` | `topology` | Delete what a group or pattern selects (Blast SOP). | `path: str`<br>`comment: str`<br>`group: str`<br>`group_type: Literal['guess', 'point', 'prim', 'edge', 'breakpoint']`<br>`keep_selected: bool`<br>`delete_unused_points: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `export_attribute` | `attribs` | Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array). | `path: str`<br>`name: str`<br>`file_path: str`<br>`owner: Literal['point', 'prim', 'vertex']` |  |
| `add_normals` | `attribs` | Create normals (Normal SOP). Notes when N already exists and will be overwritten. | `path: str`<br>`comment: str`<br>`owner: Literal['point', 'vertex', 'prim', 'detail']`<br>`cusp_angle: float`<br>`weighting: Literal['angle', 'area', 'uniform']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_attribute` | `attribs` | Create an attribute filled with a constant value (AttribCreate SOP). | `path: str`<br>`comment: str`<br>`attrib_name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`attrib_type: Literal['float', 'int', 'vector', 'vector4', 'string']`<br>`value: Sequence[float] \| float \| str \| None`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_group` | `groups` | Create a group and return **how many elements it actually selected** (GroupCreate SOP). | `path: str`<br>`comment: str`<br>`group_name: str`<br>`group_type: Literal['point', 'prim', 'edge', 'vertex']`<br>`pattern: str`<br>`bounding_box: Sequence[float] \| None`<br>`normal_direction: Sequence[float] \| None`<br>`normal_angle: float`<br>`keep_by_normals: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `uv_report` | `uv` | Check that UVs are laid out properly. | `path: str`<br>`uv_attrib: str` |  |
| `uv_project` | `uv` | Create UVs by projection (UVProject SOP); returns UV quality metrics too. | `path: str`<br>`comment: str`<br>`projection: Literal['texture', 'polar', 'cylin', 'torus', 'wrap']`<br>`uv_attrib: str`<br>`fit_to_bounds: bool`<br>`translate: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`scale: Sequence[float] \| None`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `auto_uv` | `uv` | Unfold UVs automatically and pack them into 0-1; returns quality metrics too. | `path: str`<br>`comment: str`<br>`method: Literal['flatten', 'unwrap']`<br>`uv_attrib: str`<br>`pack_scale: float`<br>`padding: int`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_loop_block` | `loops` | Create a loop block (Block Begin/End pair + metadata node) and wire it after the input SOP. | `path: str`<br>`comment: str`<br>`kind: Literal['feedback', 'pieces', 'count']`<br>`iterations: int \| None`<br>`piece_attrib: str \| None`<br>`piece_class: Literal['prim', 'point']`<br>`name: str \| None`<br>`display: bool` |  |
| `mesh_report` | `check` | Check mesh integrity: open edges, non-manifold edges, flipped faces, degenerate prims, coincident points. | `path: str`<br>`tolerance: float`<br>`output: int` |  |
| `sop_report` | `check` | Re-cook an existing SOP and compare it before/after against its input. | `path: str`<br>`compare_to: str \| None`<br>`output: int` |  |
| `nearest_point` | `query` | Find the points nearest to a given position. | `path: str`<br>`position: Sequence[float]`<br>`count: int`<br>`max_radius: float \| None`<br>`point_group: str \| None` |  |
| `nearest_prim` | `query` | Find the primitive nearest to a given position and the closest point on it. | `path: str`<br>`position: Sequence[float]` |  |
| `ray_intersect` | `query` | Cast a ray at the geometry and find where it hits. | `path: str`<br>`origin: Sequence[float]`<br>`direction: Sequence[float]`<br>`max_distance: float \| None` |  |
| `volume_info` | `query` | Return resolution, voxel size and value range of volume/VDB primitives. | `path: str`<br>`prim_number: int \| None` |  |

## houdini_mcp_top

[README](houdini_mcp_top/README.md) · 5 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `cook_top` | `cook` | Cook a TOP node or TOP network: generate / cook / dirty / cancel. | `path: str`<br>`mode: Literal['generate', 'cook', 'dirty', 'cancel']`<br>`background: bool`<br>`wait: bool`<br>`remove_outputs: bool` |  |
| `top_status` | `cook` | Report work-item counts per state, progress, scheduler and node errors for a TOP node or network in this session. | `path: str` |  |
| `failed_work_items` | `workitems` | Group failed work items by cause, with command, exit code and log tail. | `path: str \| None`<br>`limit: int`<br>`tail_lines: int`<br>`job: str \| None` |  |
| `work_item_info` | `workitems` | Return one work item's attributes, output files, command, dependencies and log. | `path: str`<br>`index: int \| None`<br>`id: int \| None`<br>`tail_lines: int` |  |
| `list_schedulers` | `scheduler` | List each scheduler of a TOP network: type, default flag, slot settings, and running / queued work item counts. | `topnet: str` |  |

## houdini_mcp_vex

[README](houdini_mcp_vex/README.md) · 9 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `validate_vex` | `validate` | Compile-check wrangle code with vcc. Creates no nodes and leaves the scene untouched. | `code: str`<br>`mode: Literal['snippet', 'source']`<br>`context: str`<br>`attrib_types: dict[str, Literal['float', 'int', 'vector', 'vector2', 'vector4', 'matrix2', 'matrix3', 'matrix', 'string', 'dict']] \| None`<br>`include_dirs: list[str] \| None`<br>`input_path: str \| None`<br>`run_over: Literal['point', 'prim', 'vertex', 'detail']` |  |
| `create_wrangle` | `wrangle` | Create a wrangle node with VEX code, compile-checking the code first. | `parent: str`<br>`code: str`<br>`comment: str`<br>`node_type: str`<br>`name: str \| None`<br>`run_over: ElementClass`<br>`group: str \| None`<br>`input_paths: list[str] \| None`<br>`attrib_types: dict[str, VexType] \| None`<br>`create_channel_parms: bool`<br>`channel_values: dict[str, Any] \| None`<br>`display: bool` |  |
| `update_wrangle` | `wrangle` | Replace the VEX code of a wrangle, compile-checking the new code first. | `path: str`<br>`code: str`<br>`comment: str \| None`<br>`attrib_types: dict[str, VexType] \| None`<br>`create_channel_parms: bool`<br>`channel_values: dict[str, Any] \| None` |  |
| `list_wrangles` | `wrangle` | Scan wrangles under a root and preview their code. | `root: str`<br>`depth: int`<br>`contains: str \| None` |  |
| `diagnose_wrangle` | `wrangle` | Diagnose one wrangle from three angles: compile errors, cook errors and attributes. | `path: str`<br>`cook: bool` |  |
| `list_vex_contexts` | `reference` | List VEX contexts; with one context, also list its global variables. | `context: str \| None` |  |
| `vex_function_info` | `reference` | Look up VEX functions by name or by purpose. Check signatures before writing code. | `name: str \| None`<br>`query: str \| None`<br>`context: str \| None`<br>`offset: int` |  |
| `expression_function_info` | `reference` | Look up HScript expression functions, as used in parameter expressions (e.g. set_expression). | `name: str \| None`<br>`query: str \| None`<br>`offset: int` |  |
| `diagnose_opencl` | `opencl` | Cook an OpenCL SOP and report kernel compile errors and binding problems. | `path: str`<br>`input_path: str \| None` |  |

## houdini_mcp_example

[README](houdini_mcp_example/README.md) · 1 tools · optional

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `add_sticky_note` | `tools` | Add a sticky note to a network (example tool of the example pack). | `parent: str`<br>`text: str`<br>`color: Literal['yellow', 'blue', 'green', 'red']` |  |

## houdini_mcp_jev_judge

[README](houdini_mcp_jev_judge/README.md) · 4 tools · optional

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `ask_noul` | `query` | Ask yes/no questions about facts you already measured and get the probability of "yes". Several at once. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`model: str \| None` |  |
| `ask_choice` | `query` | Have the model pick one of fixed options based on measured facts and get the probability distribution. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`options: dict[str, str]`<br>`model: str \| None` |  |
| `ask_score` | `query` | Measure a degree from measured facts and get the position on a level scale plus the probability distribution. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`levels: list[str]`<br>`model: str \| None` |  |
| `suggest_node_type` | `lookup` | Describe what you want to do and get the node type that does it, chosen from candidates. | `description: str`<br>`category: str`<br>`pattern: str \| None`<br>`candidates: list[str] \| None`<br>`limit: int`<br>`model: str \| None` |  |
