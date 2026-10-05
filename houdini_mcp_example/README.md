# houdini_mcp_example

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_example.json.example` |
| requires | `houdini_mcp` |
| Tools | 1 |
| Modules (`TOOL_MODULES`) | `tools` |

## Overview

Minimal example pack showing how to write a tool pack. Not loaded by default.

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`hello_houdini`](#hello_houdini) | `tools` | Show a small dialog in Houdini (example tool of the example pack). |  |

## Details by module

### `tools`

Minimal example showing how to write a tool pack.

#### hello_houdini

```python
hello_houdini(message: str = 'Hello, Houdini!', kind: DialogKind = 'info')
```

Show a small dialog in Houdini (example tool of the example pack).

| Argument | Type | Default | Description |
|---|---|---|---|
| `message` | `str` | `'Hello, Houdini!'` | Text shown in the dialog, in English. |
| `kind` | `DialogKind` | `'info'` | Dialog icon: info or warning. |
