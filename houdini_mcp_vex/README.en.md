# houdini_mcp_vex

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the English translation catalog and regenerate.
> For the full pack list and installation see the [repository README](../README.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_vex.json` |
| requires | `houdini_mcp` |
| Tools | 9 |
| Modules (`TOOL_MODULES`) | `validate`, `wrangle`, `reference`, `opencl` |

## Overview

```text
VEX tool pack.

Write VEX code, **compile it**, and diagnose it. The key point is that validation does not use
nodes. Houdini ships the VEX compiler as an executable at `$HFS/bin/vcc`, so you get diagnostics
with exact line and column numbers without touching the scene. OpenCL kernels have no such
standalone executable, so a node has to be cooked to diagnose them - diagnose_opencl is that
exception.

Other tool packs (including `houdini_mcp_base`) are not imported - `_common.py` carries the path
helpers it needs.

    _common    path helpers (vcc include paths, OpenCL kernelfile) - moved from houdini_mcp_base.paths,
               only as much as this pack uses (no tools)
    compiler   finds and calls vcc, parses diagnostics (no tools)
    snippet    translates wrangle @attribute syntax into plain VEX (no tools)
    helpdocs   pulls function summaries and argument names from the installed help zips (vex.zip,
               expressions.zip) - vcc gives only type signatures, without names or summaries (no tools)
    validate   validate_vex - validation without creating nodes (compares against an input when given)
    wrangle    create_wrangle, update_wrangle, list_wrangles, diagnose_wrangle
    channels   automatic spare parameters for ch()-family calls, attribute statistics (no tools)
    reference  list_vex_contexts, vex_function_info (looks up by name or by query - absorbed
               search_vex_functions in 2026-09), expression_function_info -
               reference for the VEX/HScript expression languages themselves
    opencl     diagnose_opencl - OpenCL SOP kernel diagnostics

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering. Modules without
tools are not listed - the tool modules import them.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`validate_vex`](#validate_vex) | `validate` | Compiles wrangle code to validate it. Creates no nodes and does not touch the scene. |  |
| [`create_wrangle`](#create_wrangle) | `wrangle` | Creates a wrangle node and puts VEX code in it. Compiles it first before putting it in. | ✓ |
| [`update_wrangle`](#update_wrangle) | `wrangle` | Replaces a wrangle's VEX code. Compiles it first before putting it in. | ✓ |
| [`list_wrangles`](#list_wrangles) | `wrangle` | Scans the wrangles in a range and their code. |  |
| [`diagnose_wrangle`](#diagnose_wrangle) | `wrangle` | Looks at one wrangle from three directions: compile errors, cook errors, attributes. |  |
| [`list_vex_contexts`](#list_vex_contexts) | `reference` | List of VEX contexts. Given one context, also returns its global variables. |  |
| [`vex_function_info`](#vex_function_info) | `reference` | Finds VEX functions. Use name if you know the name, query if you only know the purpose. |  |
| [`expression_function_info`](#expression_function_info) | `reference` | Finds HScript expression functions, the ones used in parameter expressions such as set_expression. |  |
| [`diagnose_opencl`](#diagnose_opencl) | `opencl` | Cooks an OpenCL SOP kernel and reads its compile errors and binding problems. |  |

## Details by module

### `validate`

Validate VEX without creating nodes.

#### validate_vex

```python
validate_vex(code: str, mode: Literal['snippet', 'source'] = MODE_SNIPPET, context: str = DEFAULT_CONTEXT, attrib_types: dict[str, VexType] | None = None, include_dirs: list[str] | None = None, input_path: str | None = None, run_over: ElementClass = 'point')
```

Compiles wrangle code to validate it. Creates no nodes and does not touch the scene.

| Argument | Type | Default | Description |
|---|---|---|---|
| `code` | `str` | required | Code to validate. A VEXpression or plain VEX source, depending on mode. |
| `mode` | `Literal['snippet', 'source']` | `MODE_SNIPPET` | "snippet" treats it as a VEXpression that goes into a wrangle (`@P.y += 1;`). "source" treats it as a plain VEX file that writes the context function itself. |
| `context` | `str` | `DEFAULT_CONTEXT` | VEX context. Wrangle snippets are all "cvex". Change to "surface" and so on only for shader source. See the list with list_vex_contexts. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Types of attributes written without a prefix, given directly. Example: {"myvec": "vector"}. If not given, inferred with the same rules as Houdini; unknown names are float. |
| `include_dirs` | `list[str] \| None` | `None` | Extra directories to search for `#include "..."`. |
| `input_path` | `str \| None` | `None` | Input node path to check the attributes the code reads against. Usually the wrangle's first input. Cooked if not cooked. If omitted, returns only the static analysis (bindings, channels) without checking. |
| `run_over` | `ElementClass` | `'point'` | With input_path, the elements the code runs over. "point", "prim", "vertex", "detail". Looked up here first, then in other classes. |

### `wrangle`

Create, change, find and diagnose wrangle nodes.

#### create_wrangle

```python
create_wrangle(parent: str, code: str, comment: str, node_type: str = 'attribwrangle', name: str | None = None, run_over: ElementClass = 'point', group: str | None = None, input_paths: list[str] | None = None, attrib_types: dict[str, VexType] | None = None, create_channel_parms: bool = True, channel_values: dict[str, Any] | None = None, display: bool = False)
```

Creates a wrangle node and puts VEX code in it. Compiles it first before putting it in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network path. Example: /obj/geo1 |
| `code` | `str` | required | Wrangle snippet. Use `@` syntax as is, like `@P.y += 1;`. |
| `comment` | `str` | required | What this wrangle does. Required. Stored in the scene file, so write it in English. Example: "Push points up by noise" |
| `node_type` | `str` | `'attribwrangle'` | Node type to create. attribwrangle, pointwrangle, volumewrangle, deformationwrangle, popwrangle, geometrywrangle, channelwrangle and so on. |
| `name` | `str \| None` | `None` | Node name, showing its role, in English. Houdini picks one if omitted. |
| `run_over` | `ElementClass` | `'point'` | Elements it runs over. "point", "prim", "vertex", "detail". Applies only to nodes with a class parameter. |
| `group` | `str \| None` | `None` | Group name to process. All if omitted. |
| `input_paths` | `list[str] \| None` | `None` | Node paths to wire as inputs, to inputs 0, 1, 2, 3 in order (at most 4; if the node type takes fewer, wiring errors). Inputs after the first are read in code like `@opinput1_P`. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Types of attributes written without a prefix. Example: {"myvec": "vector"} |
| `create_channel_parms` | `bool` | `True` | Creates a spare parameter of the matching type for every `ch()`/`chf()`/`chv()`/`chi()`/`chs()`/ `chramp()` call in the code. On by default - otherwise ch() silently reads 0 until the parameter exists. Paths pointing at other nodes, like `ch("../other/amp")`, are not created here - they are reported separately in channel_parms.external_refs. If the same name is read by differently shaped functions, like chf("k") and chv("k"), it is not created and is reported in channel_parms.conflicts. |
| `channel_values` | `dict[str, Any] \| None` | `None` | Initial values for the created (or existing) channel parameters. Example: {"scale": 0.5}. Missing names are skipped and reported in skipped_values; mismatched types (e.g. a string for a vector parameter) are reported in invalid_values without raising. |
| `display` | `bool` | `False` | True moves the display/render flags to this node (SOP only). Default False - the node you are looking at stays displayed. |

#### update_wrangle

```python
update_wrangle(path: str, code: str, comment: str | None = None, attrib_types: dict[str, VexType] | None = None, create_channel_parms: bool = True, channel_values: dict[str, Any] | None = None)
```

Replaces a wrangle's VEX code. Compiles it first before putting it in.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Wrangle node path. |
| `code` | `str` | required | New snippet. |
| `comment` | `str \| None` | `None` | Also changes the comment. Update it if what the node does has changed. Stored in the scene, so write it in English. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Types of attributes written without a prefix. |
| `create_channel_parms` | `bool` | `True` | Creates spare parameters for every ch()-family call in the new code. On by default. Same as the argument of the same name on create_wrangle. |
| `channel_values` | `dict[str, Any] \| None` | `None` | Values to set on channel parameters. Example: {"scale": 0.5}. Mismatched types are reported in invalid_values without raising. |

#### list_wrangles

```python
list_wrangles(root: str = '/obj', depth: int = 3, contains: str | None = None)
```

Scans the wrangles in a range and their code.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/obj'` | Path to start scanning from. |
| `depth` | `int` | `3` | How many levels of subnetworks to follow. |
| `contains` | `str \| None` | `None` | Only those whose code contains this string. Example: "@Cd" |

#### diagnose_wrangle

```python
diagnose_wrangle(path: str, cook: bool = True)
```

Looks at one wrangle from three directions: compile errors, cook errors, attributes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Wrangle node path. |
| `cook` | `bool` | `True` | Whether to cook the node to also see real errors and statistics of the attributes it writes. Set False if heavy. |

### `reference`

Reference for the VEX language itself - contexts, globals, function signatures.

#### list_vex_contexts

```python
list_vex_contexts(context: str | None = None)
```

List of VEX contexts. Given one context, also returns its global variables.

| Argument | Type | Default | Description |
|---|---|---|---|
| `context` | `str \| None` | `None` | Context whose global variables to show. Examples: sop, cvex, surface. If omitted, only the list. |

#### vex_function_info

```python
vex_function_info(name: str | None = None, query: str | None = None, context: str | None = None, offset: int = 0)
```

Finds VEX functions. Use name if you know the name, query if you only know the purpose.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Function name. Part of it is enough. Give it instead of query. Examples: "noise", "pcopen", "prim" |
| `query` | `str \| None` | `None` | For searching by purpose. Give it instead of name. English words match best - the help is in English. Examples: "point cloud", "ray intersect", "curl noise". |
| `context` | `str \| None` | `None` | For a name lookup, which context to check availability in - "cvex" if omitted (all wrangle snippets are cvex). Change to "surface" and so on only for shader source. For a query search, keeps only functions actually usable in that context - searches all contexts if omitted (wrangles are all cvex, so it can usually be omitted). |
| `offset` | `int` | `0` | Start position to continue from when a query search has many results. |

#### expression_function_info

```python
expression_function_info(name: str | None = None, query: str | None = None, offset: int = 0)
```

Finds HScript expression functions, the ones used in parameter expressions such as set_expression.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Exact (or partial) function name. Examples: "ch", "centroid", "clamp". |
| `query` | `str \| None` | `None` | For searching by purpose, instead of name. Examples: "distance", "random". |
| `offset` | `int` | `0` | When searching with query, start position for seeing more when there are many results. |

### `opencl`

Reads compile and binding problems of OpenCL SOP kernels.

#### diagnose_opencl

```python
diagnose_opencl(path: str, input_path: str | None = None)
```

Cooks an OpenCL SOP kernel and reads its compile errors and binding problems.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OpenCL SOP node path. |
| `input_path` | `str \| None` | `None` | Input node path to check the bound attributes against. Usually the node at the kernel's matching `input=` index. If omitted, returns only the pragma list without checking. |
