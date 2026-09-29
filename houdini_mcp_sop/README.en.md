# houdini_mcp_sop

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_sop.json` |
| requires | `houdini_mcp` |
| Tools | 29 |
| Modules (`TOOL_MODULES`) | `create`, `polyedit`, `topology`, `attribs`, `groups`, `uv`, `loops`, `check`, `query` |

## Overview

```text
SOP tool pack — creates, edits and checks geometry.

Context-independent queries (`geometry_stats`, `list_attributes`, `attrib_stats`,
`group_members`, `prim_intrinsics` and others) live in the geometry module of `houdini_mcp_base`.
This pack holds what only makes sense in SOPs. It does not import base — packs are independent
of each other.

    create     primitive and curve creation, copying to points
    polyedit   polygon editing — bevel, extrude, bridge, revolve, boolean
    topology   topology changes — convert, triangulate, remesh, reduce, transform, delete
    attribs    attributes — normals, attribute creation, .npy dumps for analysis
    groups     group creation
    uv         UV projection, auto UVs, UV quality reports
    loops      loop blocks (For-Each / repeat)
    check      checking existing SOPs — mesh validity, before/after cook comparison
    query      proximity queries, ray intersection, volumes

The editing tools in this pack do not stop at creating a node. They always cook it and return a
before/after comparison of statistics, so the model does not have to ask again whether the bevel
took effect. On failure, the nodes that call created are deleted and the display flag is restored.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_primitive`](#create_primitive) | `create` | Creates a basic shape SOP, cooks it and returns statistics on the result. | ✓ |
| [`create_curve`](#create_curve) | `create` | Creates a curve from a list of points. | ✓ |
| [`copy_to_points`](#copy_to_points) | `create` | Copies source geometry onto each point of the target. | ✓ |
| [`merge_sops`](#merge_sops) | `create` | Merges several SOPs into one (Merge SOP). Reports the counts per input and the attributes that differ between inputs. | ✓ |
| [`bevel`](#bevel) | `polyedit` | Bevels edges or points (PolyBevel). Returns a comparison of point and prim counts before and after. | ✓ |
| [`extrude_faces`](#extrude_faces) | `polyedit` | Extrudes faces (PolyExtrude). For an inset only, give distance=0 and inset>0. | ✓ |
| [`bridge_edges`](#bridge_edges) | `polyedit` | Creates faces between two edge loops (PolyBridge). | ✓ |
| [`revolve_profile`](#revolve_profile) | `polyedit` | Revolves a profile curve around an axis to make a surface of revolution (lathe). | ✓ |
| [`boolean_op`](#boolean_op) | `polyedit` | Performs a boolean operation on two meshes (Boolean SOP). | ✓ |
| [`convert_geometry`](#convert_geometry) | `topology` | Changes primitive types (Convert SOP). | ✓ |
| [`triangulate`](#triangulate) | `topology` | Splits polygons into triangles (or polygons with at most the given number of sides) (Divide SOP). | ✓ |
| [`remesh_geometry`](#remesh_geometry) | `topology` | Rebuilds triangles with even sizes (Remesh SOP). | ✓ |
| [`reduce_polygons`](#reduce_polygons) | `topology` | Reduces the polygon count (PolyReduce SOP). | ✓ |
| [`transform_geometry`](#transform_geometry) | `topology` | Moves, rotates and scales geometry (or part of it) (Transform SOP). | ✓ |
| [`delete_geometry`](#delete_geometry) | `topology` | Deletes what a group or pattern matches (Blast SOP). | ✓ |
| [`export_attribute`](#export_attribute) | `attribs` | Writes all values of an attribute to a .npy file and returns the path (a dump for analysis, raw array). |  |
| [`add_normals`](#add_normals) | `attribs` | Creates normals (Normal SOP). Says so before overwriting existing ones. | ✓ |
| [`create_attribute`](#create_attribute) | `attribs` | Creates an attribute and fills it with a constant value (AttribCreate SOP). | ✓ |
| [`create_group`](#create_group) | `groups` | Creates a group and returns **how many elements it actually caught** (GroupCreate SOP). | ✓ |
| [`uv_report`](#uv_report) | `uv` | Checks whether UVs are laid out properly. |  |
| [`uv_project`](#uv_project) | `uv` | Creates UVs by projection (UVProject SOP), then checks UV quality and returns it. | ✓ |
| [`auto_uv`](#auto_uv) | `uv` | Unwraps UVs automatically and lays them out in 0-1, then checks the quality and returns it. | ✓ |
| [`create_loop_block`](#create_loop_block) | `loops` | Creates a loop block (a Block Begin/End pair plus a metadata node) and wires it after the input SOP. | ✓ |
| [`mesh_report`](#mesh_report) | `check` | Checks that a mesh is sound — open edges, non-manifold, flipped faces, degenerate prims, overlapping points. |  |
| [`sop_report`](#sop_report) | `check` | Recooks an existing SOP and compares before/after against its input. |  |
| [`nearest_point`](#nearest_point) | `query` | Finds the points closest to a given position. |  |
| [`nearest_prim`](#nearest_prim) | `query` | Finds the primitive closest to a given position and the closest point on it. |  |
| [`ray_intersect`](#ray_intersect) | `query` | Casts a ray at the geometry and finds where it hits. |  |
| [`volume_info`](#volume_info) | `query` | Returns the resolution, voxel size and value range of volume/VDB primitives. |  |

## Details by module

### `create`

Tools that create geometry from scratch.

#### create_primitive

```python
create_primitive(parent: str, shape: Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic'], comment: str, name: str | None = None, size: Sequence[float] | None = None, center: Sequence[float] | None = None, rotate: Sequence[float] | None = None, divisions: Sequence[int] | None = None, prim_type: Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points'] = 'poly', platonic_solid: Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot'] = 'cube', display: bool = False)
```

Creates a basic shape SOP, cooks it and returns statistics on the result.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network to hold the SOP. Example: /obj/castle |
| `shape` | `Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic']` | required | box / sphere / tube / grid / torus / circle / platonic |
| `comment` | `str` | required | What this node is for. Required. Stored in the scene, so in English. Example: "Wall body, 20 x 4 x 1.2" |
| `name` | `str \| None` | `None` | Node name, showing its role. Examples: wall_body, tower_shaft |
| `size` | `Sequence[float] \| None` | `None` | Three size values per shape. box=(x,y,z), sphere=(rx,ry,rz), tube=(rad_bottom, rad_top, height), grid=(x,y), torus=(major,minor), circle=(rx,ry), platonic=(radius,). Node default if omitted. |
| `center` | `Sequence[float] \| None` | `None` | Center position (x,y,z). Origin if omitted. |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation (rx,ry,rz) in degrees. No rotation if omitted. |
| `divisions` | `Sequence[int] \| None` | `None` | Number of divisions. box=(x,y,z), others=(rows,cols), circle=(divs,). |
| `prim_type` | `Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points']` | `'poly'` | poly / polysoup / polymesh / mesh / nurbs / bezier / prim / points. If the shape does not support the value, lists the ones it does. |
| `platonic_solid` | `Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot']` | `'cube'` | Only for shape="platonic". tetrahedron / cube / octahedron / icosahedron / dodecahedron / soccerball / teapot. |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### create_curve

```python
create_curve(parent: str, points: Sequence[Sequence[float]], comment: str, name: str | None = None, closed: bool = False, curve_type: Literal['poly', 'nurbs', 'bezier'] = 'poly', display: bool = False)
```

Creates a curve from a list of points.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network to hold the SOP. Example: /obj/castle |
| `points` | `Sequence[Sequence[float]]` | required | List of point coordinates. Example: [[0,0,0], [1,2,0], [3,0,0]] |
| `comment` | `str` | required | What this curve is. Required. In English. |
| `name` | `str \| None` | `None` | Node name, showing its role. Examples: tower_profile, path_spine |
| `closed` | `bool` | `False` | Whether to connect the first and last points. |
| `curve_type` | `Literal['poly', 'nurbs', 'bezier']` | `'poly'` | poly / nurbs / bezier. |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### copy_to_points

```python
copy_to_points(source: str, target: str, comment: str, name: str | None = None, target_group: str = '', pack: bool = False, pivot: Literal['origin', 'centroid'] = 'centroid', use_target_orientation: bool = True, display: bool = False)
```

Copies source geometry onto each point of the target.

| Argument | Type | Default | Description |
|---|---|---|---|
| `source` | `str` | required | SOP path of the geometry to copy. |
| `target` | `str` | required | SOP path with the points used as copy locations. |
| `comment` | `str` | required | What is copied and why. Required. In English. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: copy_merlons |
| `target_group` | `str` | `''` | Group/pattern when only some target points are used. Example: "@type==1" |
| `pack` | `bool` | `False` | If True, packs the copies. Saves a lot of memory with many copies. |
| `pivot` | `Literal['origin', 'centroid']` | `'centroid'` | origin / centroid. Which part of the source is aligned to the point. |
| `use_target_orientation` | `bool` | `True` | Whether to rotate by the target points' N/up/orient attributes. Plant orient with create_attribute(attrib_type="vector4"). |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### merge_sops

```python
merge_sops(inputs: list[str], comment: str, name: str | None = None, display: bool = False)
```

Merges several SOPs into one (Merge SOP). Reports the counts per input and the attributes that differ between inputs.

| Argument | Type | Default | Description |
|---|---|---|---|
| `inputs` | `list[str]` | required | SOP paths to merge. They become inputs 0, 1, 2 ... in order. At least one. Example: ["/obj/house/walls", "/obj/house/roof"] |
| `comment` | `str` | required | What is merged and why. Required. In English. Example: "Final assembly of the house" |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: merge_house |
| `display` | `bool` | `False` | True moves the display/render flags to this merge. Default False - the node you are looking at stays displayed. Pass True for a final assembly node. |

### `polyedit`

Tools that edit polygons — bevel, extrude, bridge, revolve, boolean.

#### bevel

```python
bevel(path: str, comment: str, offset: float = 0.05, group: str = '*', group_type: Literal['edge', 'point', 'prim', 'guess'] = 'edge', divisions: int = 1, shape: Literal['round', 'chamfer', 'crease', 'solid', 'none'] = 'round', name: str | None = None, display: bool = False)
```

Bevels edges or points (PolyBevel). Returns a comparison of point and prim counts before and after.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is beveled and why. Required. In English. Example: "Soften wall top edges, 0.05" |
| `offset` | `float` | `0.05` | Bevel width. Too large for the geometry size and polygons flip. |
| `group` | `str` | `'*'` | Target pattern. Edges are "*" or "p0-1 p1-2"; points/prims are number ranges. |
| `group_type` | `Literal['edge', 'point', 'prim', 'guess']` | `'edge'` | edge / point / prim / guess. |
| `divisions` | `int` | `1` | Number of fillet divisions. 1 is angular like a chamfer; more makes it rounder. |
| `shape` | `Literal['round', 'chamfer', 'crease', 'solid', 'none']` | `'round'` | round / chamfer / crease / solid / none. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: bevel_wall_top |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### extrude_faces

```python
extrude_faces(path: str, comment: str, distance: float = 0.1, inset: float = 0.0, group: str = '', divisions: int = 1, split_type: Literal['elements', 'components'] = 'elements', output_front: bool = True, output_side: bool = True, output_back: bool = False, name: str | None = None, display: bool = False)
```

Extrudes faces (PolyExtrude). For an inset only, give distance=0 and inset>0.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is extruded and why. Required. In English. Example: "Extrude merlon tops 0.4 up" |
| `distance` | `float` | `0.1` | Extrusion distance. Negative digs inwards. |
| `inset` | `float` | `0.0` | How much the extruded faces shrink inwards. Positive makes them narrower. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `divisions` | `int` | `1` | Number of side divisions. |
| `split_type` | `Literal['elements', 'components']` | `'elements'` | elements (face by face) / components (connected pieces together). |
| `output_front` | `bool` | `True` | Whether to keep the extruded front faces. |
| `output_side` | `bool` | `True` | Whether to create side faces. |
| `output_back` | `bool` | `False` | Whether to keep the back faces at the original position. Turn it on when hollowing out. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: extrude_merlon_tops |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### bridge_edges

```python
bridge_edges(path: str, comment: str, source_group: str, destination_group: str, divisions: int = 1, keep_input: bool = True, name: str | None = None, display: bool = False)
```

Creates faces between two edge loops (PolyBridge).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. Both loops must be in this geometry. |
| `comment` | `str` | required | What is being connected. Required. In English. |
| `source_group` | `str` | required | Edge/prim group name or pattern of the starting loop. |
| `destination_group` | `str` | required | Edge/prim group name or pattern of the ending loop. |
| `divisions` | `int` | `1` | Number of divisions across the bridge. |
| `keep_input` | `bool` | `True` | Whether to keep the original geometry as well. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: bridge_tower_to_wall |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### revolve_profile

```python
revolve_profile(path: str, comment: str, axis: Sequence[float] | None = None, origin: Sequence[float] | None = None, divisions: int = 16, begin_angle: float = 0.0, end_angle: float = 360.0, cap: bool = False, name: str | None = None, display: bool = False)
```

Revolves a profile curve around an axis to make a surface of revolution (lathe).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP path that outputs the profile curve. |
| `comment` | `str` | required | What is being made. Required. In English. Example: "Revolve tower profile into cone roof" |
| `axis` | `Sequence[float] \| None` | `None` | Axis direction (x,y,z). Default (0,1,0) — the Y axis. |
| `origin` | `Sequence[float] \| None` | `None` | Point the axis passes through (x,y,z). Default is the origin. |
| `divisions` | `int` | `16` | Number of divisions around. More is smoother. |
| `begin_angle` | `float` | `0.0` | Start angle (degrees), for partial revolutions. |
| `end_angle` | `float` | `360.0` | End angle (degrees). 360 is a full turn. |
| `cap` | `bool` | `False` | Whether to close the ends of a partial revolution. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: revolve_tower_roof |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### boolean_op

```python
boolean_op(path_a: str, path_b: str, comment: str, operation: Literal['union', 'intersect', 'subtract', 'shatter', 'seam'] = 'union', subtract_order: Literal['aminusb', 'bminusa', 'both'] = 'aminusb', a_is_solid: bool = True, b_is_solid: bool = True, name: str | None = None, display: bool = False)
```

Performs a boolean operation on two meshes (Boolean SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path_a` | `str` | required | SOP path of input A. |
| `path_b` | `str` | required | SOP path of input B. |
| `comment` | `str` | required | What is cut and why. Required. In English. Example: "Cut window openings out of wall body" |
| `operation` | `Literal['union', 'intersect', 'subtract', 'shatter', 'seam']` | `'union'` | union / intersect / subtract / shatter / seam. |
| `subtract_order` | `Literal['aminusb', 'bminusa', 'both']` | `'aminusb'` | For operation="subtract": aminusb / bminusa / both. |
| `a_is_solid` | `bool` | `True` | Whether A is treated as a solid. If False, treated as a surface. |
| `b_is_solid` | `bool` | `True` | Whether B is treated as a solid. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: cut_windows |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `topology`

Tools that change topology — convert, triangulate, remesh, reduce, transform, delete.

#### convert_geometry

```python
convert_geometry(path: str, comment: str, to_type: ConvertTo, from_type: ConvertFrom = 'all', group: str = '', name: str | None = None, display: bool = False)
```

Changes primitive types (Convert SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is converted and why. Required. In English. |
| `to_type` | `ConvertTo` | required | Type to convert to. poly / polySoup / mesh / nurbCurve / nurbSurf / bezCurve / bezSurf / volume / vdb and so on (Convert SOP tokens). |
| `from_type` | `ConvertFrom` | `'all'` | Type to convert from. all means everything. sphere / tube are Primitive spheres and tubes. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: convert_sphere_to_poly |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### triangulate

```python
triangulate(path: str, comment: str, max_sides: int = 3, avoid_slivers: bool = True, group: str = '', name: str | None = None, display: bool = False)
```

Splits polygons into triangles (or polygons with at most the given number of sides) (Divide SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is triangulated and why. Required. In English. |
| `max_sides` | `int` | `3` | Maximum sides per polygon. 3 means full triangulation. |
| `avoid_slivers` | `bool` | `True` | Whether to avoid long thin triangles. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: triangulate_for_export |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### remesh_geometry

```python
remesh_geometry(path: str, comment: str, target_size: float = 0.1, iterations: int = 3, smoothing: float = 0.2, group: str = '', name: str | None = None, display: bool = False)
```

Rebuilds triangles with even sizes (Remesh SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is remeshed and why. Required. In English. |
| `target_size` | `float` | `0.1` | Target edge length. Smaller is denser and heavier. |
| `iterations` | `int` | `3` | Number of iterations. More is more even but slower. |
| `smoothing` | `float` | `0.2` | Smoothing amount 0-1. High values blur the shape. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: remesh_rock_surface |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### reduce_polygons

```python
reduce_polygons(path: str, comment: str, target: float, mode: Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count'] = 'poly_percent', group: str = '', name: str | None = None, display: bool = False)
```

Reduces the polygon count (PolyReduce SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is reduced and why. Required. In English. |
| `target` | `float` | required | A percentage (0-100) for the percent modes, a count for the count modes. |
| `mode` | `Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count']` | `'poly_percent'` | poly_percent / pt_percent / poly_count / pt_count. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: reduce_rock_lod1 |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### transform_geometry

```python
transform_geometry(path: str, comment: str, translate: Sequence[float] | None = None, rotate: Sequence[float] | None = None, scale: Sequence[float] | None = None, pivot: Sequence[float] | None = None, group: str = '', group_type: XformGroup = 'guess', name: str | None = None, display: bool = False)
```

Moves, rotates and scales geometry (or part of it) (Transform SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is moved and why. Required. In English. |
| `translate` | `Sequence[float] \| None` | `None` | Translation (x,y,z). |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation (rx,ry,rz) in degrees. |
| `scale` | `Sequence[float] \| None` | `None` | Scale (sx,sy,sz). |
| `pivot` | `Sequence[float] \| None` | `None` | Pivot for rotation and scale (x,y,z). |
| `group` | `str` | `''` | Target pattern. All if empty. |
| `group_type` | `XformGroup` | `'guess'` | guess / point / prim / edge / breakpoint. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: place_tower_northwest |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### delete_geometry

```python
delete_geometry(path: str, comment: str, group: str, group_type: XformGroup = 'guess', keep_selected: bool = False, delete_unused_points: bool = True, name: str | None = None, display: bool = False)
```

Deletes what a group or pattern matches (Blast SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What is deleted and why. Required. In English. |
| `group` | `str` | required | Group name or pattern to delete. Examples: "@name=debris*", "0-5" |
| `group_type` | `XformGroup` | `'guess'` | guess / point / prim / edge / breakpoint. |
| `keep_selected` | `bool` | `False` | If True, keeps only what matches and deletes the rest. |
| `delete_unused_points` | `bool` | `True` | Whether to also delete orphan points left after deleting prims. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: remove_inner_faces |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `attribs`

Tools that create and export attributes.

#### export_attribute

```python
export_attribute(path: str, name: str, file_path: str, owner: Literal['point', 'prim', 'vertex'] = 'point')
```

Writes all values of an attribute to a .npy file and returns the path (a dump for analysis, raw array).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `name` | `str` | required | Attribute name. |
| `file_path` | `str` | required | .npy path to save to. The extension is added if missing. Variables such as $HIP are used as-is. |
| `owner` | `Literal['point', 'prim', 'vertex']` | `'point'` | point / prim / vertex. detail is not accepted since it has only one value. |

#### add_normals

```python
add_normals(path: str, comment: str, owner: Literal['point', 'vertex', 'prim', 'detail'] = 'point', cusp_angle: float = 60.0, weighting: Literal['angle', 'area', 'uniform'] = 'angle', group: str = '', name: str | None = None, display: bool = False)
```

Creates normals (Normal SOP). Says so before overwriting existing ones.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Why normals are needed. Required. In English. |
| `owner` | `Literal['point', 'vertex', 'prim', 'detail']` | `'point'` | point / vertex / prim / detail. Where to put N. |
| `cusp_angle` | `float` | `60.0` | Bends sharper than this angle (degrees) stay sharp. |
| `weighting` | `Literal['angle', 'area', 'uniform']` | `'angle'` | angle (corner angle) / area / uniform. |
| `group` | `str` | `''` | Target pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: smooth_wall_normals |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### create_attribute

```python
create_attribute(path: str, comment: str, attrib_name: str, owner: Literal['point', 'prim', 'vertex', 'detail'] = 'point', attrib_type: Literal['float', 'int', 'vector', 'vector4', 'string'] = 'float', value: Sequence[float] | float | str | None = None, group: str = '', name: str | None = None, display: bool = False)
```

Creates an attribute and fills it with a constant value (AttribCreate SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | Why this attribute is needed. Required. In English. |
| `attrib_name` | `str` | required | Name of the attribute to create. Examples: pscale, orient, variant, lod |
| `owner` | `Literal['point', 'prim', 'vertex', 'detail']` | `'point'` | point / prim / vertex / detail. |
| `attrib_type` | `Literal['float', 'int', 'vector', 'vector4', 'string']` | `'float'` | float / int / vector (3) / vector4 (quaternion, for orient) / string. |
| `value` | `Sequence[float] \| float \| str \| None` | `None` | Value to fill. One number for float/int, three values for vector, four values (x, y, z, w) for vector4, a string for string. If vector4 is omitted, the identity quaternion (0, 0, 0, 1). |
| `group` | `str` | `''` | Target pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: set_merlon_scale |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `groups`

Tools that create groups.

#### create_group

```python
create_group(path: str, comment: str, group_name: str, group_type: Literal['point', 'prim', 'edge', 'vertex'] = 'point', pattern: str = '', bounding_box: Sequence[float] | None = None, normal_direction: Sequence[float] | None = None, normal_angle: float = 180.0, keep_by_normals: bool = False, name: str | None = None, display: bool = False)
```

Creates a group and returns **how many elements it actually caught** (GroupCreate SOP).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What this group is for. Required. In English. Example: "Top faces of wall, for merlon placement" |
| `group_name` | `str` | required | Name of the group to create, showing its role, in English. Example: wall_top_faces |
| `group_type` | `Literal['point', 'prim', 'edge', 'vertex']` | `'point'` | point / prim / edge / vertex. |
| `pattern` | `str` | `''` | Number range or expression. Can be left empty to use only bounding_box or normal_direction. Edges as point pairs like "p0-1 p1-2" (mesh_report's samples can be passed as is). |
| `bounding_box` | `Sequence[float] \| None` | `None` | Six values (center x, center y, center z, size x, size y, size z). |
| `normal_direction` | `Sequence[float] \| None` | `None` | Reference direction (x,y,z). |
| `normal_angle` | `float` | `180.0` | How many degrees from normal_direction to accept. |
| `keep_by_normals` | `bool` | `False` | Whether to use normal_direction. Turned on automatically when normal_direction is given. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: group_wall_top |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `uv`

Tools that create UVs and check their quality.

#### uv_report

```python
uv_report(path: str, uv_attrib: str = 'uv')
```

Checks whether UVs are laid out properly.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `uv_attrib` | `str` | `'uv'` | UV attribute name. Default uv. Looked up on vertices first, then points. |

#### uv_project

```python
uv_project(path: str, comment: str, projection: Literal['texture', 'polar', 'cylin', 'torus', 'wrap'] = 'texture', uv_attrib: str = 'uv', fit_to_bounds: bool = True, translate: Sequence[float] | None = None, rotate: Sequence[float] | None = None, scale: Sequence[float] | None = None, group: str = '', name: str | None = None, display: bool = False)
```

Creates UVs by projection (UVProject SOP), then checks UV quality and returns it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What gets UVs and why. Required. In English. |
| `projection` | `Literal['texture', 'polar', 'cylin', 'torus', 'wrap']` | `'texture'` | texture (orthographic) / polar / cylin (cylindrical) / torus / wrap. |
| `uv_attrib` | `str` | `'uv'` | Name of the UV attribute to create. |
| `fit_to_bounds` | `bool` | `True` | Whether to fit the projection to the input bounding box so UVs land in 0-1. Explicit translate/scale win. |
| `translate` | `Sequence[float] \| None` | `None` | Translation of the projection frame (x,y,z). |
| `rotate` | `Sequence[float] \| None` | `None` | Rotation of the projection frame (rx,ry,rz) in degrees. Use it to turn the orthographic direction. |
| `scale` | `Sequence[float] \| None` | `None` | Scale of the projection frame (sx,sy,sz). |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. Example: uv_wall_front |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

#### auto_uv

```python
auto_uv(path: str, comment: str, method: Literal['flatten', 'unwrap'] = 'flatten', uv_attrib: str = 'uv', pack_scale: float = 1.0, padding: int = 2, group: str = '', name: str | None = None, display: bool = False)
```

Unwraps UVs automatically and lays them out in 0-1, then checks the quality and returns it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path. |
| `comment` | `str` | required | What gets UVs and why. Required. In English. |
| `method` | `Literal['flatten', 'unwrap']` | `'flatten'` | flatten (unwrap + layout) / unwrap (six-sided projection). |
| `uv_attrib` | `str` | `'uv'` | Name of the UV attribute to create. |
| `pack_scale` | `float` | `1.0` | Overall scale after layout. 1.0 fills 0-1. |
| `padding` | `int` | `2` | Margin between islands, in texture pixels. UVLayout takes pixels as is; UVUnwrap takes only a UV fraction, so it is divided by 1024. |
| `group` | `str` | `''` | Target prim pattern. All if empty. |
| `name` | `str \| None` | `None` | Node name, showing its role. With flatten, <name>_flatten is created too. Example: uv_rock_auto |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `loops`

Tools that build SOP loop blocks (For-Each / repeat).

#### create_loop_block

```python
create_loop_block(path: str, comment: str, kind: Literal['feedback', 'pieces', 'count'], iterations: int | None = None, piece_attrib: str | None = None, piece_class: Literal['prim', 'point'] = 'prim', name: str | None = None, display: bool = False)
```

Creates a loop block (a Block Begin/End pair plus a metadata node) and wires it after the input SOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Input SOP path that goes into the loop. |
| `comment` | `str` | required | What this loop repeats. Required. In English. Example: "Per-piece random rotation of fractured rocks" |
| `kind` | `Literal['feedback', 'pieces', 'count']` | required | feedback / pieces / count. |
| `iterations` | `int \| None` | `None` | Number of iterations. 10 if omitted for feedback/count. For pieces it becomes a test cap that loops over only that many first pieces. |
| `piece_attrib` | `str \| None` | `None` | For pieces, the attribute that splits pieces. If omitted, prim name when present, otherwise each prim (point) is a piece. |
| `piece_class` | `Literal['prim', 'point']` | `'prim'` | For pieces, the piece element. prim / point. |
| `name` | `str \| None` | `None` | Node name prefix, giving <name>_begin, <name>_end, <name>_meta. If omitted, foreach / repeat / foreach_count. Example: rock_pieces |
| `display` | `bool` | `False` | True moves the display/render flags to the new node. Default False - the node you are looking at stays displayed (the flag on your merge is not taken away). |

### `check`

Tools that check existing SOPs — mesh validity, before/after cook comparison.

#### mesh_report

```python
mesh_report(path: str, tolerance: float = DEFAULT_TOLERANCE, output: int = 0)
```

Checks that a mesh is sound — open edges, non-manifold, flipped faces, degenerate prims, overlapping points.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to check. |
| `tolerance` | `float` | `DEFAULT_TOLERANCE` | Points within this distance count as overlapping. Faces with an area at or below tolerance² count as degenerate. |
| `output` | `int` | `0` | Which output of a multi-output SOP to look at. Usually 0. |

#### sop_report

```python
sop_report(path: str, compare_to: str | None = None, output: int = 0)
```

Recooks an existing SOP and compares before/after against its input.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path to look at. |
| `compare_to` | `str \| None` | `None` | SOP path to compare against. Defaults to path's first input. |
| `output` | `int` | `0` | Which output of a multi-output SOP to look at. Usually 0. |

### `query`

Tools that ask geometry questions — proximity, rays, volumes.

#### nearest_point

```python
nearest_point(path: str, position: Sequence[float], count: int = 1, max_radius: float | None = None, point_group: str | None = None)
```

Finds the points closest to a given position.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `position` | `Sequence[float]` | required | Reference position (x,y,z). |
| `count` | `int` | `1` | How many to find. At most 100. |
| `max_radius` | `float \| None` | `None` | Nothing outside this radius is considered. No limit if omitted. |
| `point_group` | `str \| None` | `None` | Only searches within this group. Group name or pattern. |

#### nearest_prim

```python
nearest_prim(path: str, position: Sequence[float])
```

Finds the primitive closest to a given position and the closest point on it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `position` | `Sequence[float]` | required | Reference position (x,y,z). |

#### ray_intersect

```python
ray_intersect(path: str, origin: Sequence[float], direction: Sequence[float], max_distance: float | None = None)
```

Casts a ray at the geometry and finds where it hits.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `origin` | `Sequence[float]` | required | Ray origin (x,y,z). |
| `direction` | `Sequence[float]` | required | Ray direction (x,y,z). Need not be normalized. |
| `max_distance` | `float \| None` | `None` | Only looks up to this distance. No limit if omitted. |

#### volume_info

```python
volume_info(path: str, prim_number: int | None = None)
```

Returns the resolution, voxel size and value range of volume/VDB primitives.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path. |
| `prim_number` | `int \| None` | `None` | Primitive number to look at. If omitted, returns every volume prim. |
