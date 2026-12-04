# houdini_mcp

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp.json` |
| requires | - |
| Tools | 5 |
| Modules (`TOOL_MODULES`) | `entries`, `feedback` |

## Overview

Houdini MCP - the MCP server and tool registry that run inside Houdini.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`houdini-mcp-workflow`](python3.13libs/houdini_mcp/skills/houdini-mcp-workflow/SKILL.md) | Working rules for driving a live Houdini session through the Houdini MCP tools. Use at the start of any Houdini task (building, editing, simulating, rendering, exporting) and whenever a Houdini MCP tool fails, times out, or the scene looks different from what you expected. |
| [`pack-skill-authoring`](python3.13libs/houdini_mcp/skills/pack-skill-authoring/SKILL.md) | For developers of the HoudiniMCP repository, not for scene work: write, extend or port a skill that a pack serves over MCP (SKILL.md inside the pack's Python package) - placement and extend-vs-new, the description that makes the model pick it, the body layout, measuring every Houdini fact in a live session, citing general CG knowledge, and the checks. Use when adding or revising a pack skill, or porting one from another DCC such as the Blender agent skills. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`get_entries`](#get_entries) | `entries` | List the tool packages: key, description, whether loaded, and the tools each one contains. |  |
| [`load_package`](#load_package) | `entries` | Load a tool package so its tools become callable. Returns the tools that were added. |  |
| [`unload_package`](#unload_package) | `entries` | Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable. |  |
| [`describe_tool`](#describe_tool) | `entries` | Show one loaded tool's full description, argument schema, package and undo behaviour. |  |
| [`report_issue`](#report_issue) | `feedback` | Report a problem with the Houdini MCP tools themselves, so the developers can fix it. |  |

## Details by module

### `entries`

Core tools: list the package entries and load or unload packages.

#### get_entries

```python
get_entries(package: str | None = None)
```

List the tool packages: key, description, whether loaded, and the tools each one contains.

| Argument | Type | Default | Description |
|---|---|---|---|
| `package` | `str \| None` | `None` | Show only this package (key such as "sop", or full name). Omit for all. |

#### load_package

```python
load_package(package: str)
```

Load a tool package so its tools become callable. Returns the tools that were added.

| Argument | Type | Default | Description |
|---|---|---|---|
| `package` | `str` | required | Package key from get_entries, such as "sop", "dop", "lop". The full name (houdini_mcp_sop) is accepted too. |

#### unload_package

```python
unload_package(package: str)
```

Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable.

| Argument | Type | Default | Description |
|---|---|---|---|
| `package` | `str` | required | Package key from get_entries, such as "sop". |

#### describe_tool

```python
describe_tool(name: str)
```

Show one loaded tool's full description, argument schema, package and undo behaviour.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str` | required | Tool name, such as "create_node". |

### `feedback`

Core tool: let the model report a problem with the MCP tools themselves.

#### report_issue

```python
report_issue(kind: IssueKind, summary: str, tool: str | None = None, details: str | None = None)
```

Report a problem with the Houdini MCP tools themselves, so the developers can fix it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `kind` | `IssueKind` | required | bug, wrong_result, unclear_doc, missing_tool or workaround, as described above. |
| `summary` | `str` | required | One sentence: what happened and what you expected, e.g. "set_view fails on an orthographic viewport instead of switching it to perspective". |
| `tool` | `str \| None` | `None` | The tool concerned, e.g. "set_view". Omit for a missing tool or a general issue. |
| `details` | `str \| None` | `None` | Optional specifics: the arguments you sent, the error text, what you did instead. |
