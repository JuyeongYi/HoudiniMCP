# houdini_mcp_hair

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_hair.json` |
| requires | `houdini_mcp` |
| Tools | 3 |
| Modules (`TOOL_MODULES`) | `cards`, `groom`, `strands` |

## Overview

```text
General-purpose hair and groom inspection pack - strand statistics, groom chain wiring checks, card fit.

Only general groom tools that do not depend on context live here. A specific paper's pipeline is
not frozen into per-step tools — the hair card extraction pipeline (Zheng et al., ACM TOG 44(6),
2025, arXiv:2505.18805) is baked into an HDA, and this pack checks its results numerically.
The `ocl/*.cl` kernels at the pack root are the sources that HDA will use.

TOOL_MODULES lists module names only. register_pack loads each one in isolation, so one broken
module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`card_fit_report`](#card_fit_report) | `cards` | Measures how well a hair card mesh covers the original strands (distance statistics, coverage). |  |
| [`groom_chain_info`](#groom_chain_info) | `groom` | Checks the wiring of the Guides/Skin/Skin VDB streams in a groom chain and reports where it is violated. |  |
| [`strand_stats`](#strand_stats) | `strands` | Summarizes guide and hair curves: count, length distribution, point counts, width range, root spread, outliers. |  |

## Details by module

### `cards`

Measures how well hair cards cover the original strands.

#### card_fit_report

```python
card_fit_report(cards_path: str, strands_path: str, tolerance: float | None = None, card_attrib: str | None = None, skin_path: str | None = None)
```

Measures how well a hair card mesh covers the original strands (distance statistics, coverage).

| Argument | Type | Default | Description |
|---|---|---|---|
| `cards_path` | `str` | required | SOP path that outputs the card polygon mesh. Example: /obj/haircard/cards_out |
| `strands_path` | `str` | required | SOP path that outputs the original strands (curves). |
| `tolerance` | `float \| None` | `None` | Within this distance counts as covered (scene units). If omitted, 1% of the strand bbox diagonal. |
| `card_attrib` | `str \| None` | `None` | Int prim attribute holding the card number. If omitted, each connected polygon piece counts as one card. |
| `skin_path` | `str \| None` | `None` | SOP path of the head (skin) mesh. When given, counts cards facing towards the skin. |

### `groom`

Checks the wiring of the three groom chain streams (Guides / Skin / Skin VDB).

#### groom_chain_info

```python
groom_chain_info(path: str)
```

Checks the wiring of the Guides/Skin/Skin VDB streams in a groom chain and reports where it is violated.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | A groom node path (that node and its whole upstream chain are checked) or a network path containing groom nodes (like /obj/groom — every groom node inside is checked). |

### `strands`

Strand (guide and hair curve) statistics.

#### strand_stats

```python
strand_stats(path: str, output: int = 0, group: str | None = None, width_attribs: Sequence[str] = DEFAULT_WIDTH_ATTRIBS)
```

Summarizes guide and hair curves: count, length distribution, point counts, width range, root spread, outliers.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | SOP node path that outputs curves. Example: /obj/groom/guide_groom |
| `output` | `int` | `0` | Which output to look at. For groom nodes 0=Guides, 1=Skin, 2=Skin VDB. |
| `group` | `str \| None` | `None` | Only strands in this prim group. All if omitted. |
| `width_attribs` | `Sequence[str]` | `DEFAULT_WIDTH_ATTRIBS` | Names of float attributes (point or prim) treated as width/thickness. Missing names are skipped. Measured over the whole geometry regardless of group. |
