# houdini_mcp

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp.json` |
| requires | - |
| Tools | 4 |
| Modules (`TOOL_MODULES`) | `entries` |

## Overview

```text
Houdini MCP - the MCP server and tool registry that run inside Houdini.

A tool package only needs the `tool` decorator and the registry from this module;
it does not need to know how the server works.

    from houdini_mcp import tool

    @tool()
    def scene_path() -> str:
        "Current scene file path."
        import hou
        return hou.hipFile.path()

The server itself (`houdini_mcp.server`) is not imported here. If touching this module from a
package's pythonrc.py pulled in the MCP SDK, tool registration would fail wholesale where the
SDK is missing. uiready.py imports the server separately.

The core also owns the package entries: packages register an entry and are loaded on demand
with load_package; get_entries, load_package, unload_package and describe_tool live here.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`get_entries`](#get_entries) | `entries` | List the tool packages: key, description, whether loaded, and the tools each one contains. |  |
| [`load_package`](#load_package) | `entries` | Load a tool package so its tools become callable. Returns the tools that were added. |  |
| [`unload_package`](#unload_package) | `entries` | Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable. |  |
| [`describe_tool`](#describe_tool) | `entries` | Show one loaded tool's full description, argument schema, package and undo behaviour. |  |

## Details by module

### `entries`

Tools the core owns directly - listing package entries and loading/unloading them.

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
