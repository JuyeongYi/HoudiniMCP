# houdini_mcp_vex

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_vex.json` |
| requires | `houdini_mcp` |
| Tools | 9 |
| Modules (`TOOL_MODULES`) | `validate`, `wrangle`, `reference`, `opencl` |

## Overview

VEX tools: write wrangles, compile-check VEX without nodes (vcc), look up VEX functions, diagnose OpenCL kernels.

## Skills

Served to clients over MCP (Skills extension). They teach when and how to use the tools.

| Skill | Description |
|---|---|
| [`vex-wrangle-authoring`](python3.13libs/houdini_mcp_vex/skills/vex-wrangle-authoring/SKILL.md) | Write, compile-check and debug VEX wrangle code and OpenCL SOP kernels with the vex package tools (vex_function_info, expression_function_info, validate_vex, create_wrangle, update_wrangle, diagnose_wrangle, diagnose_opencl). Use whenever you write VEX or VEXpression code for Houdini, when a wrangle or OpenCL SOP errors, or when iterative point operations (relaxation, smoothing) are needed. |

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`validate_vex`](#validate_vex) | `validate` | Compile-check wrangle code with vcc. Creates no nodes and leaves the scene untouched. |  |
| [`create_wrangle`](#create_wrangle) | `wrangle` | Create a wrangle node with VEX code, compile-checking the code first. | ✓ |
| [`update_wrangle`](#update_wrangle) | `wrangle` | Replace the VEX code of a wrangle, compile-checking the new code first. | ✓ |
| [`list_wrangles`](#list_wrangles) | `wrangle` | Scan wrangles under a root and preview their code. |  |
| [`diagnose_wrangle`](#diagnose_wrangle) | `wrangle` | Diagnose one wrangle from three angles: compile errors, cook errors and attributes. |  |
| [`list_vex_contexts`](#list_vex_contexts) | `reference` | List VEX contexts; with one context, also list its global variables. |  |
| [`vex_function_info`](#vex_function_info) | `reference` | Look up VEX functions by name or by purpose. Check signatures before writing code. |  |
| [`expression_function_info`](#expression_function_info) | `reference` | Look up HScript expression functions, as used in parameter expressions (e.g. set_expression). |  |
| [`diagnose_opencl`](#diagnose_opencl) | `opencl` | Cook an OpenCL SOP and report kernel compile errors and binding problems. |  |

## Details by module

### `validate`

Validate VEX without creating nodes (compile with vcc, optionally cross-check attributes).

#### validate_vex

```python
validate_vex(code: str, mode: Literal['snippet', 'source'] = MODE_SNIPPET, context: str = DEFAULT_CONTEXT, attrib_types: dict[str, VexType] | None = None, include_dirs: list[str] | None = None, input_path: str | None = None, run_over: ElementClass = 'point')
```

Compile-check wrangle code with vcc. Creates no nodes and leaves the scene untouched.

| Argument | Type | Default | Description |
|---|---|---|---|
| `code` | `str` | required | Code to check: a VEXpression or plain VEX source, per mode. |
| `mode` | `Literal['snippet', 'source']` | `MODE_SNIPPET` | "snippet" treats it as a wrangle VEXpression (`@P.y += 1;`). "source" treats it as a plain VEX file with its own context function. |
| `context` | `str` | `DEFAULT_CONTEXT` | VEX context. Wrangle snippets are all "cvex"; change to "surface" etc. only for shader source. See list_vex_contexts. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Explicit types for unprefixed attributes, e.g. {"myvec": "vector"}. Otherwise inferred with Houdini's rules; unknown names are treated as float. |
| `include_dirs` | `list[str] \| None` | `None` | Extra directories to search for `#include "..."`. |
| `input_path` | `str \| None` | `None` | Input node path to check read attributes against, usually the wrangle's first input. Cooked if not yet cooked. Omit to get only the static analysis (bindings, channels). |
| `run_over` | `ElementClass` | `'point'` | With input_path: the element class the code runs over: "point", "prim", "vertex" or "detail". Searched first, then the other classes. |

### `wrangle`

Create, update, list and diagnose wrangle nodes (VEX is compile-checked before it enters the scene).

#### create_wrangle

```python
create_wrangle(parent: str, code: str, comment: str, node_type: str = 'attribwrangle', name: str | None = None, run_over: ElementClass = 'point', group: str | None = None, input_paths: list[str] | None = None, attrib_types: dict[str, VexType] | None = None, create_channel_parms: bool = True, channel_values: dict[str, Any] | None = None, display: bool = False)
```

Create a wrangle node with VEX code, compile-checking the code first.

| Argument | Type | Default | Description |
|---|---|---|---|
| `parent` | `str` | required | Parent network path, e.g. /obj/geo1. |
| `code` | `str` | required | Wrangle snippet, using `@` syntax as is: `@P.y += 1;`. |
| `comment` | `str` | required | What this wrangle does. Required. Stored in the scene, so write it in English, e.g. "Push points up by noise". |
| `node_type` | `str` | `'attribwrangle'` | Node type to create: attribwrangle, pointwrangle, volumewrangle, deformationwrangle, popwrangle, geometrywrangle, channelwrangle, etc. |
| `name` | `str \| None` | `None` | Node name, in English, revealing the role. Houdini picks one if omitted. |
| `run_over` | `ElementClass` | `'point'` | Element class it runs over: "point", "prim", "vertex" or "detail". Applies only to nodes with a class parameter. |
| `group` | `str \| None` | `None` | Group to process. Omit for all. |
| `input_paths` | `list[str] \| None` | `None` | Node paths to connect as inputs 0, 1, 2, 3 in order (max 4; connecting fails if the node type accepts fewer). Read inputs after the first in code as `@opinput1_P`. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Types for attributes written without a prefix, e.g. {"myvec": "vector"}. |
| `create_channel_parms` | `bool` | `True` | Create a spare parameter of the matching type for each `ch()`/`chf()`/`chv()`/`chi()`/`chs()`/`chramp()` call, the way the button next to the snippet does: in the "Generated Channel Parameters" folder above the code (`vector(chramp(...))` makes a color ramp), and the code is set again so the node picks the new parameters up. Default True; without it ch() silently reads 0 until the parameter exists. Paths to other nodes like `ch("../other/amp")` are not created; they are reported in channel_parms.external_refs. A name read by functions of different shapes (chf("k") and chv("k")) is not created and is reported in channel_parms.conflicts. |
| `channel_values` | `dict[str, Any] \| None` | `None` | Initial values for the created (or existing) channel parameters, e.g. {"scale": 0.5}. Unknown names go to skipped_values; wrongly typed values (e.g. a string for a vector parm) go to invalid_values without raising. |
| `display` | `bool` | `False` | True moves the display and render flags to this node (SOP only). Default False leaves the currently displayed node alone. |

#### update_wrangle

```python
update_wrangle(path: str, code: str, comment: str | None = None, attrib_types: dict[str, VexType] | None = None, create_channel_parms: bool = True, channel_values: dict[str, Any] | None = None)
```

Replace the VEX code of a wrangle, compile-checking the new code first.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Wrangle node path. |
| `code` | `str` | required | New snippet. |
| `comment` | `str \| None` | `None` | Also replace the comment; update it when what the node does has changed. Stored in the scene, so write it in English. |
| `attrib_types` | `dict[str, VexType] \| None` | `None` | Types for attributes written without a prefix. |
| `create_channel_parms` | `bool` | `True` | Create spare parameters for each ch()-family call in the new code. Default True. Same as in create_wrangle. |
| `channel_values` | `dict[str, Any] \| None` | `None` | Values to set on channel parameters, e.g. {"scale": 0.5}. Wrongly typed values go to invalid_values without raising. |

#### list_wrangles

```python
list_wrangles(root: str = '/obj', depth: int = 3, contains: str | None = None)
```

Scan wrangles under a root and preview their code.

| Argument | Type | Default | Description |
|---|---|---|---|
| `root` | `str` | `'/obj'` | Path to start scanning from. |
| `depth` | `int` | `3` | How many levels of subnetworks to descend into. |
| `contains` | `str \| None` | `None` | Keep only wrangles whose code contains this string, e.g. "@Cd". |

#### diagnose_wrangle

```python
diagnose_wrangle(path: str, cook: bool = True)
```

Diagnose one wrangle from three angles: compile errors, cook errors and attributes.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Wrangle node path. |
| `cook` | `bool` | `True` | Also cook the node to see real errors and statistics of written attributes. Set False if cooking is heavy. |

### `reference`

VEX/HScript language reference: contexts, globals, function signatures and docs.

#### list_vex_contexts

```python
list_vex_contexts(context: str | None = None)
```

List VEX contexts; with one context, also list its global variables.

| Argument | Type | Default | Description |
|---|---|---|---|
| `context` | `str \| None` | `None` | Context whose globals to list, e.g. sop, cvex, surface. Omit to list contexts only. |

#### vex_function_info

```python
vex_function_info(name: str | None = None, query: str | None = None, context: str | None = None, offset: int = 0)
```

Look up VEX functions by name or by purpose. Check signatures before writing code.

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Function name; partial is fine. Use instead of query. E.g. "noise", "pcopen", "prim". |
| `query` | `str \| None` | `None` | Search by purpose. Use instead of name. English words match best because the help is in English. E.g. "point cloud", "ray intersect", "curl noise". |
| `context` | `str \| None` | `None` | With name: the context to check availability in; default "cvex" (all wrangle snippets); change to "surface" etc. only for shader source. With query: keeps only functions usable in that context; default searches all contexts (usually leave it unset for wrangles). |
| `offset` | `int` | `0` | Start position to continue a query with many results. |

#### expression_function_info

```python
expression_function_info(name: str | None = None, query: str | None = None, offset: int = 0)
```

Look up HScript expression functions, as used in parameter expressions (e.g. set_expression).

| Argument | Type | Default | Description |
|---|---|---|---|
| `name` | `str \| None` | `None` | Exact or partial function name, e.g. "ch", "centroid", "clamp". |
| `query` | `str \| None` | `None` | Search by purpose. Use instead of name, e.g. "distance", "random". |
| `offset` | `int` | `0` | Start position to continue a query with many results. |

### `opencl`

Diagnose OpenCL SOP kernels: compile errors and binding problems.

#### diagnose_opencl

```python
diagnose_opencl(path: str, input_path: str | None = None)
```

Cook an OpenCL SOP and report kernel compile errors and binding problems.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | OpenCL SOP node path. |
| `input_path` | `str \| None` | `None` | Input node path to check bound attributes against, usually the node feeding the kernel's `input=` index. Omit to list pragmas without checking. |
