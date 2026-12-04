# houdini_mcp_rig

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_rig.json` |
| requires | `houdini_mcp` |
| Tools | 25 |
| Modules (`TOOL_MODULES`) | `skeleton`, `skin`, `apexgraph`, `character`, `motion`, `retarget`, `check` |

## Overview

Rigging tools: skeletons, skin weights, APEX rig graphs, character FBX, motion clips, retargeting, rig validation.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`kinefx-apex-rigging`](python3.13libs/houdini_mcp_rig/skills/kinefx-apex-rigging/SKILL.md) | Build, animate and check character rigs in Houdini with the rig package tools - FBX character import and export, KineFX skeletons and poses, skin capture, weight analysis and repair, MotionClips, retargeting, APEX rig graphs (read, decompile, write via APEX Script) and rig validation. Use when importing or exporting an FBX character, creating or inspecting a skeleton, skinning a mesh, fixing weights or deformation problems, retargeting mocap, reading or writing APEX rigs, or validating a rig before export. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_skeleton`](#create_skeleton) | `skeleton` | Create a KineFX skeleton from a joint list. | ✓ |
| [`skeleton_info`](#skeleton_info) | `skeleton` | Summarize a whole skeleton: joint count, roots, depth, bone lengths, attributes. |  |
| [`list_joints`](#list_joints) | `skeleton` | List joints with hierarchy info: name, parent, depth, child count, world position. |  |
| [`joint_info`](#joint_info) | `skeleton` | Detail for one joint: chain to root, world position, rotation matrix, children, bone length. |  |
| [`pose_joints`](#pose_joints) | `skeleton` | Rotate or translate joints; descendants follow via FK. | ✓ |
| [`compare_poses`](#compare_poses) | `skeleton` | Compare paired joints of two skeletons at one frame: how far apart are they. |  |
| [`capture_skin`](#capture_skin) | `skin` | Bind a mesh to a skeleton and return statistics on the result. | ✓ |
| [`weight_stats`](#weight_stats) | `skin` | Report skin weight distribution: weight sums, influences per point, per-joint load. |  |
| [`find_unweighted_points`](#find_unweighted_points) | `skin` | Find points bound to no joint (they stay in place when deformed). |  |
| [`joint_influence`](#joint_influence) | `skin` | Show which points one joint drives and how strongly. |  |
| [`deform_skin`](#deform_skin) | `skin` | Deform skin to a pose and measure whether it actually moved. | ✓ |
| [`fix_weights`](#fix_weights) | `skin` | Fix skin weights: smooth, prune small weights, cap influences, normalize; returns before/after summaries. | ✓ |
| [`apex_graph_info`](#apex_graph_info) | `apexgraph` | Summarize an APEX rig graph: node/wire/port counts, callback distribution, errors; optionally list nodes. |  |
| [`apex_rig_script`](#apex_rig_script) | `apexgraph` | Decompile an APEX graph into APEX script code. |  |
| [`apex_callbacks`](#apex_callbacks) | `apexgraph` | Search the APEX callback/subgraph registry: the operations usable in a rig graph. |  |
| [`apex_callback_info`](#apex_callback_info) | `apexgraph` | Signature of one APEX callback or subgraph: input/output names and types, parameter defaults. |  |
| [`build_fk_rig`](#build_fk_rig) | `apexgraph` | Build an APEX FK rig graph from a skeleton (wraps `apex::buildfkgraph`). | ✓ |
| [`apex_script_apply`](#apex_script_apply) | `apexgraph` | Write code into an APEX Script SOP, compile it, and return errors and the resulting graph. | ✓ |
| [`import_character`](#import_character) | `character` | Import an FBX character (skin + skeleton + animation) into KineFX and verify its three outputs. | ✓ |
| [`export_character_fbx`](#export_character_fbx) | `character` | Export a character (skin + skeleton + animation) to FBX through a ROP FBX Character Output. | ✓ |
| [`motionclip_info`](#motionclip_info) | `motion` | Summarize a MotionClip: sample count, frame range, root travel, most-moving joints. |  |
| [`skeleton_to_motionclip`](#skeleton_to_motionclip) | `motion` | Bake an animated skeleton into a MotionClip (kinefx::motionclip) and summarize it. | ✓ |
| [`retarget_skeleton`](#retarget_skeleton) | `retarget` | Build a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton. | ✓ |
| [`retarget_report`](#retarget_report) | `retarget` | Measure per frame whether a retargeted result follows the source motion: rotation error, root travel, foot sliding. |  |
| [`validate_rig`](#validate_rig) | `check` | Validate a rig with numeric checks; run it before moving to the next rigging step. |  |

## Details by module

### `skeleton`

Create, read and pose KineFX skeletons.

#### create_skeleton

```python
create_skeleton(parent: str, joints: Sequence[dict[str, Any]], comment: str, name: str | None = None, display: bool = False)
```

Create a KineFX skeleton from a joint list.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network to build in, usually a geo node under /obj. |
| `joints` | `Sequence[dict[str, Any]]` | required | Joint list. Each item has these keys: name     - Joint name (English), must be unique. position - World position [x, y, z]. parent   - Parent joint name. Omit or null for a root. |
| `comment` | `str` | required | What this skeleton is, in English. E.g. "Three joint test skeleton". |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### skeleton_info

```python
skeleton_info(path: str, attributes: bool = False, limit: int = 12)
```

Summarize a whole skeleton: joint count, roots, depth, bone lengths, attributes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the skeleton. |
| `attributes` | `bool` | `False` | Also return point attribute roles and sample values. |
| `limit` | `int` | `12` | With attributes=True, joints sampled per attribute. Max 40. |

#### list_joints

```python
list_joints(path: str, pattern: str = '*', limit: int = 200)
```

List joints with hierarchy info: name, parent, depth, child count, world position.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the skeleton. |
| `pattern` | `str` | `'*'` | Name pattern (Houdini glob), e.g. arm_*, *_L. Default all. |
| `limit` | `int` | `200` | Max joints returned. Max 400. |

#### joint_info

```python
joint_info(path: str, joint: str)
```

Detail for one joint: chain to root, world position, rotation matrix, children, bone length.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the skeleton. |
| `joint` | `str` | required | Joint name; look it up with list_joints. |

#### pose_joints

```python
pose_joints(path: str, poses: Sequence[dict[str, Any]], comment: str, name: str | None = None, space: Literal['local', 'world'] = 'local', display: bool = False)
```

Rotate or translate joints; descendants follow via FK.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the skeleton. Needs a transform attribute. |
| `poses` | `Sequence[dict[str, Any]]` | required | Pose list. Each item has these keys: joint     - Joint name. rotate    - [rx, ry, rz] in degrees, XYZ order. Default 0. translate - [tx, ty, tz]. Default 0. |
| `comment` | `str` | required | What this pose is, in English. E.g. "Bend elbow 45 degrees". |
| `name` | `str \| None` | `None` | Node name. Default "pose"; name it by role. |
| `space` | `Literal['local', 'world']` | `'local'` | "local" or "world" (see above). |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### compare_poses

```python
compare_poses(path: str, reference: str, limit: int = 20, mapping: dict[str, str] | None = None)
```

Compare paired joints of two skeletons at one frame: how far apart are they.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path of the skeleton to compare. |
| `reference` | `str` | required | SOP path of the reference skeleton, usually the bind pose. |
| `limit` | `int` | `20` | Max most-moved joints shown. Max 100. |
| `mapping` | `dict[str, str] \| None` | `None` | {joint on path: joint on reference}. Default pairs same names. |

### `skin`

Create, analyze, fix and apply skin weights (boneCapture).

#### capture_skin

```python
capture_skin(mesh: str, skeleton: str, comment: str, name: str | None = None, method: Literal['proximity', 'biharmonic'] = 'proximity', max_influences: int = 4, dropoff: float | None = None, normalize: bool = True, display: bool = False)
```

Bind a mesh to a skeleton and return statistics on the result.

| Argument | Type | Default | Description |
|---|---|---|---|
| `mesh` | `str` | required | SOP path of the mesh to skin. |
| `skeleton` | `str` | required | SOP path of the skeleton; must be in the bind pose. |
| `comment` | `str` | required | What is being captured, in English. E.g. "Capture body mesh to spine joints". |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `method` | `Literal['proximity', 'biharmonic']` | `'proximity'` | "proximity" (distance based, fast) or "biharmonic" (solves inside the mesh; smoother but slow). |
| `max_influences` | `int` | `4` | Max joints bound per point. |
| `dropoff` | `float \| None` | `None` | Distance falloff. Node default if omitted. |
| `normalize` | `bool` | `True` | Normalize weights to sum to 1. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### weight_stats

```python
weight_stats(path: str, top: int = 12)
```

Report skin weight distribution: weight sums, influences per point, per-joint load.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path carrying boneCapture. |
| `top` | `int` | `12` | Max highest-influence joints shown. Max 100. |

#### find_unweighted_points

```python
find_unweighted_points(path: str, limit: int = 20)
```

Find points bound to no joint (they stay in place when deformed).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path carrying boneCapture. |
| `limit` | `int` | `20` | Max points listed per group. Max 100. |

#### joint_influence

```python
joint_influence(path: str, joint: str, limit: int = 20)
```

Show which points one joint drives and how strongly.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path carrying boneCapture. |
| `joint` | `str` | required | Joint name; see top_joints from weight_stats. |
| `limit` | `int` | `20` | Max highest-weight points shown. Max 100. |

#### deform_skin

```python
deform_skin(rest: str, capture_pose: str, animated_pose: str, comment: str, name: str | None = None, display: bool = False)
```

Deform skin to a pose and measure whether it actually moved.

| Argument | Type | Default | Description |
|---|---|---|---|
| `rest` | `str` | required | SOP path of the captured mesh (carrying boneCapture). |
| `capture_pose` | `str` | required | SOP path of the bind-pose skeleton. |
| `animated_pose` | `str` | required | SOP path of the target-pose skeleton. |
| `comment` | `str` | required | What is deformed, in English. E.g. "Deform body to bent elbow pose". |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### fix_weights

```python
fix_weights(path: str, comment: str, normalize: bool = True, prune_below: float | None = None, max_influences: int | None = None, smooth_iterations: int = 0, smooth_strength: float = 0.5, name: str | None = None, display: bool = False)
```

Fix skin weights: smooth, prune small weights, cap influences, normalize; returns before/after summaries.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path of the skin carrying boneCapture. |
| `comment` | `str` | required | What is fixed, in English. E.g. "Clean up weights to 4 influences for game". |
| `normalize` | `bool` | `True` | Normalize each point's weights to sum to 1. |
| `prune_below` | `float \| None` | `None` | Zero weights smaller than this; 0 drops only negatives. E.g. 0.01. |
| `max_influences` | `int \| None` | `None` | Max joints kept per point, largest weights first. |
| `smooth_iterations` | `int` | `0` | Neighbour-average passes; 0 disables smoothing. Max 50. |
| `smooth_strength` | `float` | `0.5` | Fraction blended toward neighbours per pass, in (0, 1]. Default 0.5. |
| `name` | `str \| None` | `None` | Node name prefix. Default "fix_weights"; name it by role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

### `apexgraph`

Read APEX rig graphs, write them as APEX script, and get compile errors back.

#### apex_graph_info

```python
apex_graph_info(path: str, nodes: bool = False, pattern: str = '*', limit: int = 50, parms: bool = True)
```

Summarize an APEX rig graph: node/wire/port counts, callback distribution, errors; optionally list nodes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the APEX graph. |
| `nodes` | `bool` | `False` | Also return the node list (node_list). |
| `pattern` | `str` | `'*'` | With nodes=True, node name pattern (APEX matching syntax), e.g. arm_*, *ik*. |
| `limit` | `int` | `50` | With nodes=True, max nodes returned. Max 200. |
| `parms` | `bool` | `True` | With nodes=True, also return parameters and port names. |

#### apex_rig_script

```python
apex_rig_script(path: str)
```

Decompile an APEX graph into APEX script code.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs the APEX graph. |

#### apex_callbacks

```python
apex_callbacks(pattern: str = '*', limit: int = 50, include_hidden: bool = False, kind: Literal['callback', 'subgraph'] = 'callback')
```

Search the APEX callback/subgraph registry: the operations usable in a rig graph.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str` | `'*'` | Name pattern, e.g. *ik*, fbik::*, Transform*, component::*. |
| `limit` | `int` | `50` | Max entries returned. Max 200. |
| `include_hidden` | `bool` | `False` | Include internal hidden callbacks. Only for kind="callback". |
| `kind` | `Literal['callback', 'subgraph']` | `'callback'` | "callback" (callback operations) or "subgraph" (subgraphs / rig components). |

#### apex_callback_info

```python
apex_callback_info(name: str)
```

Signature of one APEX callback or subgraph: input/output names and types, parameter defaults.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Callback or subgraph name, exactly as found with apex_callbacks. |

#### build_fk_rig

```python
build_fk_rig(skeleton: str, comment: str, name: str | None = None, display: bool = False)
```

Build an APEX FK rig graph from a skeleton (wraps `apex::buildfkgraph`).

| Argument | Type | Default | Description |
|---|---|---|---|
| `skeleton` | `str` | required | SOP path of the skeleton; needs a transform attribute (from create_skeleton or a node downstream of kinefx::rigdoctor). |
| `comment` | `str` | required | What this rig is, in English. E.g. "FK rig for test tube character". |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### apex_script_apply

```python
apex_script_apply(path: str, code: str, comment: str, name: str | None = None, display: bool = False)
```

Write code into an APEX Script SOP, compile it, and return errors and the resulting graph.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | An existing apex::script SOP has its code replaced. Any other SOP gets a new apex::script wired to input 0 after it. A geo network gets one with no input. |
| `code` | `str` | required | The whole APEX script, replacing any existing code. |
| `comment` | `str` | required | What this script does, in English. E.g. "Add IK solver to arm chain". |
| `name` | `str \| None` | `None` | Node name when creating a new one; name it by role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

### `character`

Import FBX characters into KineFX and export them through a ROP.

#### import_character

```python
import_character(fbx_file: str, comment: str, parent: str = '/obj', name: str | None = None, animation_file: str | None = None, display: bool = False)
```

Import an FBX character (skin + skeleton + animation) into KineFX and verify its three outputs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `fbx_file` | `str` | required | .fbx to import. Houdini variables such as $HIP are allowed. |
| `comment` | `str` | required | What this character is, in English. E.g. "Hero character from rigging dept". |
| `parent` | `str` | `'/obj'` | Where to build. /obj creates a new geo node; a geo node path builds inside it. |
| `name` | `str \| None` | `None` | Node name prefix. Defaults to the file name; name it by role. |
| `animation_file` | `str \| None` | `None` | .fbx to take the animation from, if different. Defaults to the animation in fbx_file. |
| `display` | `bool` | `False` | True moves the display/render flags to the rest-output null. Default False leaves the currently displayed node alone. When parent is /obj a new geo is created with nothing displayed yet, so it is always displayed. |

#### export_character_fbx

```python
export_character_fbx(path: str, file: str, comment: str, frame_range: Sequence[float] | None = None, capture_pose: str | None = None, animated_pose: str | None = None, name: str | None = None)
```

Export a character (skin + skeleton + animation) to FBX through a ROP FBX Character Output.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Skin mesh SOP (carrying boneCapture), or a three-output character node (fbxcharacterimport etc.), in which case the three outputs are wired without capture_pose/animated_pose. |
| `file` | `str` | required | .fbx path to write, e.g. $HIP/export/hero.fbx. |
| `comment` | `str` | required | What this export is, in English. E.g. "Export retargeted walk for game". |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Omit for a static character. |
| `capture_pose` | `str \| None` | `None` | Bind-pose skeleton SOP. Required when path has a single output. |
| `animated_pose` | `str \| None` | `None` | Animated skeleton SOP. If omitted, a single bind-pose frame is exported. |
| `name` | `str \| None` | `None` | ROP node name. Default "fbx_character_out"; reused if it exists. |

### `motion`

Bake skeleton animation into a MotionClip and summarize it.

#### motionclip_info

```python
motionclip_info(path: str, limit: int = 10)
```

Summarize a MotionClip: sample count, frame range, root travel, most-moving joints.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path that outputs a MotionClip, such as kinefx::motionclip. Passing a plain skeleton fails with a hint to use skeleton_to_motionclip first. |
| `limit` | `int` | `10` | Max most-moving joints shown. Max 50. |

#### skeleton_to_motionclip

```python
skeleton_to_motionclip(path: str, comment: str, frame_range: Sequence[float] | None = None, name: str | None = None, display: bool = False)
```

Bake an animated skeleton into a MotionClip (kinefx::motionclip) and summarize it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path of the animated skeleton, e.g. import_character's <name>_animated_pose. |
| `comment` | `str` | required | What this clip is, in English. E.g. "Walk cycle clip for retarget". |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. If step is not 1 the sample rate is set to scene fps / step. |
| `name` | `str \| None` | `None` | Node name. Houdini picks one if omitted; name it by role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

### `retarget`

Retarget animation from one skeleton to another and measure the result.

#### retarget_skeleton

```python
retarget_skeleton(source: str, target: str, comment: str, mapping: dict[str, str] | None = None, name: str | None = None, display: bool = False)
```

Build a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path of the animated source skeleton, e.g. a mocap FBX's animated_pose. |
| `target` | `str` | required | SOP path of the target skeleton in rest (bind) pose, e.g. capture_pose. |
| `comment` | `str` | required | What this retarget is, in English. E.g. "Retarget mocap kicks onto hero". |
| `mapping` | `dict[str, str] \| None` | `None` | {target joint: source joint}. If omitted, pairs by identical name, then by name ignoring namespace/case/symbols. Required when the naming schemes differ. |
| `name` | `str \| None` | `None` | Node name prefix. Default "retarget"; name it by role. |
| `display` | `bool` | `False` | True moves the display/render flags to the result node. Default False leaves the currently displayed node alone. |

#### retarget_report

```python
retarget_report(source: str, target: str, mapping: dict[str, str] | None = None, frame_range: Sequence[float] | None = None, feet: Sequence[str] | None = None, contact_tolerance: float = 0.02)
```

Measure per frame whether a retargeted result follows the source motion: rotation error, root travel, foot sliding.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path of the source animated skeleton. |
| `target` | `str` | required | SOP path of the retargeted skeleton, e.g. retarget_skeleton's <name>_out. |
| `mapping` | `dict[str, str] \| None` | `None` | {target joint: source joint}. If omitted, uses the target's mapping attribute (set by mappoints), then identical names. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] or [start, end, step]. Defaults to the source clipinfo range, else the playback range. At most 120 frames are sampled evenly. |
| `feet` | `Sequence[str] \| None` | `None` | Target joint names to measure sliding on. Default: joints whose names contain foot/ankle/toe/ball (up to 4). |
| `contact_tolerance` | `float` | `0.02` | Ground-contact height as a fraction of target height (0.02 = 2%). |

### `check`

Validate that a rig is correct: hierarchy, names, joint orientation, skin weights, bind pose.

#### validate_rig

```python
validate_rig(skeleton: str, skin: str | None = None, max_influences: int = 4)
```

Validate a rig with numeric checks; run it before moving to the next rigging step.

| Argument | Type | Default | Description |
|---|---|---|---|
| `skeleton` | `str` | required | SOP path of the skeleton. |
| `skin` | `str \| None` | `None` | SOP path of the skin mesh carrying boneCapture. If omitted, only the skeleton is checked. |
| `max_influences` | `int` | `4` | Max influences allowed per point. Game engines usually use 4. |
