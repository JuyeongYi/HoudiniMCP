# houdini_mcp_hda

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_hda.json` |
| requires | `houdini_mcp` |
| Tools | 24 |
| Modules (`TOOL_MODULES`) | `create`, `interface`, `edit_loop`, `sections`, `manage`, `vcs`, `check` |

## Overview

```text
HDA authoring and management tool pack — bakes subnets into digital assets, builds interfaces,
installs them and keeps them under version control.

    create      subnet → HDA, copying definitions
    interface   parameter interface of an HDA **definition** — add, promote, edit, remove, reorder
    edit_loop   content editing loop — collapse into a subnet, unlock, bake back into the definition
    sections    sections inside a definition — callback scripts such as PythonModule, OnCreated
    manage      install, uninstall, reload, query, Tab menu / input count options
    vcs         expand into a Git-friendly directory and collapse back
    check       verifies by actually placing and cooking an instance (including input wiring)

The boundary with parmedit in `houdini_mcp_base` differs. That module adds spare parameters to
**one node instance** (they stay on that node only). This pack changes the interface of the
**HDA definition** (every instance of the type changes along with it, and it is saved to the
.hda file).

Parameter templates are built by this pack's `parmtemplate` helper (copied from base - packs do
not import each other). DialogScript strings are not assembled by hand.

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`create_hda`](#create_hda) | `create` | Bakes a subnet into a digital asset (HDA). | ✓ |
| [`save_as_hda`](#save_as_hda) | `create` | Copies an existing HDA definition into another .hda file. The name can be changed too. | ✓ |
| [`hda_interface`](#hda_interface) | `interface` | Reads an HDA definition's parameter interface, expanded down to folders. |  |
| [`add_hda_parm`](#add_hda_parm) | `interface` | Adds a new parameter to an HDA definition's interface and saves it to the .hda file. | ✓ |
| [`promote_parm`](#promote_parm) | `interface` | Promotes an inner node's parameter to the HDA interface and links it with an expression. | ✓ |
| [`remove_hda_parm`](#remove_hda_parm) | `interface` | Removes a parameter or folder from the HDA interface. | ✓ |
| [`reorder_hda_parms`](#reorder_hda_parms) | `interface` | Reorders the top-level entries of the HDA interface. | ✓ |
| [`edit_hda_parm`](#edit_hda_parm) | `interface` | Edits an existing HDA interface parameter in place. | ✓ |
| [`collapse_to_subnet`](#collapse_to_subnet) | `edit_loop` | Collapses several nodes into one subnet. The preparation step before baking an HDA. | ✓ |
| [`set_hda_editable`](#set_hda_editable) | `edit_loop` | Unlocks an HDA instance's contents or reverts them. | ✓ |
| [`save_hda_contents`](#save_hda_contents) | `edit_loop` | Bakes an unlocked instance's contents into the definition and saves the .hda file. | ✓ |
| [`hda_sections`](#hda_sections) | `sections` | Lists the sections inside an HDA definition, with size, language and the start of the contents. |  |
| [`get_hda_section`](#get_hda_section) | `sections` | Reads the whole contents of one section. |  |
| [`set_hda_section`](#set_hda_section) | `sections` | Writes a section's contents and saves them to the .hda file. Created if missing. | ✓ |
| [`remove_hda_section`](#remove_hda_section) | `sections` | Deletes a section and saves the .hda file. | ✓ |
| [`install_hda`](#install_hda) | `manage` | Installs an .hda library into this session. Returns what comes in with it. | ✓ |
| [`uninstall_hda`](#uninstall_hda) | `manage` | Removes an .hda library from this session. The file is left alone. | ✓ |
| [`reload_hda`](#reload_hda) | `manage` | Rereads an .hda file from disk. Instances in the scene update to the new definition. | ✓ |
| [`list_installed_hdas`](#list_installed_hdas) | `manage` | Lists the HDA libraries installed in this session and the assets in them. |  |
| [`hda_info`](#hda_info) | `manage` | Reads one HDA definition in detail — metadata, options, sections and instances. |  |
| [`set_hda_options`](#set_hda_options) | `manage` | Edits the metadata of an existing HDA definition. `create_hda` only set these at bake time. | ✓ |
| [`expand_hda`](#expand_hda) | `vcs` | Expands an .hda file into a directory, in a shape that can go into Git. | ✓ |
| [`collapse_hda`](#collapse_hda) | `vcs` | Collapses an expanded directory back into an .hda file. | ✓ |
| [`validate_hda`](#validate_hda) | `check` | Actually instantiates and cooks an HDA to confirm it works. Temporary nodes are deleted. | ✓ |

## Details by module

### `create`

Bake subnets into digital assets and move definitions to other files.

#### create_hda

```python
create_hda(path: str, name: str, hda_file: str, comment: str, namespace: str | None = None, version: str | None = None, label: str | None = None, icon: str | None = None, min_inputs: int = 0, max_inputs: int = 0)
```

Bakes a subnet into a digital asset (HDA).

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the subnet node to bake. Example: /obj/castle/wall_builder |
| `name` | `str` | required | Core name of the node type. Do not include `::`. Example: brick_maker |
| `hda_file` | `str` | required | Path of the .hda file to save to. Created if missing. |
| `comment` | `str` | required | What this asset does, in English. Put on both the node and the definition. |
| `namespace` | `str \| None` | `None` | Namespace of the type name. Example: krafton |
| `version` | `str \| None` | `None` | Version of the type name. Example: "1.0" |
| `label` | `str \| None` | `None` | Name shown in the Tab menu, in English. Houdini picks one if omitted. |
| `icon` | `str \| None` | `None` | Icon name. Example: SOP_box |
| `min_inputs` | `int` | `0` | Minimum number of inputs. |
| `max_inputs` | `int` | `0` | Maximum number of inputs. 0 means no inputs. |

#### save_as_hda

```python
save_as_hda(target: str, hda_file: str, name: str | None = None, namespace: str | None = None, version: str | None = None, label: str | None = None, install: bool = True)
```

Copies an existing HDA definition into another .hda file. The name can be changed too.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | The source. An HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |
| `hda_file` | `str` | required | Path of the .hda file to copy into. Created if missing. |
| `name` | `str \| None` | `None` | New core name. Keeps the original if omitted. |
| `namespace` | `str \| None` | `None` | New namespace. Keeps the original if omitted. |
| `version` | `str \| None` | `None` | New version. Keeps the original if omitted. |
| `label` | `str \| None` | `None` | Tab menu name, in English. |
| `install` | `bool` | `True` | If True, installs that file into this session after copying. |

### `interface`

Build the parameter interface of an HDA **definition**.

#### hda_interface

```python
hda_interface(target: str)
```

Reads an HDA definition's parameter interface, expanded down to folders.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |

#### add_hda_parm

```python
add_hda_parm(target: str, kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator'], name: str, label: str, size: int = 1, default: Any = None, min_value: float | None = None, max_value: float | None = None, menu_items: list[str] | None = None, menu_labels: list[str] | None = None, string_type: Literal['regular', 'file', 'node', 'node_list'] = 'regular', help_text: str | None = None, folder: list[str] | None = None, disable_when: str | None = None, hide_when: str | None = None, script_callback: str | None = None, script_callback_language: Literal['python', 'hscript'] = 'python')
```

Adds a new parameter to an HDA definition's interface and saves it to the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `kind` | `Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']` | required | float / int / string / toggle / menu / button / ramp_float / ramp_color / separator. |
| `name` | `str` | required | Internal name, used by expressions and set_parms. Example: wall_height |
| `label` | `str` | required | Name shown in the UI, in English. Example: "Wall Height" |
| `size` | `int` | `1` | Number of components. Only meaningful for float/int/string. |
| `default` | `Any` | `None` | Default value. For vectors, give a list or one value to fill all components. For menu, a token ("b") or a zero-based index (1). |
| `min_value` | `float \| None` | `None` | Slider minimum. |
| `max_value` | `float \| None` | `None` | Slider maximum. |
| `menu_items` | `list[str] \| None` | `None` | Values to choose from, for the menu kind. |
| `menu_labels` | `list[str] \| None` | `None` | Display names of those values. |
| `string_type` | `Literal['regular', 'file', 'node', 'node_list']` | `'regular'` | For the string kind: regular / file / node / node_list. |
| `help_text` | `str \| None` | `None` | Parameter tooltip, in English. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in. Example: ["Controls"]. Created if missing. |
| `disable_when` | `str \| None` | `None` | Disable condition. Example: `{ usefile == 0 }` |
| `hide_when` | `str \| None` | `None` | Hide condition. Example: `{ mode != 1 }` |
| `script_callback` | `str \| None` | `None` | Script to run when the value changes (most kinds) or when pressed (button). |
| `script_callback_language` | `Literal['python', 'hscript']` | `'python'` | Language of script_callback. python / hscript. |

#### promote_parm

```python
promote_parm(path: str, inner: str, parm: str, name: str | None = None, label: str | None = None, folder: list[str] | None = None, link: bool = True, relock: bool = True)
```

Promotes an inner node's parameter to the HDA interface and links it with an expression.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | HDA instance node path. An instance is needed to reach the inner nodes. |
| `inner` | `str` | required | Relative path of the inner node. Example: brick_body |
| `parm` | `str` | required | Name of the parameter to promote. Vectors by tuple name. Example: size |
| `name` | `str \| None` | `None` | New name to use on the interface. Keeps the original if omitted. |
| `label` | `str \| None` | `None` | Name shown in the UI, in English. Keeps the original label if omitted. |
| `folder` | `list[str] \| None` | `None` | Folder path to put it in. Example: ["Controls"]. Created if missing. |
| `link` | `bool` | `True` | If True, links the inner parameter with an expression. If False, only promotes it. |
| `relock` | `bool` | `True` | If True, locks the instance after saving (only meaningful with link=True). If False, leaves it unlocked so you can keep editing. |

#### remove_hda_parm

```python
remove_hda_parm(target: str, name: str)
```

Removes a parameter or folder from the HDA interface.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `name` | `str` | required | Internal name of the parameter/folder to remove. Vectors by tuple name. |

#### reorder_hda_parms

```python
reorder_hda_parms(target: str, order: list[str])
```

Reorders the top-level entries of the HDA interface.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `order` | `list[str]` | required | Top-level entry names in the desired order. Example: ["size", "controls"] |

#### edit_hda_parm

```python
edit_hda_parm(target: str, name: str, label: str | None = None, default: Any = None, min_value: float | None = None, max_value: float | None = None, disable_when: str | None = None, hide_when: str | None = None, help_text: str | None = None, script_callback: str | None = None, script_callback_language: Literal['python', 'hscript'] = 'python')
```

Edits an existing HDA interface parameter in place.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `name` | `str` | required | Internal name of the parameter to edit. Vectors by tuple name (e.g. size; t does not work). |
| `label` | `str \| None` | `None` | New label, in English. Unchanged if omitted. |
| `default` | `Any` | `None` | New default. For vectors, give a list or one value to fill all components. For menu, a token ("b") or a zero-based index (1). Unchanged if omitted. |
| `min_value` | `float \| None` | `None` | New slider minimum. Only float/int. Truncated to an integer for int parameters. |
| `max_value` | `float \| None` | `None` | New slider maximum. Only float/int. Truncated to an integer for int parameters. |
| `disable_when` | `str \| None` | `None` | Disable condition. Example: `{ usefile == 0 }` |
| `hide_when` | `str \| None` | `None` | Hide condition. Example: `{ mode != 1 }` |
| `help_text` | `str \| None` | `None` | New tooltip, in English. |
| `script_callback` | `str \| None` | `None` | New callback script. |
| `script_callback_language` | `Literal['python', 'hscript']` | `'python'` | Language of script_callback. python / hscript. |

### `edit_loop`

The editing loop that unlocks an HDA instance to change its contents and bakes them back into the definition.

#### collapse_to_subnet

```python
collapse_to_subnet(paths: list[str], name: str, comment: str)
```

Collapses several nodes into one subnet. The preparation step before baking an HDA.

| Argument | Type | Default | Description |
|---|---|---|---|
| `paths` | `list[str]` | required | Paths of the nodes to collapse. They must be in the same parent network. |
| `name` | `str` | required | New subnet node name, showing its role. |
| `comment` | `str` | required | What this subnet groups, in English. |

#### set_hda_editable

```python
set_hda_editable(path: str, editable: bool)
```

Unlocks an HDA instance's contents or reverts them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | HDA instance node path. |
| `editable` | `bool` | required | True allows editing (unlocks). False reverts to the definition and locks (unsaved edits are lost). |

#### save_hda_contents

```python
save_hda_contents(path: str, note: str, relock: bool = True)
```

Bakes an unlocked instance's contents into the definition and saves the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Node path of the unlocked HDA instance. |
| `note` | `str` | required | What was changed this time and why, in English. The definition comment is left alone; this goes only into the result. |
| `relock` | `bool` | `True` | If True, relocks the instance after saving. If False, leaves it unlocked for further editing. |

### `sections`

Sections inside an HDA definition — read and write callback scripts and help.

#### hda_sections

```python
hda_sections(target: str)
```

Lists the sections inside an HDA definition, with size, language and the start of the contents.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |

#### get_hda_section

```python
get_hda_section(target: str, name: str)
```

Reads the whole contents of one section.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `name` | `str` | required | Section name. Example: PythonModule |

#### set_hda_section

```python
set_hda_section(target: str, name: str, contents: str, language: Literal['python', 'hscript', 'text'] | None = None)
```

Writes a section's contents and saves them to the .hda file. Created if missing.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `name` | `str` | required | Section name. Examples: PythonModule, OnCreated, Help. Known names are in the list above. |
| `contents` | `str` | required | Contents to write. For scripts, write comments in English. |
| `language` | `Literal['python', 'hscript', 'text'] \| None` | `None` | python / hscript / text. text is for sections that are not scripts. If omitted, Help is text and everything else is python. |

#### remove_hda_section

```python
remove_hda_section(target: str, name: str)
```

Deletes a section and saves the .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `name` | `str` | required | Name of the section to delete. |

### `manage`

Install, uninstall and reload HDA libraries in the session, and read what they contain.

#### install_hda

```python
install_hda(file_path: str)
```

Installs an .hda library into this session. Returns what comes in with it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda or .otl file path. |

#### uninstall_hda

```python
uninstall_hda(file_path: str, force: bool = False)
```

Removes an .hda library from this session. The file is left alone.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda file path, or "Embedded". |
| `force` | `bool` | `False` | If True, uninstalls even when instances exist. |

#### reload_hda

```python
reload_hda(file_path: str)
```

Rereads an .hda file from disk. Instances in the scene update to the new definition.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | .hda file path. |

#### list_installed_hdas

```python
list_installed_hdas(pattern: str | None = None, category: str | None = None, limit: int = 60)
```

Lists the HDA libraries installed in this session and the assets in them.

| Argument | Type | Default | Description |
|---|---|---|---|
| `pattern` | `str \| None` | `None` | Glob pattern. Examples: "*brick*", "*/castle/*" |
| `category` | `str \| None` | `None` | Filters by node category. Examples: Sop, Object, Lop |
| `limit` | `int` | `60` | Maximum number of libraries to return. |

#### hda_info

```python
hda_info(target: str)
```

Reads one HDA definition in detail — metadata, options, sections and instances.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |

#### set_hda_options

```python
set_hda_options(target: str, preferred: bool | None = None, hidden: bool | None = None, tab_submenu: list[str] | None = None, min_inputs: int | None = None, max_inputs: int | None = None, label: str | None = None, icon: str | None = None)
```

Edits the metadata of an existing HDA definition. `create_hda` only set these at bake time.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name. |
| `preferred` | `bool \| None` | `None` | If True, this definition is the default among several versions of the same name. |
| `hidden` | `bool \| None` | `None` | If True, hides it from the Tab menu. False makes it visible. |
| `tab_submenu` | `list[str] \| None` | `None` | Tab menu subpath. Example: ["Krafton", "Walls"]. An empty list puts it at the top level. |
| `min_inputs` | `int \| None` | `None` | Minimum number of inputs. |
| `max_inputs` | `int \| None` | `None` | Maximum number of inputs. |
| `label` | `str \| None` | `None` | Name shown in the Tab menu and node header, in English. The same slot (`setDescription`) as create_hda's label. |
| `icon` | `str \| None` | `None` | Icon name. Example: SOP_box |

### `vcs`

Expand HDAs into directories Git can handle, and collapse them back.

#### expand_hda

```python
expand_hda(file_path: str, directory: str, uncompress_contents: bool = True)
```

Expands an .hda file into a directory, in a shape that can go into Git.

| Argument | Type | Default | Description |
|---|---|---|---|
| `file_path` | `str` | required | Path of the .hda file to expand. |
| `directory` | `str` | required | Directory to expand into. Created if missing. |
| `uncompress_contents` | `bool` | `True` | If True, uncompresses and saves first. |

#### collapse_hda

```python
collapse_hda(directory: str, file_path: str, install: bool = True)
```

Collapses an expanded directory back into an .hda file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `directory` | `str` | required | The directory `expand_hda` created. |
| `file_path` | `str` | required | Path of the .hda file to create. Overwritten if it exists. |
| `install` | `bool` | `True` | If True, installs it into this session after collapsing. |

### `check`

Confirm that an HDA actually works.

#### validate_hda

```python
validate_hda(target: str, parms: dict[str, Any] | None = None, frame: float | None = None, inputs: list[str] | None = None, test_input: Literal['box', 'grid'] | None = None)
```

Actually instantiates and cooks an HDA to confirm it works. Temporary nodes are deleted.

| Argument | Type | Default | Description |
|---|---|---|---|
| `target` | `str` | required | An HDA instance node path or a node type name (Sop/ns::brick_maker::1.0). |
| `parms` | `dict[str, Any] \| None` | `None` | Parameters to try before cooking. Example: {"size": 2.0} |
| `frame` | `float \| None` | `None` | Frame to validate. Defaults to the current frame. |
| `inputs` | `list[str] \| None` | `None` | Node paths of the inputs to wire into the instance, in index order. For Sop, nodes from other networks are pulled in with a temporary object_merge. |
| `test_input` | `Literal['box', 'grid'] \| None` | `None` | Ad-hoc test geometry. box / grid. Only for the Sop category. Must not be given together with inputs — pick one. |
