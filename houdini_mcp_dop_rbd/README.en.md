# houdini_mcp_dop_rbd

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_dop_rbd.json` |
| requires | `houdini_mcp`, `houdini_mcp_dop` |
| Tools | 3 |
| Modules (`TOOL_MODULES`) | `diagnose`, `constraints` |

## Overview

```text
RBD pack for DOP - diagnoses pieces and rigid body simulations.

    diagnose      rbd_piece_stats (check pieces before simulating), rbd_sim_report (read a simulation frame by frame)
    constraints   rbd_constraint_stats (constraint kinds, strengths, connections per piece)

houdini_mcp_dop holds what is solver-independent; what only makes sense for RBD lives here (the
pack split rule in the project CLAUDE.md). The only target is the Bullet RBD Solver DOP inside a
dopnet (confirmed decision) - the SOP-level "RBD Bullet Solver" SOP hides a whole DOP network
inside it where dopnet diagnostics cannot see, so it is not accepted (`_common._require_sop`
refuses it).

This pack does not import other tool packs (including houdini_mcp_base - confirmed decision).
The helpers it needs live in this pack's `_common.py`. Code duplication is allowed; duplicate MCP
tools are not.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`rbd_piece_stats`](#rbd_piece_stats) | `diagnose` | Checks RBD pieces before simulating. Finds pieces that will fall as soon as it starts. |  |
| [`rbd_sim_report`](#rbd_sim_report) | `diagnose` | Reads an RBD simulation frame by frame and returns what moved and broke when. |  |
| [`rbd_constraint_stats`](#rbd_constraint_stats) | `constraints` | Summarizes RBD constraint geometry by kind, strength and connections per piece. |  |

## Details by module

### `diagnose`

Diagnose RBD pieces and simulations - when things collapse, the numbers say why.

#### rbd_piece_stats

```python
rbd_piece_stats(path: str, constraints: str | None = None, constraints_output: int = 0, density: float = 1000.0, sliver_volume: float = 0.05, output: int = 0, limit: int = 10)
```

Checks RBD pieces before simulating. Finds pieces that will fall as soon as it starts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs the pieces. Examples: rbdmaterialfracture, voronoifracture, assemble |
| `constraints` | `str \| None` | `None` | SOP that outputs constraint geometry. When given, counts constraints per piece. Example: connectadjacentpieces |
| `constraints_output` | `int` | `0` | Output number of the constraints node. RBD Constraint Properties is 1. |
| `density` | `float` | `1000.0` | Density (kg/m³) used to estimate mass. If the pieces have density, that is used. |
| `sliver_volume` | `float` | `0.05` | Pieces with a volume below this count as slivers (m³). |
| `output` | `int` | `0` | Output number of the path node. |
| `limit` | `int` | `10` | Number of pieces to include in the list. At most 50. |

#### rbd_sim_report

```python
rbd_sim_report(path: str, frames: list[float] | None = None, start: float = 1, end: float = 24, exclude: str = '', quiet_until: float | None = None, constraints: str | None = None, constraints_output: int | None = None, moved_threshold: float = 0.1, output: int = 0, group_by: str = '', limit: int = 10)
```

Reads an RBD simulation frame by frame and returns what moved and broke when.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs the simulated pieces. Examples: dopimport, a SOP-level dopnet node |
| `frames` | `list[float] \| None` | `None` | Frames to look at. If omitted, start-end is split into about 12. |
| `start` | `float` | `1` | Start frame when frames is omitted. |
| `end` | `float` | `24` | End frame when frames is omitted. |
| `exclude` | `str` | `''` | Piece name patterns to leave out of the statistics, several separated by spaces. Example: "projectile". Excluded pieces are shown separately with their positions only. |
| `quiet_until` | `float \| None` | `None` | Pieces must stay still until this frame (usually just before impact). |
| `constraints` | `str \| None` | `None` | SOP that outputs the constraint geometry per frame. Example: a dopimport with Geometry Data Path=ConstraintGeometry. If omitted, looks for another output of the path node whose label contains Constraint; if there is none, constraints are not counted. |
| `constraints_output` | `int \| None` | `None` | Output number to read constraints from: a port of the constraints node when it is given (0 if omitted), otherwise a port of the path node. |
| `moved_threshold` | `float` | `0.1` | Moving more than this counts as "moved" (m). |
| `output` | `int` | `0` | Output number to read pieces from. dopimport and dopnet only have 0. One point per piece is fastest - set a DOP Import to Import Style=Create Points to Represent Objects and pass its path as path. |
| `group_by` | `str` | `''` | Name of a per-piece string attribute. When given, splits the moved count by its value for each frame (read from output 0). Example: "part" - tells whether only the roof falls or the walls are pushed too. |
| `limit` | `int` | `10` | Number of pieces to include in the list. At most 50. |

### `constraints`

Reads RBD constraint geometry - actually tells glue, hard and soft apart.

#### rbd_constraint_stats

```python
rbd_constraint_stats(path: str, output: int = 0, limit: int = 10)
```

Summarizes RBD constraint geometry by kind, strength and connections per piece.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs constraints. Examples: rbdconstraintproperties (output 1), connectadjacentpieces, a wrangle that sets constraint_name, dopimport (Constraint Network data). |
| `output` | `int` | `0` | Output number of the path node. RBD Constraint Properties is 1. |
| `limit` | `int` | `10` | Number of pieces to include in the per-piece connection list. At most 50. |
