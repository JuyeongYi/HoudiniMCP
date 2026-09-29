# houdini_mcp_sop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_sop.json` |
| requires | `houdini_mcp` |
| Tools | 29 |
| Modules (`TOOL_MODULES`) | `create`, `polyedit`, `topology`, `attribs`, `groups`, `uv`, `loops`, `check`, `query` |

## Overview

SOP tool pack: create, edit and inspect geometry.

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_primitive`](#create_primitive) | `create` | Create a primitive-shape SOP, cook it and return result statistics. | ✓ |
| [`create_curve`](#create_curve) | `create` | Create a curve from a list of points. | ✓ |
| [`copy_to_points`](#copy_to_points) | `create` | Copy the source geometry onto each point of the target. | ✓ |
| [`merge_sops`](#merge_sops) | `create` | Merge several SOPs into one (Merge SOP), reporting per-input counts and attributes that differ between inputs. | ✓ |
| [`bevel`](#bevel) | `polyedit` | Bevel edges or points (PolyBevel); returns before/after point and prim counts. | ✓ |
| [`extrude_faces`](#extrude_faces) | `polyedit` | Extrude faces (PolyExtrude). For an inset only, pass distance=0 and inset>0. | ✓ |
| [`bridge_edges`](#bridge_edges) | `polyedit` | Create faces between two edge loops (PolyBridge). | ✓ |
| [`revolve_profile`](#revolve_profile) | `polyedit` | Revolve a profile curve around an axis to make a surface of revolution (lathe). | ✓ |
| [`boolean_op`](#boolean_op) | `polyedit` | Boolean operation on two meshes (Boolean SOP). | ✓ |
| [`convert_geometry`](#convert_geometry) | `topology` | Convert primitive types (Convert SOP). | ✓ |
| [`triangulate`](#triangulate) | `topology` | Split polygons into triangles (or into polygons of at most a given side count) (Divide SOP). | ✓ |
| [`remesh_geometry`](#remesh_geometry) | `topology` | Rebuild the mesh with even triangle size (Remesh SOP). | ✓ |
| [`reduce_polygons`](#reduce_polygons) | `topology` | Reduce the polygon count (PolyReduce SOP). | ✓ |
| [`transform_geometry`](#transform_geometry) | `topology` | Move, rotate and scale geometry, or part of it (Transform SOP). | ✓ |
| [`delete_geometry`](#delete_geometry) | `topology` | Delete what a group or pattern selects (Blast SOP). | ✓ |
| [`export_attribute`](#export_attribute) | `attribs` | Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array). |  |
| [`add_normals`](#add_normals) | `attribs` | Create normals (Normal SOP). Notes when N already exists and will be overwritten. | ✓ |
| [`create_attribute`](#create_attribute) | `attribs` | Create an attribute filled with a constant value (AttribCreate SOP). | ✓ |
| [`create_group`](#create_group) | `groups` | Create a group and return **how many elements it actually selected** (GroupCreate SOP). | ✓ |
| [`uv_report`](#uv_report) | `uv` | Check that UVs are laid out properly. |  |
| [`uv_project`](#uv_project) | `uv` | Create UVs by projection (UVProject SOP); returns UV quality metrics too. | ✓ |
| [`auto_uv`](#auto_uv) | `uv` | Unfold UVs automatically and pack them into 0-1; returns quality metrics too. | ✓ |
| [`create_loop_block`](#create_loop_block) | `loops` | Create a loop block (Block Begin/End pair + metadata node) and wire it after the input SOP. | ✓ |
| [`mesh_report`](#mesh_report) | `check` | Check mesh integrity: open edges, non-manifold edges, flipped faces, degenerate prims, coincident points. |  |
| [`sop_report`](#sop_report) | `check` | Re-cook an existing SOP and compare it before/after against its input. |  |
| [`nearest_point`](#nearest_point) | `query` | Find the points nearest to a given position. |  |
| [`nearest_prim`](#nearest_prim) | `query` | Find the primitive nearest to a given position and the closest point on it. |  |
| [`ray_intersect`](#ray_intersect) | `query` | Cast a ray at the geometry and find where it hits. |  |
| [`volume_info`](#volume_info) | `query` | Return resolution, voxel size and value range of volume/VDB primitives. |  |

## Details by module

### `create`

Tools that create geometry from scratch.

#### create_primitive

```python
create_primitive(parent: str, shape: Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic'], comment: str, name: str | None = None, size: Sequence[float] | None = None, center: Sequence[float] | None = None, rotate: Sequence[float] | None = None, divisions: Sequence[int] | None = None, prim_type: Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points'] = 'poly', platonic_solid: Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot'] = 'cube', display: bool = False)
```

Create a primitive-shape SOP, cook it and return result statistics.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network that will hold the SOP, e.g. /obj/castle |
| `shape` | `Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic']` | required | box / sphere / tube / grid / torus / circle / platonic |
| `comment` | `str` | required | Required. What this node is for; saved in the scene, so write it in English. E.g. "Wall body, 20 x 4 x 1.2" |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. wall_body, tower_shaft |
| `size` | `Sequence[float] \| None` | `None` | Shape-specific size values. box=(x,y,z), sphere=(rx,ry,rz), tube=(rad_bottom, rad_top, height), grid=(x,y), torus=(major,minor), circle=(rx,ry), platonic=(radius,). Omit for the node default. |
| `center` | `Sequence[float] \| None` | `None` | Center position (x,y,z). Omit for the origin. |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation (rx,ry,rz) in degrees. Omit for none. |
| `divisions` | `Sequence[int] \| None` | `None` | Division counts. box=(x,y,z), others=(rows,cols), circle=(divs,). |
| `prim_type` | `Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points']` | `'poly'` | poly / polysoup / polymesh / mesh / nurbs / bezier / prim / points. If the shape does not support the value, the error lists the valid ones. |
| `platonic_solid` | `Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot']` | `'cube'` | Only for shape="platonic": tetrahedron / cube / octahedron / icosahedron / dodecahedron / soccerball / teapot. |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### create_curve

```python
create_curve(parent: str, points: Sequence[Sequence[float]], comment: str, name: str | None = None, closed: bool = False, curve_type: Literal['poly', 'nurbs', 'bezier'] = 'poly', display: bool = False)
```

Create a curve from a list of points.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network that will hold the SOP, e.g. /obj/castle |
| `points` | `Sequence[Sequence[float]]` | required | List of point coordinates, e.g. [[0,0,0], [1,2,0], [3,0,0]] |
| `comment` | `str` | required | Required. What this curve is, in English. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. tower_profile, path_spine |
| `closed` | `bool` | `False` | Whether to join the last point back to the first. |
| `curve_type` | `Literal['poly', 'nurbs', 'bezier']` | `'poly'` | poly / nurbs / bezier. |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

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
| `use_target_orientation` | `bool` | `True` | Whether to rotate by the target points' N/up/orient attributes. Create orient with create_attribute(attrib_type="vector4"). |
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

### `polyedit`

Tools that edit polygons: bevel, extrude, bridge, revolve, boolean.

#### bevel

```python
bevel(path: str, comment: str, offset: float = 0.05, group: str = '*', group_type: Literal['edge', 'point', 'prim', 'guess'] = 'edge', divisions: int = 1, shape: Literal['round', 'chamfer', 'crease', 'solid', 'none'] = 'round', name: str | None = None, display: bool = False)
```

Bevel edges or points (PolyBevel); returns before/after point and prim counts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is beveled and why, in English. E.g. "Soften wall top edges, 0.05" |
| `offset` | `float` | `0.05` | Bevel width. Too large relative to the geometry flips polygons. |
| `group` | `str` | `'*'` | Target pattern. Edges: "*" or "p0-1 p1-2"; points/prims: number range. |
| `group_type` | `Literal['edge', 'point', 'prim', 'guess']` | `'edge'` | edge / point / prim / guess. |
| `divisions` | `int` | `1` | Fillet divisions. 1 is angular like a chamfer; higher is rounder. |
| `shape` | `Literal['round', 'chamfer', 'crease', 'solid', 'none']` | `'round'` | round / chamfer / crease / solid / none. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. bevel_wall_top |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### extrude_faces

```python
extrude_faces(path: str, comment: str, distance: float = 0.1, inset: float = 0.0, group: str = '', divisions: int = 1, split_type: Literal['elements', 'components'] = 'elements', output_front: bool = True, output_side: bool = True, output_back: bool = False, name: str | None = None, display: bool = False)
```

Extrude faces (PolyExtrude). For an inset only, pass distance=0 and inset>0.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is extruded and why, in English. E.g. "Extrude merlon tops 0.4 up" |
| `distance` | `float` | `0.1` | Extrusion distance. Negative digs inward. |
| `inset` | `float` | `0.0` | Amount the extruded face shrinks inward. Positive narrows it. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `divisions` | `int` | `1` | Side divisions. |
| `split_type` | `Literal['elements', 'components']` | `'elements'` | elements (face by face) / components (connected pieces together). |
| `output_front` | `bool` | `True` | Keep the extruded front faces. |
| `output_side` | `bool` | `True` | Create the side faces. |
| `output_back` | `bool` | `False` | Keep the back faces at the original position. Turn on when hollowing out. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. extrude_merlon_tops |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### bridge_edges

```python
bridge_edges(path: str, comment: str, source_group: str, destination_group: str, divisions: int = 1, keep_input: bool = True, name: str | None = None, display: bool = False)
```

Create faces between two edge loops (PolyBridge).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. Both loops must be in this geometry. |
| `comment` | `str` | required | Required. What is bridged, in English. |
| `source_group` | `str` | required | Edge/prim group name or pattern of the start loop. |
| `destination_group` | `str` | required | Edge/prim group name or pattern of the end loop. |
| `divisions` | `int` | `1` | Divisions across the bridge. |
| `keep_input` | `bool` | `True` | Keep the original geometry as well. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. bridge_tower_to_wall |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### revolve_profile

```python
revolve_profile(path: str, comment: str, axis: Sequence[float] | None = None, origin: Sequence[float] | None = None, divisions: int = 16, begin_angle: float = 0.0, end_angle: float = 360.0, cap: bool = False, name: str | None = None, display: bool = False)
```

Revolve a profile curve around an axis to make a surface of revolution (lathe).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path that outputs the profile curve. |
| `comment` | `str` | required | Required. What is made, in English. E.g. "Revolve tower profile into cone roof" |
| `axis` | `Sequence[float] \| None` | `None` | Axis direction (x,y,z). Default (0,1,0), the Y axis. |
| `origin` | `Sequence[float] \| None` | `None` | Point the axis passes through (x,y,z). Default the origin. |
| `divisions` | `int` | `16` | Divisions around the circumference. Higher is smoother. |
| `begin_angle` | `float` | `0.0` | Start angle in degrees, for partial revolves. |
| `end_angle` | `float` | `360.0` | End angle in degrees. 360 is a full turn. |
| `cap` | `bool` | `False` | Whether to close the ends of a partial revolve. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. revolve_tower_roof |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### boolean_op

```python
boolean_op(path_a: str, path_b: str, comment: str, operation: Literal['union', 'intersect', 'subtract', 'shatter', 'seam'] = 'union', subtract_order: Literal['aminusb', 'bminusa', 'both'] = 'aminusb', a_is_solid: bool = True, b_is_solid: bool = True, name: str | None = None, display: bool = False)
```

Boolean operation on two meshes (Boolean SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path_a` | `str` | required | SOP path of input A. |
| `path_b` | `str` | required | SOP path of input B. |
| `comment` | `str` | required | Required. What is cut and why, in English. E.g. "Cut window openings out of wall body" |
| `operation` | `Literal['union', 'intersect', 'subtract', 'shatter', 'seam']` | `'union'` | union / intersect / subtract / shatter / seam. |
| `subtract_order` | `Literal['aminusb', 'bminusa', 'both']` | `'aminusb'` | For operation="subtract": aminusb / bminusa / both. |
| `a_is_solid` | `bool` | `True` | Treat A as a filled solid. False treats it as a surface. |
| `b_is_solid` | `bool` | `True` | Treat B as a filled solid. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. cut_windows |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `topology`

Tools that change topology: convert, triangulate, remesh, reduce, transform, delete.

#### convert_geometry

```python
convert_geometry(path: str, comment: str, to_type: ConvertTo, from_type: ConvertFrom = 'all', group: str = '', name: str | None = None, display: bool = False)
```

Convert primitive types (Convert SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is converted and why, in English. |
| `to_type` | `ConvertTo` | required | Target type: poly / polySoup / mesh / nurbCurve / nurbSurf / bezCurve / bezSurf / volume / vdb etc. (Convert SOP tokens). |
| `from_type` | `ConvertFrom` | `'all'` | Source type to convert. all means everything; sphere / tube are Primitive spheres/tubes. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. convert_sphere_to_poly |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### triangulate

```python
triangulate(path: str, comment: str, max_sides: int = 3, avoid_slivers: bool = True, group: str = '', name: str | None = None, display: bool = False)
```

Split polygons into triangles (or into polygons of at most a given side count) (Divide SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is triangulated and why, in English. |
| `max_sides` | `int` | `3` | Maximum sides per polygon. 3 means full triangulation. |
| `avoid_slivers` | `bool` | `True` | Avoid thin, elongated triangles. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. triangulate_for_export |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### remesh_geometry

```python
remesh_geometry(path: str, comment: str, target_size: float = 0.1, iterations: int = 3, smoothing: float = 0.2, group: str = '', name: str | None = None, display: bool = False)
```

Rebuild the mesh with even triangle size (Remesh SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is remeshed and why, in English. |
| `target_size` | `float` | `0.1` | Target edge length. Smaller is denser and heavier. |
| `iterations` | `int` | `3` | Iteration count. Higher is more even but slower. |
| `smoothing` | `float` | `0.2` | Smoothing amount 0 to 1. High values blur the shape. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. remesh_rock_surface |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### reduce_polygons

```python
reduce_polygons(path: str, comment: str, target: float, mode: Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count'] = 'poly_percent', group: str = '', name: str | None = None, display: bool = False)
```

Reduce the polygon count (PolyReduce SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is reduced and why, in English. |
| `target` | `float` | required | Percent (0 to 100) when mode is a percent mode, a count when it is a count mode. |
| `mode` | `Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count']` | `'poly_percent'` | poly_percent / pt_percent / poly_count / pt_count. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. reduce_rock_lod1 |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### transform_geometry

```python
transform_geometry(path: str, comment: str, translate: Sequence[float] | None = None, rotate: Sequence[float] | None = None, scale: Sequence[float] | None = None, pivot: Sequence[float] | None = None, group: str = '', group_type: XformGroup = 'guess', name: str | None = None, display: bool = False)
```

Move, rotate and scale geometry, or part of it (Transform SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is moved and why, in English. |
| `translate` | `Sequence[float] \| None` | `None` | Translation (x,y,z). |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation (rx,ry,rz) in degrees. |
| `scale` | `Sequence[float] \| None` | `None` | Scale factors (sx,sy,sz). |
| `pivot` | `Sequence[float] \| None` | `None` | Pivot point for rotation and scale (x,y,z). |
| `group` | `str` | `''` | Target pattern. Empty means all. |
| `group_type` | `XformGroup` | `'guess'` | guess / point / prim / edge / breakpoint. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. place_tower_northwest |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### delete_geometry

```python
delete_geometry(path: str, comment: str, group: str, group_type: XformGroup = 'guess', keep_selected: bool = False, delete_unused_points: bool = True, name: str | None = None, display: bool = False)
```

Delete what a group or pattern selects (Blast SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What is deleted and why, in English. |
| `group` | `str` | required | Group name or pattern to delete, e.g. "@name=debris*", "0-5" |
| `group_type` | `XformGroup` | `'guess'` | guess / point / prim / edge / breakpoint. |
| `keep_selected` | `bool` | `False` | If True, keep only the selection and delete the rest. |
| `delete_unused_points` | `bool` | `True` | Also delete points left unused after deleting prims. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. remove_inner_faces |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `attribs`

Tools that create and export attributes.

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

#### add_normals

```python
add_normals(path: str, comment: str, owner: Literal['point', 'vertex', 'prim', 'detail'] = 'point', cusp_angle: float = 60.0, weighting: Literal['angle', 'area', 'uniform'] = 'angle', group: str = '', name: str | None = None, display: bool = False)
```

Create normals (Normal SOP). Notes when N already exists and will be overwritten.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. Why normals are needed, in English. |
| `owner` | `Literal['point', 'vertex', 'prim', 'detail']` | `'point'` | point / vertex / prim / detail. Where to put N. |
| `cusp_angle` | `float` | `60.0` | Angles sharper than this (degrees) stay hard. |
| `weighting` | `Literal['angle', 'area', 'uniform']` | `'angle'` | angle (corner angle) / area / uniform. |
| `group` | `str` | `''` | Target pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. smooth_wall_normals |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### create_attribute

```python
create_attribute(path: str, comment: str, attrib_name: str, owner: Literal['point', 'prim', 'vertex', 'detail'] = 'point', attrib_type: Literal['float', 'int', 'vector', 'vector4', 'string'] = 'float', value: Sequence[float] | float | str | None = None, group: str = '', name: str | None = None, display: bool = False)
```

Create an attribute filled with a constant value (AttribCreate SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. Why this attribute is needed, in English. |
| `attrib_name` | `str` | required | Name of the attribute to create, e.g. pscale, orient, variant, lod |
| `owner` | `Literal['point', 'prim', 'vertex', 'detail']` | `'point'` | point / prim / vertex / detail. |
| `attrib_type` | `Literal['float', 'int', 'vector', 'vector4', 'string']` | `'float'` | float / int / vector (3 values) / vector4 (quaternion, for orient) / string. |
| `value` | `Sequence[float] \| float \| str \| None` | `None` | Value to fill. One number for float/int, 3 values for vector, 4 values (x, y, z, w) for vector4, a string for string. If omitted for vector4, the identity quaternion (0, 0, 0, 1) is used. |
| `group` | `str` | `''` | Target pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. set_merlon_scale |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `groups`

Tools that create groups.

#### create_group

```python
create_group(path: str, comment: str, group_name: str, group_type: Literal['point', 'prim', 'edge', 'vertex'] = 'point', pattern: str = '', bounding_box: Sequence[float] | None = None, normal_direction: Sequence[float] | None = None, normal_angle: float = 180.0, keep_by_normals: bool = False, name: str | None = None, display: bool = False)
```

Create a group and return **how many elements it actually selected** (GroupCreate SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What this group is for, in English. E.g. "Top faces of wall, for merlon placement" |
| `group_name` | `str` | required | Name of the group to create; show its role, in English, e.g. wall_top_faces |
| `group_type` | `Literal['point', 'prim', 'edge', 'vertex']` | `'point'` | point / prim / edge / vertex. |
| `pattern` | `str` | `''` | Number range or expression. May be empty when only bounding_box or normal_direction is used. For edges use point pairs like "p0-1 p1-2" (the samples from mesh_report can be passed as-is). |
| `bounding_box` | `Sequence[float] \| None` | `None` | 6 values (center x,y,z then size x,y,z). |
| `normal_direction` | `Sequence[float] \| None` | `None` | Reference direction (x,y,z). |
| `normal_angle` | `float` | `180.0` | Maximum angle in degrees from normal_direction to accept. |
| `keep_by_normals` | `bool` | `False` | Whether to use normal_direction. Turned on automatically when normal_direction is given. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. group_wall_top |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

### `uv`

Tools that create UVs and check their quality.

#### uv_report

```python
uv_report(path: str, uv_attrib: str = 'uv')
```

Check that UVs are laid out properly.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `uv_attrib` | `str` | `'uv'` | UV attribute name. Default uv. Looked up on vertices first, then points. |

#### uv_project

```python
uv_project(path: str, comment: str, projection: Literal['texture', 'polar', 'cylin', 'torus', 'wrap'] = 'texture', uv_attrib: str = 'uv', fit_to_bounds: bool = True, translate: Sequence[float] | None = None, rotate: Sequence[float] | None = None, scale: Sequence[float] | None = None, group: str = '', name: str | None = None, display: bool = False)
```

Create UVs by projection (UVProject SOP); returns UV quality metrics too.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What gets UVs and why, in English. |
| `projection` | `Literal['texture', 'polar', 'cylin', 'torus', 'wrap']` | `'texture'` | texture (orthographic) / polar / cylin (cylindrical) / torus / wrap. |
| `uv_attrib` | `str` | `'uv'` | Name of the UV attribute to create. |
| `fit_to_bounds` | `bool` | `True` | Fit the projection frame to the input bounding box so the UVs land in 0-1. An explicit translate/scale wins over it. |
| `translate` | `Sequence[float] \| None` | `None` | Translation of the projection frame (x,y,z). |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation of the projection frame (rx,ry,rz) in degrees; turn the orthographic direction with it. |
| `scale` | `Sequence[float] \| None` | `None` | Scale of the projection frame (sx,sy,sz). |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role, e.g. uv_wall_front |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

#### auto_uv

```python
auto_uv(path: str, comment: str, method: Literal['flatten', 'unwrap'] = 'flatten', uv_attrib: str = 'uv', pack_scale: float = 1.0, padding: int = 2, group: str = '', name: str | None = None, display: bool = False)
```

Unfold UVs automatically and pack them into 0-1; returns quality metrics too.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Required. What gets UVs and why, in English. |
| `method` | `Literal['flatten', 'unwrap']` | `'flatten'` | flatten (unfold + layout) / unwrap (six-sided projection). |
| `uv_attrib` | `str` | `'uv'` | Name of the UV attribute to create. |
| `pack_scale` | `float` | `1.0` | Overall scale after layout. 1.0 fills 0-1. |
| `padding` | `int` | `2` | Gap between islands, in texture pixels. UVLayout takes pixels as-is; UVUnwrap only takes a UV ratio, so the value is divided by 1024. |
| `group` | `str` | `''` | Target prim pattern. Empty means all. |
| `name` | `str \| None` | `None` | Node name that shows its role. With flatten a <name>_flatten node is also created. E.g. uv_rock_auto |
| `display` | `bool` | `False` | If True, move the display/render flags to the new node. Default False leaves the currently displayed node alone. |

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
