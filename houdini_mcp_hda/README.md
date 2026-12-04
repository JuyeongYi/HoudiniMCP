# houdini_mcp_hda

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_hda.json` |
| requires | `houdini_mcp` |
| Tools | 24 |
| Modules (`TOOL_MODULES`) | `create`, `interface`, `edit_loop`, `sections`, `manage`, `vcs`, `check` |

## Overview

HDA authoring and management tools: bake subnets into digital assets, build their interface, install them and keep them under version control.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`hda-authoring`](python3.13libs/houdini_mcp_hda/skills/hda-authoring/SKILL.md) | Turn Houdini subnets into Digital Assets and maintain them with the hda package tools - collapse nodes into a subnet, create the asset, build the parameter interface, promote/edit inner parameters, unlock and re-save instance contents, edit sections and callbacks, set Tab-menu/input/label/icon options, install/reload, validate by cooking (including required-input wiring), and expand/collapse for Git. Use when packaging a network as an HDA, changing an HDA's interface, contents or scripts, or when an HDA fails to install, cook or validate. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_hda`](#create_hda) | `create` | Bake a subnet into a digital asset (HDA). | ✓ |
| [`save_as_hda`](#save_as_hda) | `create` | Copy an existing HDA definition to another .hda file, optionally renaming it. | ✓ |
| [`hda_interface`](#hda_interface) | `interface` | Read the parameter interface of an HDA definition, expanded through folders. |  |
| [`add_hda_parm`](#add_hda_parm) | `interface` | Add a new parameter to an HDA definition's interface and save the .hda file. | ✓ |
| [`promote_parm`](#promote_parm) | `interface` | Promote an inner node's parameter to the HDA interface and link it by expression. | ✓ |
| [`remove_hda_parm`](#remove_hda_parm) | `interface` | Remove a parameter or folder from the HDA interface. | ✓ |
| [`reorder_hda_parms`](#reorder_hda_parms) | `interface` | Reorder the top-level entries of the HDA interface. | ✓ |
| [`edit_hda_parm`](#edit_hda_parm) | `interface` | Edit an existing HDA interface parameter in place. | ✓ |
| [`collapse_to_subnet`](#collapse_to_subnet) | `edit_loop` | Collapse several nodes into one subnet, as preparation for baking an HDA. | ✓ |
| [`set_hda_editable`](#set_hda_editable) | `edit_loop` | Unlock or relock the contents of an HDA instance. | ✓ |
| [`save_hda_contents`](#save_hda_contents) | `edit_loop` | Bake an unlocked instance's contents into the definition and save the .hda file. | ✓ |
| [`hda_sections`](#hda_sections) | `sections` | List the sections of an HDA definition with size, language and a content preview. |  |
| [`get_hda_section`](#get_hda_section) | `sections` | Read the full contents of one section. |  |
| [`set_hda_section`](#set_hda_section) | `sections` | Write a section's contents and save the .hda file; created if missing. | ✓ |
| [`remove_hda_section`](#remove_hda_section) | `sections` | Remove a section and save the .hda file. | ✓ |
| [`install_hda`](#install_hda) | `manage` | Install an .hda library into this session and report what came in. | ✓ |
| [`uninstall_hda`](#uninstall_hda) | `manage` | Remove an .hda library from this session; the file itself is kept. | ✓ |
| [`reload_hda`](#reload_hda) | `manage` | Re-read an .hda file from disk; scene instances update to the new definition. | ✓ |
| [`list_installed_hdas`](#list_installed_hdas) | `manage` | List the HDA libraries installed in this session and the assets inside them. |  |
| [`hda_info`](#hda_info) | `manage` | Read one HDA definition in detail: metadata, options, sections and instances. |  |
| [`set_hda_options`](#set_hda_options) | `manage` | Edit the metadata of an existing HDA definition (inputs, label, icon, Tab menu placement). | ✓ |
| [`expand_hda`](#expand_hda) | `vcs` | Expand an .hda file into a directory in a Git-friendly shape. | ✓ |
| [`collapse_hda`](#collapse_hda) | `vcs` | Collapse an expanded directory back into an .hda file. | ✓ |
| [`validate_hda`](#validate_hda) | `check` | Instantiate and cook an HDA to check that it works; temporary nodes are deleted. | ✓ |

## Details by module

### `create`

Bake subnets into digital assets and copy definitions to other files.

#### create_hda

```python
create_hda(path: str, name: str, hda_file: str, comment: str, namespace: str | None = None, version: str | None = None, label: str | None = None, icon: str | None = None, min_inputs: int = 0, max_inputs: int = 0)
```

Bake a subnet into a digital asset (HDA).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Subnet node to bake. E.g. /obj/castle/wall_builder |
| `name` | `str` | required | Core type name, without `::`. E.g. brick_maker |
| `hda_file` | `str` | required | .hda file to write; created if missing. |
| `comment` | `str` | required | What the asset does, in English. Set on both node and definition. |
| `namespace` | `str \| None` | `None` | Type name namespace. E.g. krafton |
| `version` | `str \| None` | `None` | Type name version. E.g. "1.0" |
| `label` | `str \| None` | `None` | Tab menu label, in English. Houdini picks one if omitted. |
| `icon` | `str \| None` | `None` | Icon name. E.g. SOP_box |
| `min_inputs` | `int` | `0` | Minimum number of inputs. |
| `max_inputs` | `int` | `0` | Maximum number of inputs; 0 means no inputs. |

#### save_as_hda

```python
save_as_hda(target: str, hda_file: str, name: str | None = None, namespace: str | None = None, version: str | None = None, label: str | None = None, install: bool = True)
```

Copy an existing HDA definition to another .hda file, optionally renaming it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | Source: an HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |
| `hda_file` | `str` | required | .hda file to copy into; created if missing. |
| `name` | `str \| None` | `None` | New core name; keeps the source name if omitted. |
| `namespace` | `str \| None` | `None` | New namespace; keeps the source one if omitted. |
| `version` | `str \| None` | `None` | New version; keeps the source one if omitted. |
| `label` | `str \| None` | `None` | Tab menu label, in English. |
| `install` | `bool` | `True` | If True, install the copied file into this session. |

### `interface`

Build the parameter interface of an HDA **definition**.

#### hda_interface

```python
hda_interface(target: str)
```

Read the parameter interface of an HDA definition, expanded through folders.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name (Sop/ns::brick_maker::1.0). |

#### add_hda_parm

```python
add_hda_parm(target: str, kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator'], name: str, label: str, size: int = 1, default: Any = None, min_value: float | None = None, max_value: float | None = None, menu_items: list[str] | None = None, menu_labels: list[str] | None = None, string_type: Literal['regular', 'file', 'node', 'node_list'] = 'regular', help_text: str | None = None, folder: list[str] | None = None, disable_when: str | None = None, hide_when: str | None = None, script_callback: str | None = None, script_callback_language: Literal['python', 'hscript'] = 'python')
```

Add a new parameter to an HDA definition's interface and save the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `kind` | `Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']` | required | float / int / string / toggle / menu / button / ramp_float / ramp_color / separator. |
| `name` | `str` | required | Internal name used by expressions and set_parms. E.g. wall_height |
| `label` | `str` | required | UI label, in English. E.g. "Wall Height" |
| `size` | `int` | `1` | Number of components; only for float/int/string. |
| `default` | `Any` | `None` | Default value. For vectors pass a list or one value to fill all components. For menus a token ("b") or 0-based index (1). |
| `min_value` | `float \| None` | `None` | Slider minimum. |
| `max_value` | `float \| None` | `None` | Slider maximum. |
| `menu_items` | `list[str] \| None` | `None` | Choices for the menu kind. |
| `menu_labels` | `list[str] \| None` | `None` | Display names for those choices. |
| `string_type` | `Literal['regular', 'file', 'node', 'node_list']` | `'regular'` | For the string kind: regular / file / node / node_list. |
| `help_text` | `str \| None` | `None` | Parameter tooltip, in English. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in. E.g. ["Controls"]; created if missing. |
| `disable_when` | `str \| None` | `None` | Disable condition. E.g. `{ usefile == 0 }` |
| `hide_when` | `str \| None` | `None` | Hide condition. E.g. `{ mode != 1 }` |
| `script_callback` | `str \| None` | `None` | Script run when the value changes (most kinds) or the button is pressed. |
| `script_callback_language` | `Literal['python', 'hscript']` | `'python'` | Language of script_callback: python / hscript. |

#### promote_parm

```python
promote_parm(path: str, inner: str, parm: str, name: str | None = None, label: str | None = None, folder: list[str] | None = None, link: bool = True, relock: bool = True)
```

Promote an inner node's parameter to the HDA interface and link it by expression.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | HDA instance node path (an instance is needed to reach inner nodes). |
| `inner` | `str` | required | Relative path of the inner node. E.g. brick_body |
| `parm` | `str` | required | Parameter to promote; use the tuple name for vectors. E.g. size |
| `name` | `str \| None` | `None` | New name on the interface; keeps the original if omitted. |
| `label` | `str \| None` | `None` | UI label, in English; keeps the original if omitted. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in. E.g. ["Controls"]; created if missing. |
| `link` | `bool` | `True` | If True, link the inner parameter by expression; if False, only promote. |
| `relock` | `bool` | `True` | If True, relock the instance after saving (only relevant with link=True); if False, leave it unlocked. |

#### remove_hda_parm

```python
remove_hda_parm(target: str, name: str)
```

Remove a parameter or folder from the HDA interface.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `name` | `str` | required | Internal name of the parameter/folder to remove; tuple name for vectors. |

#### reorder_hda_parms

```python
reorder_hda_parms(target: str, order: list[str])
```

Reorder the top-level entries of the HDA interface.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `order` | `list[str]` | required | All top-level entry names in the desired order. E.g. ["size", "controls"] |

#### edit_hda_parm

```python
edit_hda_parm(target: str, name: str, label: str | None = None, default: Any = None, min_value: float | None = None, max_value: float | None = None, disable_when: str | None = None, hide_when: str | None = None, help_text: str | None = None, script_callback: str | None = None, script_callback_language: Literal['python', 'hscript'] = 'python')
```

Edit an existing HDA interface parameter in place.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `name` | `str` | required | Internal name of the parameter to edit; a vector uses its tuple name (e.g. size, not t). |
| `label` | `str \| None` | `None` | New label, in English. |
| `default` | `Any` | `None` | New default. For vectors pass a list or one value to fill all components. For menus a token ("b") or 0-based index (1). |
| `min_value` | `float \| None` | `None` | New slider minimum; float/int only (truncated for int). |
| `max_value` | `float \| None` | `None` | New slider maximum; float/int only (truncated for int). |
| `disable_when` | `str \| None` | `None` | Disable condition. E.g. `{ usefile == 0 }` |
| `hide_when` | `str \| None` | `None` | Hide condition. E.g. `{ mode != 1 }` |
| `help_text` | `str \| None` | `None` | New tooltip, in English. |
| `script_callback` | `str \| None` | `None` | New callback script. |
| `script_callback_language` | `Literal['python', 'hscript']` | `'python'` | Language of script_callback: python / hscript. |

### `edit_loop`

Edit loop: unlock an HDA instance, edit its contents and bake them back into the definition.

#### collapse_to_subnet

```python
collapse_to_subnet(paths: list[str], name: str, comment: str)
```

Collapse several nodes into one subnet, as preparation for baking an HDA.

| Argument | Type | Default | Description |
|---|---|---|---|
| `paths` | `list[str]` | required | Paths of the nodes to collapse, all in the same parent network. |
| `name` | `str` | required | Name of the new subnet node, showing its role. |
| `comment` | `str` | required | What this subnet groups, in English. |

#### set_hda_editable

```python
set_hda_editable(path: str, editable: bool)
```

Unlock or relock the contents of an HDA instance.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | HDA instance node path. |
| `editable` | `bool` | required | True unlocks for editing. False resets to the definition and locks (unsaved edits are lost). |

#### save_hda_contents

```python
save_hda_contents(path: str, note: str, relock: bool = True)
```

Bake an unlocked instance's contents into the definition and save the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path of the unlocked HDA instance. |
| `note` | `str` | required | What was changed and why, in English. Result only. |
| `relock` | `bool` | `True` | If True, relock the instance after saving; if False, leave it unlocked for further edits. |

### `sections`

Read and write sections inside an HDA definition: callback scripts and help.

#### hda_sections

```python
hda_sections(target: str)
```

List the sections of an HDA definition with size, language and a content preview.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name (Sop/ns::brick_maker::1.0). |

#### get_hda_section

```python
get_hda_section(target: str, name: str)
```

Read the full contents of one section.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `name` | `str` | required | Section name. E.g. PythonModule |

#### set_hda_section

```python
set_hda_section(target: str, name: str, contents: str, language: Literal['python', 'hscript', 'text'] | None = None)
```

Write a section's contents and save the .hda file; created if missing.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `name` | `str` | required | Section name. E.g. PythonModule, OnCreated, Help (see list above). |
| `contents` | `str` | required | Contents to write. Write script comments in English. |
| `language` | `Literal['python', 'hscript', 'text'] \| None` | `None` | python / hscript / text (text = not a script). Defaults to text for Help, python otherwise. |

#### remove_hda_section

```python
remove_hda_section(target: str, name: str)
```

Remove a section and save the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `name` | `str` | required | Name of the section to remove. |

### `manage`

Install, uninstall and reload HDA libraries in the session and read what they contain.

#### install_hda

```python
install_hda(file_path: str)
```

Install an .hda library into this session and report what came in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda or .otl file path. |

#### uninstall_hda

```python
uninstall_hda(file_path: str, force: bool = False)
```

Remove an .hda library from this session; the file itself is kept.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda file path, or "Embedded". |
| `force` | `bool` | `False` | If True, uninstall even when instances exist. |

#### reload_hda

```python
reload_hda(file_path: str)
```

Re-read an .hda file from disk; scene instances update to the new definition.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda file path. |

#### list_installed_hdas

```python
list_installed_hdas(pattern: str | None = None, category: str | None = None, limit: int = 60)
```

List the HDA libraries installed in this session and the assets inside them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str \| None` | `None` | Glob pattern. E.g. "*brick*", "*/castle/*" |
| `category` | `str \| None` | `None` | Filter by node category. E.g. Sop, Object, Lop |
| `limit` | `int` | `60` | Maximum number of libraries to return. |

#### hda_info

```python
hda_info(target: str)
```

Read one HDA definition in detail: metadata, options, sections and instances.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name (Sop/ns::brick_maker::1.0). |

#### set_hda_options

```python
set_hda_options(target: str, preferred: bool | None = None, hidden: bool | None = None, tab_submenu: list[str] | None = None, min_inputs: int | None = None, max_inputs: int | None = None, label: str | None = None, icon: str | None = None)
```

Edit the metadata of an existing HDA definition (inputs, label, icon, Tab menu placement).

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name. |
| `preferred` | `bool \| None` | `None` | If True, prefer this definition among versions of the same name. |
| `hidden` | `bool \| None` | `None` | True hides it from the Tab menu; False shows it. |
| `tab_submenu` | `list[str] \| None` | `None` | Tab menu submenu path. E.g. ["Krafton", "Walls"]; an empty list puts it at top level. |
| `min_inputs` | `int \| None` | `None` | Minimum number of inputs. |
| `max_inputs` | `int \| None` | `None` | Maximum number of inputs. |
| `label` | `str \| None` | `None` | Name shown in the Tab menu and node header, in English (same slot as `create_hda`'s label). |
| `icon` | `str \| None` | `None` | Icon name. E.g. SOP_box |

### `vcs`

Expand an HDA into a Git-friendly directory and collapse it back.

#### expand_hda

```python
expand_hda(file_path: str, directory: str, uncompress_contents: bool = True)
```

Expand an .hda file into a directory in a Git-friendly shape.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda file to expand. |
| `directory` | `str` | required | Directory to expand into; created if missing. |
| `uncompress_contents` | `bool` | `True` | If True, save uncompressed first. |

#### collapse_hda

```python
collapse_hda(directory: str, file_path: str, install: bool = True)
```

Collapse an expanded directory back into an .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `directory` | `str` | required | Directory created by `expand_hda`. |
| `file_path` | `str` | required | .hda file to create; overwritten if it exists. |
| `install` | `bool` | `True` | If True, install into this session after collapsing. |

### `check`

Verify that a built HDA actually works by instantiating and cooking it.

#### validate_hda

```python
validate_hda(target: str, parms: dict[str, Any] | None = None, frame: float | None = None, inputs: list[str] | None = None, test_input: Literal['box', 'grid'] | None = None)
```

Instantiate and cook an HDA to check that it works; temporary nodes are deleted.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | HDA instance node path or node type name (Sop/ns::brick_maker::1.0). |
| `parms` | `dict[str, Any] \| None` | `None` | Parameters to set before cooking. E.g. {"size": 2.0} |
| `frame` | `float \| None` | `None` | Frame to validate at; the current frame if omitted. |
| `inputs` | `list[str] \| None` | `None` | Node paths to connect to the instance inputs, in index order. |
| `test_input` | `Literal['box', 'grid'] \| None` | `None` | Instant test geometry, "box" or "grid". Sop category only; do not combine with inputs. |
