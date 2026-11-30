# houdini_mcp_dop_rbd

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_dop_rbd.json` |
| requires | `houdini_mcp`, `houdini_mcp_dop` |
| Tools | 3 |
| Modules (`TOOL_MODULES`) | `diagnose`, `constraints` |

## Overview

RBD specialist tools: inspect fracture pieces before a sim and read RBD simulations frame by frame. Targets Bullet RBD Solver DOPs inside a dopnet only.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`rbd-destruction`](python3.13libs/houdini_mcp_dop_rbd/skills/rbd-destruction/SKILL.md) | Set up and diagnose rigid-body destruction in Houdini with the dop_rbd package tools - fractured or stacked pieces, glue constraints, density and mass, pinned foundations, and frame-by-frame simulation reports. Use when building an RBD destruction, when pieces fall apart at frame one, the whole structure slides, nothing breaks, or you need to know what moved and broke when. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`rbd_piece_stats`](#rbd_piece_stats) | `diagnose` | Check RBD pieces before the sim and find pieces that would fall apart at the start. |  |
| [`rbd_sim_report`](#rbd_sim_report) | `diagnose` | Read an RBD simulation frame by frame: what moves and what breaks, and when. |  |
| [`rbd_constraint_stats`](#rbd_constraint_stats) | `constraints` | Summarize RBD constraint geometry by kind, strength, and per-piece connection count. |  |

## Details by module

### `diagnose`

Diagnose RBD pieces before a sim and read the simulation frame by frame to see why it collapses.

#### rbd_piece_stats

```python
rbd_piece_stats(path: str, constraints: str | None = None, constraints_output: int = 0, density: float = 1000.0, sliver_volume: float = 0.05, output: int = 0, limit: int = 10)
```

Check RBD pieces before the sim and find pieces that would fall apart at the start.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs the pieces, e.g. rbdmaterialfracture, voronoifracture, assemble |
| `constraints` | `str \| None` | `None` | SOP that outputs the constraint geometry. If given, constraints per piece are counted, e.g. connectadjacentpieces |
| `constraints_output` | `int` | `0` | Output number of the constraints node. 1 for RBD Constraint Properties. |
| `density` | `float` | `1000.0` | Density used to estimate mass (kg/m^3). A per-piece density attribute wins. |
| `sliver_volume` | `float` | `0.05` | Pieces below this volume count as slivers (m^3). |
| `output` | `int` | `0` | Output number of the path node. |
| `limit` | `int` | `10` | Number of pieces in the lists. Max 50. |

#### rbd_sim_report

```python
rbd_sim_report(path: str, frames: list[float] | None = None, start: float = 1, end: float = 24, exclude: str = '', quiet_until: float | None = None, constraints: str | None = None, constraints_output: int | None = None, moved_threshold: float = 0.1, output: int = 0, group_by: str = '', limit: int = 10)
```

Read an RBD simulation frame by frame: what moves and what breaks, and when.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs the simulated pieces, e.g. dopimport, or a SOP-level dopnet node |
| `frames` | `list[float] \| None` | `None` | Frames to look at. Omit to split start..end into about 12. |
| `start` | `float` | `1` | Start frame when frames is omitted. |
| `end` | `float` | `24` | End frame when frames is omitted. |
| `exclude` | `str` | `''` | Space-separated piece-name patterns to leave out of the statistics, e.g. "projectile". Excluded pieces still show their positions. |
| `quiet_until` | `float \| None` | `None` | Pieces must stay still up to this frame (usually just before impact). |
| `constraints` | `str \| None` | `None` | SOP that outputs the constraint geometry per frame, e.g. a dopimport with Geometry Data Path=ConstraintGeometry. If omitted, looks for another output of the path node whose label contains Constraint; if none, constraints are not counted. |
| `constraints_output` | `int \| None` | `None` | Output number to read constraints from. With constraints given, the port of that node (default 0); otherwise a port of the path node. |
| `moved_threshold` | `float` | `0.1` | Pieces displaced more than this count as moved (m). |
| `output` | `int` | `0` | Output number to read pieces from. dopimport/dopnet have only 0. One point per piece is fastest: set DOP Import to Import Style=Create Points to Represent Objects and pass that as path. |
| `group_by` | `str` | `''` | Name of a per-piece string attribute. If given, moved counts are split by its value each frame (read from output 0), e.g. "part" to tell whether only the roof falls or the walls get pushed too. |
| `limit` | `int` | `10` | Number of pieces in the lists. Max 50. |

### `constraints`

Read RBD constraint geometry: tells glue/hard/soft apart, with strength and per-piece counts.

#### rbd_constraint_stats

```python
rbd_constraint_stats(path: str, output: int = 0, limit: int = 10)
```

Summarize RBD constraint geometry by kind, strength, and per-piece connection count.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP that outputs the constraints, e.g. rbdconstraintproperties (output 1), connectadjacentpieces, a wrangle that sets constraint_name, dopimport (Constraint Network data). |
| `output` | `int` | `0` | Output number of the path node. 1 for RBD Constraint Properties. |
| `limit` | `int` | `10` | Number of pieces in the per-piece connection list. Max 50. |
