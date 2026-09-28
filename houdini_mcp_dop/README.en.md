# houdini_mcp_dop

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_dop.json` |
| requires | `houdini_mcp` |
| Tools | 19 |
| Modules (`TOOL_MODULES`) | `setup`, `sources`, `objects`, `fields`, `run`, `cache`, `check` |

## Overview

```text
Common DOP tool pack — build simulations, run them, and know what happened.

Simulations are handled only as dopnet-based DOPs. SOP-level solvers (Pyro/Vellum/FLIP/RBD
Bullet Solver SOPs) are not supported. Solver-specific work (pyro shape control, FLIP whitewater
and meshing, RBD fracturing) belongs to sub-packs; this is the solver-independent common layer.

    setup    dopnet creation, adding objects, adding forces, recipe table lookup
    sources  DOP-level source wiring (Volume / POP / Vellum Source)
    objects  queries simulation objects, relationships and solver setup
    fields   volume field lists and statistics — voxels are never sent wholesale
    run      frame stepping, low-resolution test runs, reset, memory
    cache    baking .sim through a Dynamics ROP, reading it back, status
    check    finds what is missing before running

Tool-less helpers: `_common` (node resolution and assembly, dopnet structure), `_recipes` (solver,
source and readback table per object type), `_state` (reading cooked results, frame reports),
`_paths` and `_rop` (paths and ROP execution — copied from base; packs do not import each other).

The setup tools here are not black-box macros. For every node they build, they return its role,
the parameters set, and what to do next.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_dopnet`](#create_dopnet) | `setup` | Creates an empty DOP network wired with gravity, a merge and an output, and returns it. | ✓ |
| [`dop_recipes`](#dop_recipes) | `setup` | Recipe table per DOP object type — paired solver, the parameter that takes the source, source node, readback method. |  |
| [`add_dop_object`](#add_dop_object) | `setup` | Adds an object to the simulation, wires the solver and readback, and returns an explanation of everything built. | ✓ |
| [`add_dop_force`](#add_dop_force) | `setup` | Inserts a force node in the right place and returns what changed. | ✓ |
| [`add_sim_source`](#add_sim_source) | `sources` | Wires a SOP source into the solver sourcing input of a DOP object. Returns the nodes built and the field rows set. | ✓ |
| [`list_dop_objects`](#list_dop_objects) | `objects` | The objects in the cooked simulation and the state of each. |  |
| [`dop_object_info`](#dop_object_info) | `objects` | One simulation object in depth: records, subdata, the nodes that made it and their comments. |  |
| [`dop_relationships`](#dop_relationships) | `objects` | The simulation's relationships — what affects what, and which constraints exist. |  |
| [`simulation_info`](#simulation_info) | `objects` | The whole simulation setup — solvers, timestep, substeps, cache settings, current state. |  |
| [`list_dop_fields`](#list_dop_fields) | `fields` | The volume fields a simulation object has — kind, resolution, voxel count, memory. |  |
| [`field_stats`](#field_stats) | `fields` | Value statistics of one field. Voxels are never sent wholesale. |  |
| [`step_simulation`](#step_simulation) | `run` | Advances N frames from the current frame and returns per-frame state. |  |
| [`test_simulation`](#test_simulation) | `run` | Runs N frames at low resolution and returns a per-frame report. |  |
| [`reset_simulation`](#reset_simulation) | `run` | Discards the simulation cache and returns to the initial state. Returns the memory freed. | ✓ |
| [`sim_memory`](#sim_memory) | `run` | Breaks simulation memory down by object and subdata. |  |
| [`write_sim_cache`](#write_sim_cache) | `cache` | Bakes the simulation over a frame range into .sim files through a Dynamics ROP in /out. | ✓ |
| [`load_sim_cache`](#load_sim_cache) | `cache` | Makes the simulation read back a baked .sim cache (enable=True) or turns the readback off (enable=False). | ✓ |
| [`sim_cache_status`](#sim_cache_status) | `cache` | This simulation's cache state — the memory cache, the Dynamics ROP output, and .sim files for a File DOP. |  |
| [`validate_simulation`](#validate_simulation) | `check` | Checks the simulation setup before running and returns what is missing and how to fix it. |  |

## Details by module

### `setup`

Tools that build simulation networks — dopnet, objects, forces, and the recipe table.

#### create_dopnet

```python
create_dopnet(parent: str, name: str, comment: str, gravity: float = -9.81, start_frame: int | None = None, substeps: int | None = None, cache_size_mb: int | None = None)
```

Creates an empty DOP network wired with gravity, a merge and an output, and returns it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network to hold the dopnet. Usually /obj. |
| `name` | `str` | required | dopnet name, showing what is simulated. Example: castle_collapse_sim. |
| `comment` | `str` | required | What this simulation is for. Required. Stored in the scene, so in English. |
| `gravity` | `float` | `-9.81` | Y component of gravitational acceleration. 0 creates no gravity node. |
| `start_frame` | `int \| None` | `None` | Simulation start frame. dopnet default (1) if omitted. |
| `substeps` | `int \| None` | `None` | Substeps per frame. 1 if omitted. Raise it if things pass through each other. |
| `cache_size_mb` | `int \| None` | `None` | Simulation memory cache limit (MB). Default (5000) if omitted. |

#### dop_recipes

```python
dop_recipes(object_type: str | None = None)
```

Recipe table per DOP object type — paired solver, the parameter that takes the source, source node, readback method.

| Argument | Type | Default | Description |
|---|---|---|---|
| `object_type` | `str \| None` | `None` | To see just one type. Examples: smokeobject, flipobject, vellumobject. All if omitted. |

#### add_dop_object

```python
add_dop_object(dopnet: str, object_type: str, comment: str, source_object: str | None = None, name: str | None = None, solver_type: str | None = None, parms: dict[str, Any] | None = None, constraints_sop: str | None = None, create_import: bool = True)
```

Adds an object to the simulation, wires the solver and readback, and returns an explanation of everything built.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. Example: /obj/castle_collapse_sim. |
| `object_type` | `str` | required | DOP object type, one of the object_type values in dop_recipes: rbdobject (rigid body), staticobject (collider), rbdpackedobject (packed pieces), smokeobject_sparse (pyro), flipobject (FLIP), vellumobject (Vellum), popobject (particles) and so on. |
| `comment` | `str` | required | What role this object plays in the simulation. Required. In English. Example: "Tower blocks, active rigid bodies". |
| `source_object` | `str \| None` | `None` | geo node under /obj to put into the simulation. Example: /obj/falling_box. Required for types with a source parameter. For FLIP, a geo displaying a flipsource SOP; for Vellum, a geo displaying the geometry output of Vellum Constraints. |
| `name` | `str \| None` | `None` | DOP node name, showing its role. Example: tower_blocks_rbd. |
| `solver_type` | `str \| None` | `None` | Only when using a different solver from the table. Examples: bulletrbdsolver, smokesolver::2.0. |
| `parms` | `dict[str, Any] \| None` | `None` | Parameters to set on the DOP object node. Example: {"divsize": 0.05}. Vectors as lists. |
| `constraints_sop` | `str \| None` | `None` | vellumobject only. SOP path of the Vellum Constraints constraint output (set on constraintsoppath). Example: /obj/flag/OUT_constraints. |
| `create_import` | `bool` | `True` | Whether to create a node that reads the result back into SOPs. Turned off automatically for colliders. |

#### add_dop_force

```python
add_dop_force(dopnet: str, force_type: str, comment: str, name: str | None = None, parms: dict[str, Any] | None = None, affect_objects: str | None = None, target_solver: str | None = None)
```

Inserts a force node in the right place and returns what changed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `force_type` | `str` | required | Force node type. DOP forces: gravity, windforce, drag, fan, pointforce, vortexforce, magnetforce, uniformforce. POP forces: popforce, popwind, popdrag, popattract. Gas: gasturbulence and so on. Find them with list_node_types('Dop', 'pop*'). |
| `comment` | `str` | required | What this force does. Required. In English. Example: "Side wind pushing the smoke east". |
| `name` | `str \| None` | `None` | Node name. Example: side_wind. |
| `parms` | `dict[str, Any] \| None` | `None` | Force node parameters. Vectors as lists or by component name. Examples: {"wind": [3, 0, 0]} (popwind), {"forcex": 5.0}. A wrong name gets the closest names and components suggested. |
| `affect_objects` | `str \| None` | `None` | Object name pattern that output-chain forces apply to. All if omitted. Example: "tower_*". |
| `target_solver` | `str \| None` | `None` | Solver path to attach POP and gas forces to. Only for forces on solver inputs. |

### `sources`

DOP-level source wiring — feeds sources built in SOPs into simulation objects.

#### add_sim_source

```python
add_sim_source(dopnet: str, source_sop: str, target_object: str, comment: str, fields_map: dict[str, str] | None = None, op: VolumeOp | None = None, name: str | None = None, constraints_sop: str | None = None, parms: dict[str, Any] | None = None)
```

Wires a SOP source into the solver sourcing input of a DOP object. Returns the nodes built and the field rows set.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `source_sop` | `str` | required | Source SOP path. For pyro, the volumerasterizeattributes output; for FLIP, the flipsource output; for POP, the surface or points to emit from; for Vellum, the geometry output of Vellum Constraints. Example: /obj/emitter/OUT_source. |
| `target_object` | `str` | required | Name or path of the DOP object node that receives the source. Example: smoke_container. |
| `comment` | `str` | required | What this source is. Required. In English. Example: "Burning sphere feeding the pyro". |
| `fields_map` | `dict[str, str] \| None` | `None` | Volume sources only. {SOP volume name: DOP field name}. If omitted, uses the known names among the SOP's volumes (density, temperature, flame, fuel, burn, heat, v, surface). |
| `op` | `VolumeOp \| None` | `None` | Volume sources only. Operation set on every row. If omitted, add for pyro and min for FLIP surface. |
| `name` | `str \| None` | `None` | Source node name. Example: sphere_fuel_source. |
| `constraints_sop` | `str \| None` | `None` | vellumobject only. SOP path of the Vellum Constraints constraint output. |
| `parms` | `dict[str, Any] \| None` | `None` | Extra parameters to set on the source node. Example: {"emittype": "surface", "constantrate": 5000}. |

### `objects`

Tools that look inside a simulation — objects, relationships, solver setup.

#### list_dop_objects

```python
list_dop_objects(dopnet: str, pattern: str = '*')
```

The objects in the cooked simulation and the state of each.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. Example: /obj/castle_collapse_sim |
| `pattern` | `str` | `'*'` | Object name pattern. Example: "tower_*". Default is all. |

#### dop_object_info

```python
dop_object_info(dopnet: str, name: str, group_subdata: bool = False)
```

One simulation object in depth: records, subdata, the nodes that made it and their comments.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name, as shown by list_dop_objects. |
| `group_subdata` | `bool` | `False` | Whether to split subdata into buckets by kind. Default is a flat list. |

#### dop_relationships

```python
dop_relationships(dopnet: str)
```

The simulation's relationships — what affects what, and which constraints exist.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |

#### simulation_info

```python
simulation_info(dopnet: str)
```

The whole simulation setup — solvers, timestep, substeps, cache settings, current state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |

### `fields`

Tools that read volume fields as statistics.

#### list_dop_fields

```python
list_dop_fields(dopnet: str, name: str, include_temp: bool = False)
```

The volume fields a simulation object has — kind, resolution, voxel count, memory.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name. Example: smoke_container |
| `include_temp` | `bool` | `False` | Whether to include the solver's internal temporary fields (__tempfield_*). |

#### field_stats

```python
field_stats(dopnet: str, name: str, field: str, deep: bool = False, bins: int = 16)
```

Value statistics of one field. Voxels are never sent wholesale.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `name` | `str` | required | Object name. Example: smoke_container |
| `field` | `str` | required | Field name. Examples: density, temperature, vel, pressure |
| `deep` | `bool` | `False` | Whether to read every voxel for a histogram and NaN count. |
| `bins` | `int` | `16` | Number of histogram bins when deep=True. |

### `run`

Tools that actually run a simulation and return what happened.

#### step_simulation

```python
step_simulation(dopnet: str, frames: int = 1, deep_fields: bool = False, speed_limit: float = 100000.0)
```

Advances N frames from the current frame and returns per-frame state.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `frames` | `int` | `1` | Number of frames to advance. 1 means just the next frame. |
| `deep_fields` | `bool` | `False` | Whether to read fields down to voxels for histograms and NaN counts. Slow for large fields. Default is the cheap min/max/mean only. |
| `speed_limit` | `float` | `100000.0` | Marks divergence when point speeds exceed this. |

#### test_simulation

```python
test_simulation(dopnet: str, start: int = 1, end: int = 10, resolution_factor: float = 2.0, substeps: int | None = None, deep_fields: bool = False, speed_limit: float = 100000.0, extra_parms: list[str] | None = None)
```

Runs N frames at low resolution and returns a per-frame report.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `start` | `int` | `1` | Start frame. |
| `end` | `int` | `10` | End frame. The closer to start, the faster it finishes. |
| `resolution_factor` | `float` | `2.0` | How many times to enlarge voxel/particle spacing. 1 runs at the original resolution. |
| `substeps` | `int \| None` | `None` | Substeps to use during the test run. Unchanged if omitted. |
| `deep_fields` | `bool` | `False` | Whether to read fields down to voxels. Usually affordable at low resolution. |
| `speed_limit` | `float` | `100000.0` | Marks divergence when point speeds exceed this. |
| `extra_parms` | `list[str] \| None` | `None` | Parameter paths to scale along with it, for things outside the dopnet such as SOP source resolution. Example: ["/obj/flip_src/flipsource1/particlesep"]. |

#### reset_simulation

```python
reset_simulation(dopnet: str, cook_first_frame: bool = True)
```

Discards the simulation cache and returns to the initial state. Returns the memory freed.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `cook_first_frame` | `bool` | `True` | Whether to cook the start frame once after resetting. Lets you check the initial state right after the reset. |

#### sim_memory

```python
sim_memory(dopnet: str, top: int = 15)
```

Breaks simulation memory down by object and subdata.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `top` | `int` | `15` | How many of the largest subdata to show. |

### `cache`

Tools that bake simulation results to .sim files, read them back and show their status.

#### write_sim_cache

```python
write_sim_cache(dopnet: str, directory: str, start: int, end: int, comment: str, filename: str | None = None, compress: bool = True, deep_fields: bool = False, speed_limit: float = 100000.0, background: bool = False)
```

Bakes the simulation over a frame range into .sim files through a Dynamics ROP in /out.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `directory` | `str` | required | Directory for the .sim files. Variables such as $HIP are used as-is - set verbatim on the ROP so they still resolve when the scene moves. The ROP creates it if missing. |
| `start` | `int` | required | Start frame. |
| `end` | `int` | required | End frame. Test with 1-2 frames close to start first. |
| `comment` | `str` | required | Comment for the ROP. Required. Stored in the scene, so in English. Example: "Bake tower collapse, frames 1-120". |
| `filename` | `str \| None` | `None` | File name pattern. Defaults to "<dopnet name>.$SF.sim". The frame slot must hold $SF (simulation frame) or $F. |
| `compress` | `bool` | `True` | Whether to compress the .sim files. Off makes them larger but slightly faster to read. |
| `deep_fields` | `bool` | `False` | Whether to include field histograms in the foreground report. |
| `speed_limit` | `float` | `100000.0` | In the foreground report, marks divergence when point or rigid body speeds exceed this. |
| `background` | `bool` | `False` | If True, bakes in a separate process and does not wait for completion. |

#### load_sim_cache

```python
load_sim_cache(dopnet: str, comment: str, pattern: str | None = None, enable: bool = True)
```

Makes the simulation read back a baked .sim cache (enable=True) or turns the readback off (enable=False).

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `comment` | `str` | required | Comment for the File DOP. Required. In English. Example: "Read baked tower collapse". |
| `pattern` | `str \| None` | `None` | File pattern to read. If omitted, uses the raw dopoutput of this dopnet's Dynamics ROP (the one write_sim_cache built). Example: $HIP/sim/tower.$SF.sim. |
| `enable` | `bool` | `True` | If False, turns reading off (mode=none) so the simulation solves again. |

#### sim_cache_status

```python
sim_cache_status(dopnet: str, start: int | None = None, end: int | None = None)
```

This simulation's cache state — the memory cache, the Dynamics ROP output, and .sim files for a File DOP.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
| `start` | `int \| None` | `None` | Start frame to check. Defaults to the playbar start. |
| `end` | `int \| None` | `None` | End frame to check. Defaults to the playbar end. |

### `check`

Tool that finds what is missing before running.

#### validate_simulation

```python
validate_simulation(dopnet: str)
```

Checks the simulation setup before running and returns what is missing and how to fix it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `dopnet` | `str` | required | DOP network path. |
