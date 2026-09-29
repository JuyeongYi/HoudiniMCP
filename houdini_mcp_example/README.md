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
| [`add_sticky_note`](#add_sticky_note) | `tools` | Add a sticky note to a network (example tool of the example pack). | ✓ |

## Details by module

### `tools`

Minimal example showing how to write a tool pack.

#### add_sticky_note

```python
add_sticky_note(parent: str, text: str, color: NoteColor = 'yellow')
```

Add a sticky note to a network (example tool of the example pack).

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Path of the network to put the note in, e.g. /obj/geo1. |
| `text` | `str` | required | Note text (English). |
| `color` | `NoteColor` | `'yellow'` | Note color: yellow, blue, green or red. |
