# houdini_mcp_example

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_example.json.example` |
| requires | `houdini_mcp` |
| Tools | 1 |
| Modules (`TOOL_MODULES`) | `tools` |

## Overview

```text
Minimal example pack showing how to write a tool pack. It is not loaded by default.

Its package JSON is `packages/houdini_mcp_example.json.example`, an extension Houdini does
not read. To start a new pack, copy this pack and drop the `.example` from the JSON name.
To try it out, copy the JSON to `.json`.

List the names of the modules that contain tools in TOOL_MODULES and register_pack loads them one
by one. Modules are not imported here so that one broken module does not stop the rest from
registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`add_sticky_note`](#add_sticky_note) | `tools` | Adds a sticky note to a network (the example tool of the example pack). | ✓ |

## Details by module

### `tools`

Minimal example showing how to write a tool pack.

#### add_sticky_note

```python
add_sticky_note(parent: str, text: str, color: NoteColor = 'yellow')
```

Adds a sticky note to a network (the example tool of the example pack).

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Network path to add the note to. Example: /obj/geo1 |
| `text` | `str` | required | Text to write on the note (in English). |
| `color` | `NoteColor` | `'yellow'` | Note color. One of yellow, blue, green, red. |
