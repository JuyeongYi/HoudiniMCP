# houdini_mcp_top

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_top.json` |
| requires | `houdini_mcp` |
| Tools | 5 |
| Modules (`TOOL_MODULES`) | `cook`, `workitems`, `scheduler` |

## Overview

```text
TOP (PDG) pack - cooks TOP networks and shows why work items failed.

    cook       cook_top (generate/cook/dirty/cancel; foreground, in-session async, background),
               top_status (work item counts by state, schedulers, node errors)
    workitems  failed_work_items (failures grouped by cause, with log tails),
               work_item_info (attributes, output files, command, log)
    scheduler  list_schedulers (scheduler type, slots, number of running jobs)

Building TOP networks is done with base's create_node / connect_nodes / set_parms. This pack only
covers what exists only in PDG - cooking and work items.

`_pdg` and `_jobs` are helpers, not tools. `_pdg` does not import houdini_mcp, so the background
hython process summarizes results with the same code.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`cook_top`](#cook_top) | `cook` | Cooks a TOP node or TOP network - generate / cook / dirty / cancel. |  |
| [`top_status`](#top_status) | `cook` | Returns work item counts by state, progress, schedulers and node errors for a TOP node or network in this session. |  |
| [`failed_work_items`](#failed_work_items) | `workitems` | Groups failed work items by cause and returns them with command, exit code and log tail. |  |
| [`work_item_info`](#work_item_info) | `workitems` | Returns one work item's attributes, output files, command, dependencies and log. |  |
| [`list_schedulers`](#list_schedulers) | `scheduler` | For each scheduler in a TOP network, returns type, whether it is the default, slot settings, and running/queued job counts. |  |

## Details by module

### `cook`

Cooks TOP networks and counts states.

#### cook_top

```python
cook_top(path: str, mode: CookMode = 'cook', background: bool = False, wait: bool = True, remove_outputs: bool = False)
```

Cooks a TOP node or TOP network - generate / cook / dirty / cancel.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node or TOP network path. Examples: /obj/topnet1, /tasks/topnet1/render_frames. |
| `mode` | `CookMode` | `'cook'` | generate=only creates work items without cooking (to check counts and attributes), cook=generates and cooks, dirty=removes work items (the whole network for a network, that node for a node), cancel=stops a cook running in this session (cancelCook). A job launched with background=True is not stopped here - use base's cancel_job(job=...). |
| `background` | `bool` | `False` | If True, snapshots the current session (saveAsBackup) into the job directory and cooks it in a separate hython process. The user's .hip is neither saved nor overwritten, and $HIP points at the original scene directory. Unsaved changes are included in the snapshot. Returns a job without waiting for completion. Only for mode generate / cook. Refuses a scene that was never saved (no $HIP) - save_scene first. |
| `wait` | `bool` | `True` | If False, starts an asynchronous cook in this session and returns immediately. Poll with top_status. Only for cook / generate with background=False. |
| `remove_outputs` | `bool` | `False` | For mode=dirty, also deletes the output files the work items wrote to disk. |

#### top_status

```python
top_status(path: str)
```

Returns work item counts by state, progress, schedulers and node errors for a TOP node or network in this session.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node or TOP network path. Example: /obj/topnet1. |

### `workitems`

Digs into work items - why they failed, what they took in and what they produced.

#### failed_work_items

```python
failed_work_items(path: str | None = None, limit: int = 10, tail_lines: int = 20, job: str | None = None)
```

Groups failed work items by cause and returns them with command, exit code and log tail.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str \| None` | `None` | TOP node or TOP network path. For a network, every node inside is checked. Omitted when job is given. |
| `limit` | `int` | `10` | Maximum number of cause groups returned, cut from the most frequent. For a job, can only cut within the 20 kept in the summary. |
| `tail_lines` | `int` | `20` | Number of log tail lines per representative item (excluding blank lines). For a job, can only reduce within the 20 lines kept in the summary. |
| `job` | `str \| None` | `None` | Background job id. When given, reads from the summary that process left when it finished. |

#### work_item_info

```python
work_item_info(path: str, index: int | None = None, id: int | None = None, tail_lines: int = 30)
```

Returns one work item's attributes, output files, command, dependencies and log.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | TOP node path (when picking by index). When picking by id, a network path also works. |
| `index` | `int \| None` | `None` | Work item index within the node. Give either this or id. |
| `id` | `int \| None` | `None` | Work item id (unique across the graph). |
| `tail_lines` | `int` | `30` | Number of log tail lines to include (excluding blank lines). 0 includes no log. |

### `scheduler`

TOP network schedulers - what runs the work items and how many at once.

#### list_schedulers

```python
list_schedulers(topnet: str)
```

For each scheduler in a TOP network, returns type, whether it is the default, slot settings, and running/queued job counts.

| Argument | Type | Default | Description |
|---|---|---|---|
| `topnet` | `str` | required | TOP network path. A TOP node path inside it also shows that network. |
