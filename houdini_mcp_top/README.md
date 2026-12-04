# houdini_mcp_top

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_top.json` |
| requires | `houdini_mcp` |
| Tools | 5 |
| Modules (`TOOL_MODULES`) | `cook`, `workitems`, `scheduler` |

## Overview

TOP (PDG) tools: cook TOP networks (foreground, session-async or background hython), count work items by state, inspect why work items failed, and list schedulers. Building TOP networks is done with the base create_node / connect_nodes / set_parms.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`pdg-cooking`](python3.13libs/houdini_mcp_top/skills/pdg-cooking/SKILL.md) | Cook Houdini TOP (PDG) networks and find out why work items failed with the top package tools - generate, cook, dirty and cancel, in the foreground, asynchronously in the session or in a background hython, then status counts, failure causes grouped with commands, exit codes and log tails, per-item attributes and outputs, and scheduler slots. Use whenever you build or run a TOP network, a wedge or a batch of ROP fetches, or when work items fail, hang or cook slowly. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`cook_top`](#cook_top) | `cook` | Cook a TOP node or TOP network: generate / cook / dirty / cancel. |  |
| [`top_status`](#top_status) | `cook` | Report work-item counts per state, progress, scheduler and node errors for a TOP node or network in this session. |  |
| [`failed_work_items`](#failed_work_items) | `workitems` | Group failed work items by cause, with command, exit code and log tail. |  |
| [`work_item_info`](#work_item_info) | `workitems` | Return one work item's attributes, output files, command, dependencies and log. |  |
| [`list_schedulers`](#list_schedulers) | `scheduler` | List each scheduler of a TOP network: type, default flag, slot settings, and running / queued work item counts. |  |

## Details by module

### `cook`

Cook TOP networks (cook_top) and count work items by state (top_status).

#### cook_top

```python
cook_top(path: str, mode: CookMode = 'cook', background: bool = False, wait: bool = True, remove_outputs: bool = False)
```

Cook a TOP node or TOP network: generate / cook / dirty / cancel.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node or TOP network path, e.g. /obj/topnet1, /tasks/topnet1/render_frames. |
| `mode` | `CookMode` | `'cook'` | generate = create work items without cooking (to check counts and attributes); cook = generate and cook; dirty = clear work items (all for a network, that node for a node); cancel = stop the cook running in this session (cancelCook). Jobs started with background=True are not stopped here; use the base cancel_job(job=...). |
| `background` | `bool` | `False` | If True, snapshot the current session (saveAsBackup) into a job directory and cook it in a separate hython process. The user's .hip is neither saved nor overwritten and $HIP still points at the original scene directory. Unsaved changes are included in the snapshot. Returns a job without waiting for completion. Only for mode generate / cook. A scene that was never saved (no $HIP) is refused; run save_scene first. |
| `wait` | `bool` | `True` | If False, start the cook asynchronously in this session and return immediately; poll with top_status. Applies only to cook / generate with background=False. |
| `remove_outputs` | `bool` | `False` | With mode=dirty, also delete the output files the work items wrote to disk. |

#### top_status

```python
top_status(path: str)
```

Report work-item counts per state, progress, scheduler and node errors for a TOP node or network in this session.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node or TOP network path, e.g. /obj/topnet1. |

### `workitems`

Dig into work items: why they failed, what they received and produced.

#### failed_work_items

```python
failed_work_items(path: str | None = None, limit: int = 10, tail_lines: int = 20, job: str | None = None)
```

Group failed work items by cause, with command, exit code and log tail.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | TOP node or TOP network path. For a network, all nodes inside are inspected. Omit it when job is given. |
| `limit` | `int` | `10` | Maximum number of cause groups returned, most frequent first. For a job it can only trim within the 20 stored in the summary. |
| `tail_lines` | `int` | `20` | Log lines per representative item (blank lines excluded). For a job it can only shorten within the 20 stored lines. |
| `job` | `str \| None` | `None` | Background job id. If given, reads the summary the process wrote when it finished. |

#### work_item_info

```python
work_item_info(path: str, index: int | None = None, id: int | None = None, tail_lines: int = 30)
```

Return one work item's attributes, output files, command, dependencies and log.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node path (when selecting by index). A network path is also fine when selecting by id. |
| `index` | `int \| None` | `None` | Work item position within the node. Give this or id. |
| `id` | `int \| None` | `None` | Work item id (unique across the graph). |
| `tail_lines` | `int` | `30` | Number of log tail lines (blank lines excluded). 0 omits the log. |

### `scheduler`

Inspect TOP schedulers: which scheduler runs work items and how many run concurrently.

#### list_schedulers

```python
list_schedulers(topnet: str)
```

List each scheduler of a TOP network: type, default flag, slot settings, and running / queued work item counts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `topnet` | `str` | required | TOP network path. A TOP node path inside it also works and selects its network. |
