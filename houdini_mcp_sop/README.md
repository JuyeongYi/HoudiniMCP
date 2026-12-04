# houdini_mcp_sop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_sop.json` |
| requires | `houdini_mcp` |
| Tools | 13 |
| Modules (`TOOL_MODULES`) | `create`, `attribs`, `typeinfo`, `uv`, `loops`, `check`, `query` |

## Overview

SOP tool pack: merge and copy to points, loop blocks, attributes with explicit type info, and checks (mesh validity, UV quality, before/after cook reports, nearest/ray/volume queries). Single-node edits such as bevel, extrude, transform, boolean or UV projection need no tool here: use create_node + set_parms (base).

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`sop-procedural-modeling`](python3.13libs/houdini_mcp_sop/skills/sop-procedural-modeling/SKILL.md) | Build and edit SOP geometry procedurally - nodes from the base pack (create_network / create_node + set_parms), and the sop package tools for what generic creation cannot do: merge and copy-to-points with input reports, for-each loops, attributes with explicit type info, and mesh/UV/SOP reports and geometric queries - checking measured results after each step. Use when modelling in SOPs, preparing geometry for simulation or export, or fixing topology, groups, attribute meaning or UVs. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`copy_to_points`](#copy_to_points) | `create` | Copy the source geometry onto each point of the target. | ✓ |
| [`merge_sops`](#merge_sops) | `create` | Merge several SOPs into one (Merge SOP), reporting per-input counts and attributes that differ between inputs. | ✓ |
| [`export_attribute`](#export_attribute) | `attribs` | Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array). |  |
| [`create_attributes`](#create_attributes) | `attribs` | Create attributes with constant values - each with its class, data type and optional type info - in one detail wrangle. | ✓ |
| [`set_attrib_typeinfo`](#set_attrib_typeinfo) | `typeinfo` | Set the type info (meaning) of existing attributes with one detail wrangle wired after the SOP. | ✓ |
| [`uv_report`](#uv_report) | `uv` | Check that UVs are laid out properly. |  |
| [`create_loop_block`](#create_loop_block) | `loops` | Create a loop block (Block Begin/End pair + metadata node) and wire it after the input SOP. | ✓ |
| [`mesh_report`](#mesh_report) | `check` | Check mesh integrity: open edges, non-manifold edges, flipped faces, degenerate prims, coincident points. |  |
| [`sop_report`](#sop_report) | `check` | Re-cook an existing SOP and compare it before/after against its input. |  |
| [`nearest_point`](#nearest_point) | `query` | Find the points nearest to a given position. |  |
| [`nearest_prim`](#nearest_prim) | `query` | Find the primitive nearest to a given position and the closest point on it. |  |
| [`ray_intersect`](#ray_intersect) | `query` | Cast a ray at the geometry and find where it hits. |  |
| [`volume_info`](#volume_info) | `query` | Return resolution, voxel size and value range of volume/VDB primitives. |  |

## Details by module

### `create`

Tools that combine SOPs: copy geometry onto points, merge inputs.

#### copy_to_points

```python
copy_to_points(source: str, target: str, comment: str, name: str | None = None, target_group: str = '', pack: bool = False, pivot: Literal['origin', 'centroid'] = 'centroid', use_target_orientation: bool = True, display: bool = False)
```

Copy the source geometry onto each point of the target.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path of the geometry to copy. |
| `target` | `str` | required | SOP path whose points are the copy locations. |
| `comment` | `str` | required | Required. What is copied and why, in English. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. copy_merlons |
| `target_group` | `str` | `''` | Group/pattern to use only some target points, e.g. "@type==1" |
| `pack` | `bool` | `False` | If True, pack the copies; saves a lot of memory for large counts. |
| `pivot` | `Literal['origin', 'centroid']` | `'centroid'` | origin / centroid. Which part of the source is placed on each point. |
| `use_target_orientation` | `bool` | `True` | Whether to rotate by the target points' N/up/orient attributes. Create orient with create_attributes([{"name": "orient", "class": "point", "type": "vector4", "typeinfo": "quaternion"}]). |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### merge_sops

```python
merge_sops(inputs: list[str], comment: str, name: str | None = None, display: bool = False)
```

Merge several SOPs into one (Merge SOP), reporting per-input counts and attributes that differ between inputs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `inputs` | `list[str]` | required | SOP paths to merge; they become inputs 0, 1, 2 ... in order. At least one. E.g. ["/obj/house/walls", "/obj/house/roof"] |
| `comment` | `str` | required | Required. What is merged and why, in English. E.g. "Final assembly of the house" |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. merge_house |
| `display` | `bool` | `False` | If True, move the display/render flags to this merge. Default False leaves the currently displayed node alone. Pass True for the final assembly node. |

### `attribs`

Tools that create attributes (with their type info) and export attribute values.

#### export_attribute

```python
export_attribute(path: str, name: str, file_path: str, owner: Literal['point', 'prim', 'vertex'] = 'point')
```

Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `name` | `str` | required | Attribute name. |
| `file_path` | `str` | required | Destination .npy path. The extension is added if missing. Variables such as $HIP are used as-is. |
| `owner` | `Literal['point', 'prim', 'vertex']` | `'point'` | point / prim / vertex. detail is not accepted because it holds a single value. |

#### create_attributes

```python
create_attributes(path: str, comment: str, attributes: list[AttributeSpec], name: str | None = None, display: bool = False)
```

Create attributes with constant values - each with its class, data type and optional type info - in one detail wrangle.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. Why these attributes are needed, in English. |
| `attributes` | `list[AttributeSpec]` | required | The attributes to create, as described above. E.g. [{"name": "pscale", "class": "point", "type": "float", "value": 0.2}, {"name": "orient", "class": "point", "type": "vector4", "typeinfo": "quaternion"}, {"name": "up", "class": "point", "type": "vector", "typeinfo": "vector", "value": [0, 1, 0]}]. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. copy_attribs. Defaults to <source>_attribs. |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `typeinfo`

Set the type info (meaning) of attributes that already exist, with one detail wrangle.

#### set_attrib_typeinfo

```python
set_attrib_typeinfo(path: str, typeinfo: dict[str, TypeInfo], comment: str, name: str | None = None, insert: bool = True, display: bool = False)
```

Set the type info (meaning) of existing attributes with one detail wrangle wired after the SOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP whose output attributes get the type info; the new node is wired after it. |
| `typeinfo` | `dict[str, TypeInfo]` | required | {attribute: value}, e.g. {"rest": "point", "aim": "vector"}. Keys are attribute names on the output of path; the class (point/prim/vertex/detail) is looked up. When a name exists on several classes, write the key as "class:name", e.g. {"prim:N": "normal"}. |
| `comment` | `str` | required | Required. Why the type info is set, in English, e.g. "Mark rest as a position so the Transform moves it". |
| `name` | `str \| None` | `None` | Node name that shows its role. Defaults to <source name>_typeinfo. |
| `insert` | `bool` | `True` | If True, move the downstream connections of path (nodes reading its output 0) onto the new node. If False, the new node is a side branch. |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `uv`

Tools that check UV quality.

#### uv_report

```python
uv_report(path: str, uv_attrib: str = 'uv')
```

Check that UVs are laid out properly.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `uv_attrib` | `str` | `'uv'` | UV attribute name. Default uv. Looked up on vertices first, then points. |

### `loops`

Tools that create SOP loop blocks (For-Each / repeat).

#### create_loop_block

```python
create_loop_block(path: str, comment: str, kind: Literal['feedback', 'pieces', 'count'], iterations: int | None = None, piece_attrib: str | None = None, piece_class: Literal['prim', 'point'] = 'prim', name: str | None = None, display: bool = False)
```

Create a loop block (Block Begin/End pair + metadata node) and wire it after the input SOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path that goes into the loop. |
| `comment` | `str` | required | Required. What this loop repeats, in English. E.g. "Per-piece random rotation of fractured rocks" |
| `kind` | `Literal['feedback', 'pieces', 'count']` | required | feedback / pieces / count. |
| `iterations` | `int \| None` | `None` | Iteration count. Defaults to 10 for feedback/count. For pieces it becomes a test cap: only the first that many pieces run. |
| `piece_attrib` | `str \| None` | `None` | For pieces, the attribute that splits the pieces. If omitted, the prim attribute name is used when present, otherwise each prim (point) is its own piece. |
| `piece_class` | `Literal['prim', 'point']` | `'prim'` | For pieces, the piece unit: prim / point. |
| `name` | `str \| None` | `None` | Node name prefix; yields <name>_begin, <name>_end, <name>_meta. Defaults to foreach / repeat / foreach_count. E.g. rock_pieces |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `check`

Tools that inspect existing SOPs: mesh validity, before/after cook comparison.

#### mesh_report

```python
mesh_report(path: str, tolerance: float = DEFAULT_TOLERANCE, output: int = 0)
```

Check mesh integrity: open edges, non-manifold edges, flipped faces, degenerate prims, coincident points.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to check. |
| `tolerance` | `float` | `DEFAULT_TOLERANCE` | Points closer than this count as coincident; faces with area <= tolerance^2 count as degenerate. Must be > 0. |
| `output` | `int` | `0` | Which output of a multi-output SOP to inspect. Usually 0. |

#### sop_report

```python
sop_report(path: str, compare_to: str | None = None, output: int = 0)
```

Re-cook an existing SOP and compare it before/after against its input.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to inspect. |
| `compare_to` | `str \| None` | `None` | SOP path to compare against. Defaults to the first input of path. |
| `output` | `int` | `0` | Which output of a multi-output SOP to inspect. Usually 0. |

### `query`

Tools that query geometry: nearest, ray, volume.

#### nearest_point

```python
nearest_point(path: str, position: Sequence[float], count: int = 1, max_radius: float | None = None, point_group: str | None = None)
```

Find the points nearest to a given position.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `position` | `Sequence[float]` | required | Reference position (x,y,z). |
| `count` | `int` | `1` | How many points to find. Maximum 100. |
| `max_radius` | `float \| None` | `None` | Ignore points beyond this radius. Omit for no limit. |
| `point_group` | `str \| None` | `None` | Search only inside this group (name or pattern). |

#### nearest_prim

```python
nearest_prim(path: str, position: Sequence[float])
```

Find the primitive nearest to a given position and the closest point on it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `position` | `Sequence[float]` | required | Reference position (x,y,z). |

#### ray_intersect

```python
ray_intersect(path: str, origin: Sequence[float], direction: Sequence[float], max_distance: float | None = None)
```

Cast a ray at the geometry and find where it hits.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `origin` | `Sequence[float]` | required | Ray start point (x,y,z). |
| `direction` | `Sequence[float]` | required | Ray direction (x,y,z). Need not be normalized. |
| `max_distance` | `float \| None` | `None` | Only look this far. Omit for no limit. |

#### volume_info

```python
volume_info(path: str, prim_number: int | None = None)
```

Return resolution, voxel size and value range of volume/VDB primitives.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `prim_number` | `int \| None` | `None` | Primitive number to inspect. Omit to return all volume prims. |
