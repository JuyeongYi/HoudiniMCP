# houdini_mcp_rig

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_rig.json` |
| requires | `houdini_mcp` |
| Tools | 25 |
| Modules (`TOOL_MODULES`) | `skeleton`, `skin`, `apexgraph`, `character`, `motion`, `retarget`, `check` |

## Overview

```text
Rigging tool pack — skeletons · skin weights · APEX rig graphs · character FBX · motion · retargeting · rig validation.

    skeleton   creates joints, reads the hierarchy, sets poses (kinefx::rigpose)
    skin       creates skin weights, analyses them with numpy, fixes them, deforms
    apexgraph  reads APEX rig graphs, turns them back into code, and writes them again with APEX Script
    character  brings in FBX characters (verifying the three outputs) and exports them through a ROP
    motion     bakes skeleton animation into MotionClips and summarizes it
    retarget   builds the rigmatchpose -> mappoints -> fullbodyik chain and measures the result
    check      validate_rig — checks whether a rig is correct

This pack departs from existing implementations in two ways.

1. **It validates.** None of the five existing MCP implementations surveyed checks whether a rig
   is correct. `validate_rig` checks hierarchy, names, joint orientation, weight sums and bind pose
   with numpy in one pass, and says what to do next for every finding.
   `retarget_report` measures retargeting results frame by frame.
2. **It uses APEX.** All five existing implementations stop at placing KineFX SOP nodes.
   `apex_rig_script` decompiles a rig graph into APEX Script code, and `apex_script_apply`
   compiles edited code again and returns the errors.

**Boundary** — KineFX animation (FBX character import, MotionClip, retargeting, character FBX
export) belongs to this pack, because the data is a SOP skeleton. CHOP channels and their analysis
(channel_stats and so on) belong to `houdini_mcp_chop`.

Other tool packs (including `houdini_mcp_base`) are not imported. The helpers needed are in
`_common.py` and `_output.py`.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_skeleton`](#create_skeleton) | `skeleton` | Creates a KineFX skeleton from a list of joints. | ✓ |
| [`skeleton_info`](#skeleton_info) | `skeleton` | The whole skeleton at a glance — joint count, roots, depth, bone lengths, attributes. |  |
| [`list_joints`](#list_joints) | `skeleton` | Lists joints with hierarchy information. |  |
| [`joint_info`](#joint_info) | `skeleton` | One joint in detail — hierarchy path, world position, rotation matrix, children, bone length. |  |
| [`pose_joints`](#pose_joints) | `skeleton` | Rotates or moves joints. Descendants follow through FK. | ✓ |
| [`compare_poses`](#compare_poses) | `skeleton` | Compares, at one frame, how far paired joints of two skeletons are apart. |  |
| [`capture_skin`](#capture_skin) | `skin` | Attaches a mesh to a skeleton and returns statistics on the result. | ✓ |
| [`weight_stats`](#weight_stats) | `skin` | Returns statistics on the distribution of all skin weights. |  |
| [`find_unweighted_points`](#find_unweighted_points) | `skin` | Finds points attached to nothing. These stay in place when deformed. |  |
| [`joint_influence`](#joint_influence) | `skin` | Shows which points one joint pulls and how much. |  |
| [`deform_skin`](#deform_skin) | `skin` | Deforms a skin to a pose and returns a measurement of whether it actually moved. | ✓ |
| [`fix_weights`](#fix_weights) | `skin` | Fixes skin weights — smoothing, pruning small weights, limiting influences, normalizing to 1. Returns before/after summaries. | ✓ |
| [`apex_graph_info`](#apex_graph_info) | `apexgraph` | Summarizes the structure of an APEX rig graph — node, wire and port counts, callback distribution, errors. Also gives the node list. |  |
| [`apex_rig_script`](#apex_rig_script) | `apexgraph` | Decompiles an APEX graph into APEX Script code and returns it. |  |
| [`apex_callbacks`](#apex_callbacks) | `apexgraph` | Searches the APEX callback and subgraph registry: the list of operations usable in rig graphs. |  |
| [`apex_callback_info`](#apex_callback_info) | `apexgraph` | The signature of one APEX callback or subgraph — input/output names and types, parameter defaults. |  |
| [`build_fk_rig`](#build_fk_rig) | `apexgraph` | Builds an APEX FK rig graph from a skeleton — a wrapper around the `apex::buildfkgraph` node. | ✓ |
| [`apex_script_apply`](#apex_script_apply) | `apexgraph` | Writes code into an APEX Script SOP, compiles it, and returns the errors and the resulting graph. | ✓ |
| [`import_character`](#import_character) | `character` | Brings an FBX character (skin + skeleton + animation) into KineFX and verifies the three outputs. | ✓ |
| [`export_character_fbx`](#export_character_fbx) | `character` | Exports a character (skin + skeleton + animation) to FBX, using the ROP FBX Character Output. | ✓ |
| [`motionclip_info`](#motionclip_info) | `motion` | Summarizes a MotionClip — sample count, frame range, root travel, the joints that move most. |  |
| [`skeleton_to_motionclip`](#skeleton_to_motionclip) | `motion` | Bakes an animated skeleton into a MotionClip (kinefx::motionclip) and summarizes it. | ✓ |
| [`retarget_skeleton`](#retarget_skeleton) | `retarget` | Builds a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton. | ✓ |
| [`retarget_report`](#retarget_report) | `retarget` | Measures frame by frame whether the retargeted result follows the source motion — rotation error, root travel, foot sliding. |  |
| [`validate_rig`](#validate_rig) | `check` | Checks whether a rig is correct. The flagship of this pack. |  |

## Details by module

### `skeleton`

Create skeletons, read them and set poses.

#### create_skeleton

```python
create_skeleton(parent: str, joints: Sequence[dict[str, Any]], comment: str, name: str | None = None, display: bool = False)
```

Creates a KineFX skeleton from a list of joints.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network to create the skeleton in. Usually a geo node under /obj. |
| `joints` | `Sequence[dict[str, Any]]` | required | Joint list. Each entry has these keys. name     - joint name (English). Must be unique. position - world position [x, y, z]. parent   - parent joint name. Omit or null for the root. |
| `comment` | `str` | required | What this skeleton is, in English. Example: Three joint test skeleton |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### skeleton_info

```python
skeleton_info(path: str, attributes: bool = False, limit: int = 12)
```

The whole skeleton at a glance — joint count, roots, depth, bone lengths, attributes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the skeleton. |
| `attributes` | `bool` | `False` | Whether to include the role of each point attribute and sample values. |
| `limit` | `int` | `12` | With attributes=True, how many joints to show per attribute. At most 40. |

#### list_joints

```python
list_joints(path: str, pattern: str = '*', limit: int = 200)
```

Lists joints with hierarchy information.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the skeleton. |
| `pattern` | `str` | `'*'` | Name pattern, as a Houdini glob. Examples: arm_*, *_L |
| `limit` | `int` | `200` | Upper limit on joints returned. At most 400. |

#### joint_info

```python
joint_info(path: str, joint: str)
```

One joint in detail — hierarchy path, world position, rotation matrix, children, bone length.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the skeleton. |
| `joint` | `str` | required | Joint name. Check with list_joints. |

#### pose_joints

```python
pose_joints(path: str, poses: Sequence[dict[str, Any]], comment: str, name: str | None = None, space: Literal['local', 'world'] = 'local', display: bool = False)
```

Rotates or moves joints. Descendants follow through FK.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the skeleton. It must have a transform attribute. |
| `poses` | `Sequence[dict[str, Any]]` | required | Pose list. Each entry has these keys. joint     - joint name. rotate    - [rx, ry, rz] in degrees, XYZ order. 0 if omitted. translate - [tx, ty, tz]. 0 if omitted. |
| `comment` | `str` | required | What this pose is, in English. Example: Bend elbow 45 degrees |
| `name` | `str \| None` | `None` | Node name. pose if omitted. Choose a name that shows its role. |
| `space` | `Literal['local', 'world']` | `'local'` | local or world. See above. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### compare_poses

```python
compare_poses(path: str, reference: str, limit: int = 20, mapping: dict[str, str] | None = None)
```

Compares, at one frame, how far paired joints of two skeletons are apart.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Skeleton SOP path to compare. |
| `reference` | `str` | required | Skeleton SOP path used as the reference. Usually the bind pose. |
| `limit` | `int` | `20` | How many of the most-moved joints to show. At most 100. |
| `mapping` | `dict[str, str] \| None` | `None` | {joint on the path side: joint on the reference side}. Same names are paired if omitted. |

### `skin`

Create, read and apply skin weights.

#### capture_skin

```python
capture_skin(mesh: str, skeleton: str, comment: str, name: str | None = None, method: Literal['proximity', 'biharmonic'] = 'proximity', max_influences: int = 4, dropoff: float | None = None, normalize: bool = True, display: bool = False)
```

Attaches a mesh to a skeleton and returns statistics on the result.

| Argument | Type | Default | Description |
|---|---|---|---|
| `mesh` | `str` | required | Mesh SOP path that becomes the skin. |
| `skeleton` | `str` | required | Skeleton SOP path. Must be in the bind pose. |
| `comment` | `str` | required | What is being captured, in English. Example: Capture body mesh to spine joints |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `method` | `Literal['proximity', 'biharmonic']` | `'proximity'` | proximity (distance-based, fast) or biharmonic (solves inside the mesh; smooth but slow). |
| `max_influences` | `int` | `4` | Upper limit on joints attached to one point. |
| `dropoff` | `float \| None` | `None` | Distance falloff. Node default if omitted. |
| `normalize` | `bool` | `True` | Whether to make the weights sum to 1. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### weight_stats

```python
weight_stats(path: str, top: int = 12)
```

Returns statistics on the distribution of all skin weights.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of a SOP node with boneCapture. |
| `top` | `int` | `12` | How many of the most influential joints to show. At most 100. |

#### find_unweighted_points

```python
find_unweighted_points(path: str, limit: int = 20)
```

Finds points attached to nothing. These stay in place when deformed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of a SOP node with boneCapture. |
| `limit` | `int` | `20` | How many points to show. At most 100. |

#### joint_influence

```python
joint_influence(path: str, joint: str, limit: int = 20)
```

Shows which points one joint pulls and how much.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of a SOP node with boneCapture. |
| `joint` | `str` | required | Joint name. Check top_joints in weight_stats. |
| `limit` | `int` | `20` | How many of the most heavily weighted points to show. At most 100. |

#### deform_skin

```python
deform_skin(rest: str, capture_pose: str, animated_pose: str, comment: str, name: str | None = None, display: bool = False)
```

Deforms a skin to a pose and returns a measurement of whether it actually moved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `rest` | `str` | required | Captured mesh SOP path (the one with boneCapture). |
| `capture_pose` | `str` | required | Bind pose skeleton SOP path. |
| `animated_pose` | `str` | required | Target pose skeleton SOP path. |
| `comment` | `str` | required | What is being deformed, in English. Example: Deform body to bent elbow pose |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### fix_weights

```python
fix_weights(path: str, comment: str, normalize: bool = True, prune_below: float | None = None, max_influences: int | None = None, smooth_iterations: int = 0, smooth_strength: float = 0.5, name: str | None = None, display: bool = False)
```

Fixes skin weights — smoothing, pruning small weights, limiting influences, normalizing to 1. Returns before/after summaries.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Skin SOP path with boneCapture. |
| `comment` | `str` | required | What is being fixed, in English. Example: Clean up weights to 4 influences for game |
| `normalize` | `bool` | `True` | Whether to make each point's weights sum to 1. |
| `prune_below` | `float \| None` | `None` | Weights below this are dropped to 0. 0 drops only negatives. Example: 0.01 |
| `max_influences` | `int \| None` | `None` | Upper limit on joints kept per point. The largest weights are kept. |
| `smooth_iterations` | `int` | `0` | How many times to repeat neighbor averaging. 0 means no smoothing. At most 50. |
| `smooth_strength` | `float` | `0.5` | Fraction blended towards neighbors per iteration. 0-1. Default 0.5. |
| `name` | `str \| None` | `None` | Node name prefix. fix_weights if omitted. Choose a name that shows its role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

### `apexgraph`

Reads APEX rig graphs, writes them with APEX Script, and gets compile errors back.

#### apex_graph_info

```python
apex_graph_info(path: str, nodes: bool = False, pattern: str = '*', limit: int = 50, parms: bool = True)
```

Summarizes the structure of an APEX rig graph — node, wire and port counts, callback distribution, errors. Also gives the node list.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the APEX graph. |
| `nodes` | `bool` | `False` | Whether to include the node list (node_list). |
| `pattern` | `str` | `'*'` | With nodes=True, node name pattern in APEX matching syntax. Examples: arm_*, *ik* |
| `limit` | `int` | `50` | With nodes=True, upper limit on nodes returned. At most 200. |
| `parms` | `bool` | `True` | With nodes=True, whether to include parameters and port names. |

#### apex_rig_script

```python
apex_rig_script(path: str)
```

Decompiles an APEX graph into APEX Script code and returns it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP node that outputs the APEX graph. |

#### apex_callbacks

```python
apex_callbacks(pattern: str = '*', limit: int = 50, include_hidden: bool = False, kind: Literal['callback', 'subgraph'] = 'callback')
```

Searches the APEX callback and subgraph registry: the list of operations usable in rig graphs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | `'*'` | Name pattern. Examples: *ik*, fbik::*, Transform*, component::* |
| `limit` | `int` | `50` | Upper limit on results. At most 200. |
| `include_hidden` | `bool` | `False` | Whether to include callbacks hidden for internal use. Only for kind="callback". |
| `kind` | `Literal['callback', 'subgraph']` | `'callback'` | callback (callback operations) or subgraph (subgraphs and rig components). |

#### apex_callback_info

```python
apex_callback_info(name: str)
```

The signature of one APEX callback or subgraph — input/output names and types, parameter defaults.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Callback or subgraph name. Pass the name found with apex_callbacks as is. |

#### build_fk_rig

```python
build_fk_rig(skeleton: str, comment: str, name: str | None = None, display: bool = False)
```

Builds an APEX FK rig graph from a skeleton — a wrapper around the `apex::buildfkgraph` node.

| Argument | Type | Default | Description |
|---|---|---|---|
| `skeleton` | `str` | required | Skeleton SOP path. It must have a transform attribute (one that went through create_skeleton or kinefx::rigdoctor). |
| `comment` | `str` | required | What this rig is, in English. Example: FK rig for test tube character |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### apex_script_apply

```python
apex_script_apply(path: str, code: str, comment: str, name: str | None = None, display: bool = False)
```

Writes code into an APEX Script SOP, compiles it, and returns the errors and the resulting graph.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | If it is an existing apex::script SOP, its code is replaced. If it is another SOP, an apex::script is created after it and wired to input 0. If it is a geo network, one is created with no input. |
| `code` | `str` | required | The whole APEX Script code. Replaces the existing code. |
| `comment` | `str` | required | What this script does, in English. Example: Add IK solver to arm chain |
| `name` | `str \| None` | `None` | Node name when creating one. Choose a name that shows its role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

### `character`

Brings FBX characters in and exports them.

#### import_character

```python
import_character(fbx_file: str, comment: str, parent: str = '/obj', name: str | None = None, animation_file: str | None = None, display: bool = False)
```

Brings an FBX character (skin + skeleton + animation) into KineFX and verifies the three outputs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `fbx_file` | `str` | required | .fbx path to bring in. Houdini variables such as $HIP can be used. |
| `comment` | `str` | required | What this character is, in English. Example: Hero character from rigging dept |
| `parent` | `str` | `'/obj'` | Where to create it. For /obj a new geo node is created; for a geo node path it is created inside. |
| `name` | `str \| None` | `None` | Node name prefix. Derived from the file name if omitted. Choose a name that shows its role. |
| `animation_file` | `str \| None` | `None` | Path of another .fbx to take the animation from. If omitted, fbx_file's animation is used. |
| `display` | `bool` | `False` | True moves the display/render flags to the rest output null. Default False - the node you are looking at stays displayed. When parent is /obj a new geo is created and, having nothing else in it, is always displayed. |

#### export_character_fbx

```python
export_character_fbx(path: str, file: str, comment: str, frame_range: Sequence[float] | None = None, capture_pose: str | None = None, animated_pose: str | None = None, name: str | None = None)
```

Exports a character (skin + skeleton + animation) to FBX, using the ROP FBX Character Output.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Skin mesh SOP (with boneCapture). Or a character node with three outputs (fbxcharacterimport and so on) — then its three outputs are wired without capture_pose/animated_pose. |
| `file` | `str` | required | .fbx path to write, such as $HIP/export/hero.fbx. |
| `comment` | `str` | required | What this export is, in English. Example: Export retargeted walk for game |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Omit for a static character. |
| `capture_pose` | `str \| None` | `None` | Bind pose skeleton SOP. Required when path has a single output. |
| `animated_pose` | `str \| None` | `None` | Animated skeleton SOP. If omitted, one frame of the bind pose is exported. |
| `name` | `str \| None` | `None` | ROP node name. fbx_character_out if omitted. Reused if one with the same name exists. |

### `motion`

MotionClip — handles skeleton animation as one unit.

#### motionclip_info

```python
motionclip_info(path: str, limit: int = 10)
```

Summarizes a MotionClip — sample count, frame range, root travel, the joints that move most.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of a SOP that outputs a MotionClip, such as kinefx::motionclip. Given a skeleton, says to use skeleton_to_motionclip first. |
| `limit` | `int` | `10` | How many of the most-moving joints to show. At most 50. |

#### skeleton_to_motionclip

```python
skeleton_to_motionclip(path: str, comment: str, frame_range: Sequence[float] | None = None, name: str | None = None, display: bool = False)
```

Bakes an animated skeleton into a MotionClip (kinefx::motionclip) and summarizes it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Animated skeleton SOP path. Example: <name>_animated_pose from import_character. |
| `comment` | `str` | required | What this clip is, in English. Example: Walk cycle clip for retarget |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If step is not 1, the sample rate is set to scene fps / step. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. Choose a name that shows its role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

### `retarget`

Retargeting — moves one skeleton's animation onto another skeleton and measures the result.

#### retarget_skeleton

```python
retarget_skeleton(source: str, target: str, comment: str, mapping: dict[str, str] | None = None, name: str | None = None, display: bool = False)
```

Builds a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | Source skeleton SOP with the animation. Example: animated_pose of a mocap FBX. |
| `target` | `str` | required | Target skeleton SOP that receives it, in the rest (bind) pose. Example: capture_pose. |
| `comment` | `str` | required | What this retarget is, in English. Example: Retarget mocap kicks onto hero |
| `mapping` | `dict[str, str] \| None` | `None` | {target joint: source joint}. If omitted, pairs by same name, then by name ignoring namespace, case and symbols. Required when the naming schemes differ. |
| `name` | `str \| None` | `None` | Node name prefix. retarget if omitted. Choose a name that shows its role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False - the node you are looking at stays displayed. |

#### retarget_report

```python
retarget_report(source: str, target: str, mapping: dict[str, str] | None = None, frame_range: Sequence[float] | None = None, feet: Sequence[str] | None = None, contact_tolerance: float = 0.02)
```

Measures frame by frame whether the retargeted result follows the source motion — rotation error, root travel, foot sliding.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | Source animated skeleton SOP. |
| `target` | `str` | required | Retargeted target skeleton SOP. Example: <name>_out from retarget_skeleton. |
| `mapping` | `dict[str, str] \| None` | `None` | {target joint: source joint}. If omitted, the target's mapping attribute (set by mappoints), then same names. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If omitted, the source's clipinfo range, otherwise the playback range. At most 120 frames are evaluated, evenly chosen. |
| `feet` | `Sequence[str] \| None` | `None` | Target joint names to measure sliding on. If omitted, joints whose names contain foot/ankle/toe/ball (at most 4). |
| `contact_tolerance` | `float` | `0.02` | Height for ground contact, as a fraction of the target's height (0.02 = 2%). |

### `check`

Validate whether a rig is correct.

#### validate_rig

```python
validate_rig(skeleton: str, skin: str | None = None, max_influences: int = 4)
```

Checks whether a rig is correct. The flagship of this pack.

| Argument | Type | Default | Description |
|---|---|---|---|
| `skeleton` | `str` | required | Skeleton SOP path. |
| `skin` | `str \| None` | `None` | Skin mesh SOP path with boneCapture. If omitted, only the skeleton is checked. |
| `max_influences` | `int` | `4` | Number of influencing joints allowed per point. Game engines usually use 4. |
