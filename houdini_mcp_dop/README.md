# houdini_mcp_dop

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_dop.json` |
| requires | `houdini_mcp` |
| Tools | 19 |
| Modules (`TOOL_MODULES`) | `setup`, `sources`, `objects`, `fields`, `run`, `cache`, `check` |

## Overview

Solver-agnostic DOP tools: build a dopnet simulation, run it, and inspect what happened. Works on dopnet DOPs only; SOP-level solvers (Pyro/Vellum/FLIP/RBD Bullet Solver SOP) are not supported.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`dop-simulation-setup`](python3.13libs/houdini_mcp_dop/skills/dop-simulation-setup/SKILL.md) | Build, test, cache and debug Houdini simulations as DOP networks with the dop package tools - recipes per object type, objects, solvers, sources, forces, fields, low-resolution test runs, stepping, .sim caches through a Dynamics ROP and setup validation. Use when setting up any simulation (rigid bodies, pyro/smoke, FLIP, Vellum cloth, particles), when a simulation explodes, is empty or behaves unexpectedly, or when caching a simulation. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_dopnet`](#create_dopnet) | `setup` | Create an empty DOP network wired as solver_merge -> gravity -> output (display). | ✓ |
| [`dop_recipes`](#dop_recipes) | `setup` | Recipe table per DOP object type: solver pairing, source parms, source node, readback method. |  |
| [`add_dop_object`](#add_dop_object) | `setup` | Add an object to the simulation, wire its solver and readback, and describe everything created. | ✓ |
| [`add_dop_force`](#add_dop_force) | `setup` | Insert a force node in the right place and report what changed. | ✓ |
| [`add_sim_source`](#add_sim_source) | `sources` | Wire a SOP source into a DOP object's solver sourcing input; returns the created node and its field rows. | ✓ |
| [`list_dop_objects`](#list_dop_objects) | `objects` | List the objects in the cooked simulation with their state. |  |
| [`dop_object_info`](#dop_object_info) | `objects` | Deep view of one simulation object: records, subdata, and the creating node with its comment. |  |
| [`dop_relationships`](#dop_relationships) | `objects` | Simulation relationships: what affects what, and which constraints exist. |  |
| [`simulation_info`](#simulation_info) | `objects` | Whole simulation setup: solvers, timestep, substeps, cache settings, and current state. |  |
| [`list_dop_fields`](#list_dop_fields) | `fields` | List the volume fields of a simulation object: kind, resolution, voxel count, memory. |  |
| [`field_stats`](#field_stats) | `fields` | Value statistics of one field; never returns raw voxels. |  |
| [`step_simulation`](#step_simulation) | `run` | Advance N frames from the current frame and return per-frame state. |  |
| [`test_simulation`](#test_simulation) | `run` | Run N frames at low resolution and return a per-frame report. |  |
| [`reset_simulation`](#reset_simulation) | `run` | Discard the simulation cache and return to the initial state; reports the memory freed. | ✓ |
| [`sim_memory`](#sim_memory) | `run` | Break simulation memory down by object and by subdata. |  |
| [`write_sim_cache`](#write_sim_cache) | `cache` | Bake the simulation to .sim files for a frame range through a Dynamics ROP in /out. | ✓ |
| [`load_sim_cache`](#load_sim_cache) | `cache` | Make the sim read a baked .sim cache (enable=True) or turn the readback off (enable=False). | ✓ |
| [`sim_cache_status`](#sim_cache_status) | `cache` | Cache status of this simulation: memory cache, Dynamics ROP output, and File DOP .sim files. |  |
| [`validate_simulation`](#validate_simulation) | `check` | Check the simulation setup before running; reports what is missing and how to fix it. |  |

## Details by module

### `setup`

Build the simulation network: dopnet, objects, forces, and the recipe table lookup.

#### create_dopnet

```python
create_dopnet(parent: str, name: str, comment: str, gravity: float = -9.81, start_frame: int | None = None, substeps: int | None = None, cache_size_mb: int | None = None)
```

Create an empty DOP network wired as solver_merge -> gravity -> output (display).

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network that will hold the dopnet, normally /obj. |
| `name` | `str` | required | dopnet name that says what is simulated, e.g. castle_collapse_sim. |
| `comment` | `str` | required | Required. What this simulation is for, in English (stored in the scene). |
| `gravity` | `float` | `-9.81` | Gravity acceleration, Y component. 0 skips the gravity node. |
| `start_frame` | `int \| None` | `None` | Simulation start frame. Omit for the dopnet default (1). |
| `substeps` | `int \| None` | `None` | Substeps per frame. Omit for 1; raise it if objects tunnel through each other. |
| `cache_size_mb` | `int \| None` | `None` | Simulation memory cache limit in MB. Omit for the default (5000). |

#### dop_recipes

```python
dop_recipes(object_type: str | None = None)
```

Recipe table per DOP object type: solver pairing, source parms, source node, readback method.

| Argument | Type | Default | Description |
|---|---|---|---|
| `object_type` | `str \| None` | `None` | Show one type only, e.g. smokeobject, flipobject, vellumobject. Omit for all. |

#### add_dop_object

```python
add_dop_object(dopnet: str, object_type: str, comment: str, source_object: str | None = None, name: str | None = None, solver_type: str | None = None, parms: dict[str, Any] | None = None, constraints_sop: str | None = None, create_import: bool = True)
```

Add an object to the simulation, wire its solver and readback, and describe everything created.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path, e.g. /obj/castle_collapse_sim. |
| `object_type` | `str` | required | DOP object type, one of the object_type values in dop_recipes: rbdobject (rigid body), staticobject (collider), rbdpackedobject (packed pieces), smokeobject_sparse (pyro), flipobject (FLIP), vellumobject (Vellum), popobject (particles), etc. |
| `comment` | `str` | required | Required. The role of this object in the sim, in English, e.g. "Tower blocks, active rigid bodies". |
| `source_object` | `str \| None` | `None` | geo node under /obj to feed in, e.g. /obj/falling_box. Required for types with source parms. For FLIP, a geo displaying the flipsource SOP; for Vellum, a geo displaying the geometry output of Vellum Constraints. |
| `name` | `str \| None` | `None` | DOP node name that shows its role, e.g. tower_blocks_rbd. |
| `solver_type` | `str \| None` | `None` | Only to override the table's solver, e.g. bulletrbdsolver, smokesolver::2.0. |
| `parms` | `dict[str, Any] \| None` | `None` | Parameters to set on the DOP object node, e.g. {"divsize": 0.05}. Vectors as lists. |
| `constraints_sop` | `str \| None` | `None` | vellumobject only. Path of the constraints output SOP of Vellum Constraints (set on constraintsoppath), e.g. /obj/flag/OUT_constraints. |
| `create_import` | `bool` | `True` | Whether to create the node that reads results back into SOPs. Automatically off for colliders. |

#### add_dop_force

```python
add_dop_force(dopnet: str, force_type: str, comment: str, name: str | None = None, parms: dict[str, Any] | None = None, affect_objects: str | None = None, target_solver: str | None = None)
```

Insert a force node in the right place and report what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `force_type` | `str` | required | Force node type. DOP forces: gravity, windforce, drag, fan, pointforce, vortexforce, magnetforce, uniformforce. POP forces: popforce, popwind, popdrag, popattract. Gas: gasturbulence etc. Find types with list_node_types('Dop', 'pop*'). |
| `comment` | `str` | required | Required. What this force does, in English, e.g. "Side wind pushing the smoke east". |
| `name` | `str \| None` | `None` | Node name, e.g. side_wind. |
| `parms` | `dict[str, Any] \| None` | `None` | Force node parameters. Vectors as a list or by component name, e.g. {"wind": [3, 0, 0]} (popwind), {"forcex": 5.0}. A wrong name returns close names and components. |
| `affect_objects` | `str \| None` | `None` | Object-name pattern the output-chain force affects. Omit for all, e.g. "tower_*". |
| `target_solver` | `str \| None` | `None` | Path of the solver a POP/gas force plugs into. Only for solver-input forces. |

### `sources`

Wire SOP-made sources into a simulation object at DOP level (Volume / POP / Vellum Source).

#### add_sim_source

```python
add_sim_source(dopnet: str, source_sop: str, target_object: str, comment: str, fields_map: dict[str, str] | None = None, op: VolumeOp | None = None, name: str | None = None, constraints_sop: str | None = None, parms: dict[str, Any] | None = None)
```

Wire a SOP source into a DOP object's solver sourcing input; returns the created node and its field rows.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `source_sop` | `str` | required | Source SOP path. Pyro: volumerasterizeattributes output; FLIP: flipsource output; POP: the surface/points to emit from; Vellum: the geometry output of Vellum Constraints. e.g. /obj/emitter/OUT_source. |
| `target_object` | `str` | required | Name or path of the DOP object node receiving the source, e.g. smoke_container. |
| `comment` | `str` | required | Required. What this source is, in English, e.g. "Burning sphere feeding the pyro". |
| `fields_map` | `dict[str, str] \| None` | `None` | Volume sources only. {SOP volume name: DOP field name}. Omit to use the known names present in the SOP (density, temperature, flame, fuel, burn, heat, v, surface). |
| `op` | `VolumeOp \| None` | `None` | Volume sources only. Operation applied to every row. Omit for add (pyro) or min (FLIP surface). |
| `name` | `str \| None` | `None` | Source node name, e.g. sphere_fuel_source. |
| `constraints_sop` | `str \| None` | `None` | vellumobject only. Path of the constraints output SOP of Vellum Constraints. |
| `parms` | `dict[str, Any] \| None` | `None` | Extra parameters for the source node, e.g. {"emittype": "surface", "constantrate": 5000}. |

### `objects`

Inspect inside the simulation: objects, relationships, solver setup.

#### list_dop_objects

```python
list_dop_objects(dopnet: str, pattern: str = '*')
```

List the objects in the cooked simulation with their state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path, e.g. /obj/castle_collapse_sim |
| `pattern` | `str` | `'*'` | Object-name pattern, e.g. "tower_*". Default: all. |

#### dop_object_info

```python
dop_object_info(dopnet: str, name: str, group_subdata: bool = False)
```

Deep view of one simulation object: records, subdata, and the creating node with its comment.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name as shown by list_dop_objects. |
| `group_subdata` | `bool` | `False` | Split subdata into buckets by kind. Default: a flat list. |

#### dop_relationships

```python
dop_relationships(dopnet: str)
```

Simulation relationships: what affects what, and which constraints exist.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |

#### simulation_info

```python
simulation_info(dopnet: str)
```

Whole simulation setup: solvers, timestep, substeps, cache settings, and current state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |

### `fields`

Read volume fields as statistics (never raw voxels).

#### list_dop_fields

```python
list_dop_fields(dopnet: str, name: str, include_temp: bool = False)
```

List the volume fields of a simulation object: kind, resolution, voxel count, memory.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name, e.g. smoke_container |
| `include_temp` | `bool` | `False` | Also include solver-internal temp fields (__tempfield_*). |

#### field_stats

```python
field_stats(dopnet: str, name: str, field: str, deep: bool = False, bins: int = 16)
```

Value statistics of one field; never returns raw voxels.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name, e.g. smoke_container |
| `field` | `str` | required | Field name, e.g. density, temperature, vel, pressure |
| `deep` | `bool` | `False` | Read all voxels to add the histogram and NaN counts. |
| `bins` | `int` | `16` | Number of histogram bins when deep=True. |

### `run`

Actually run the simulation and report what happened, frame by frame.

#### step_simulation

```python
step_simulation(dopnet: str, frames: int = 1, deep_fields: bool = False, speed_limit: float = 100000.0)
```

Advance N frames from the current frame and return per-frame state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `frames` | `int` | `1` | Number of frames to advance. 1 means just the next frame. |
| `deep_fields` | `bool` | `False` | Read fields down to voxels for histogram and NaN counts. Slow on large fields. Default: cheap min/max/mean only. |
| `speed_limit` | `float` | `100000.0` | Point speeds above this value are flagged as divergence. |

#### test_simulation

```python
test_simulation(dopnet: str, start: int = 1, end: int = 10, resolution_factor: float = 2.0, substeps: int | None = None, deep_fields: bool = False, speed_limit: float = 100000.0, extra_parms: list[str] | None = None)
```

Run N frames at low resolution and return a per-frame report.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `start` | `int` | `1` | Start frame. |
| `end` | `int` | `10` | End frame. The closer to start, the faster it finishes. |
| `resolution_factor` | `float` | `2.0` | Factor to enlarge voxel/particle spacing by. 1 runs at the original resolution. |
| `substeps` | `int \| None` | `None` | Substeps to use during the trial. Omit to leave unchanged. |
| `deep_fields` | `bool` | `False` | Read fields down to voxels. Usually affordable at low resolution. |
| `speed_limit` | `float` | `100000.0` | Point speeds above this value are flagged as divergence. |
| `extra_parms` | `list[str] \| None` | `None` | Additional parameter paths to scale, for things outside the dopnet such as SOP-source resolution, e.g. ["/obj/flip_src/flipsource1/particlesep"]. |

#### reset_simulation

```python
reset_simulation(dopnet: str, cook_first_frame: bool = True)
```

Discard the simulation cache and return to the initial state; reports the memory freed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `cook_first_frame` | `bool` | `True` | Cook the start frame once after resetting, so the initial state can be checked right away. |

#### sim_memory

```python
sim_memory(dopnet: str, top: int = 15)
```

Break simulation memory down by object and by subdata.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `top` | `int` | `15` | How many of the largest subdata entries to show. |

### `cache`

Bake the simulation to .sim files through a Dynamics ROP, read it back, and check cache status.

#### write_sim_cache

```python
write_sim_cache(dopnet: str, directory: str, start: int, end: int, comment: str, filename: str | None = None, compress: bool = True, deep_fields: bool = False, speed_limit: float = 100000.0, background: bool = False)
```

Bake the simulation to .sim files for a frame range through a Dynamics ROP in /out.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `directory` | `str` | required | Directory for the .sim files. Variables such as $HIP are kept verbatim on the ROP so they still resolve if the scene moves. The ROP creates it if missing. |
| `start` | `int` | required | Start frame. |
| `end` | `int` | required | End frame. First try 1-2 frames, close to start. |
| `comment` | `str` | required | Required. Comment for the ROP, in English (stored in the scene), e.g. "Bake tower collapse, frames 1-120". |
| `filename` | `str \| None` | `None` | File-name pattern. Omit for "<dopnet name>.$SF.sim". It must contain $SF (simulation frame) or $F for the frame number. |
| `compress` | `bool` | `True` | Compress the .sim files. Off makes them bigger but reads slightly faster. |
| `deep_fields` | `bool` | `False` | Include field histograms in the foreground report. |
| `speed_limit` | `float` | `100000.0` | In the foreground report, point/rigid-body speeds above this value are flagged as divergence. |
| `background` | `bool` | `False` | True bakes in a separate process and does not wait for completion. |

#### load_sim_cache

```python
load_sim_cache(dopnet: str, comment: str, pattern: str | None = None, enable: bool = True)
```

Make the sim read a baked .sim cache (enable=True) or turn the readback off (enable=False).

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `comment` | `str` | required | Required. Comment for the File DOP, in English, e.g. "Read baked tower collapse". |
| `pattern` | `str \| None` | `None` | File pattern to read. Omit to use the dopoutput text of this dopnet's Dynamics ROP (the one write_sim_cache made), e.g. $HIP/sim/tower.$SF.sim. |
| `enable` | `bool` | `True` | False turns reading off (mode=none) and makes the sim solve again. |

#### sim_cache_status

```python
sim_cache_status(dopnet: str, start: int | None = None, end: int | None = None)
```

Cache status of this simulation: memory cache, Dynamics ROP output, and File DOP .sim files.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `start` | `int \| None` | `None` | First frame to check. Omit for the playbar start. |
| `end` | `int \| None` | `None` | Last frame to check. Omit for the playbar end. |

### `check`

Find what is missing in the simulation setup before running it.

#### validate_simulation

```python
validate_simulation(dopnet: str)
```

Check the simulation setup before running; reports what is missing and how to fix it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
