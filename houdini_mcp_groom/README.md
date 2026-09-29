# houdini_mcp_groom

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_groom.json` |
| requires | `houdini_mcp` |
| Tools | 3 |
| Modules (`TOOL_MODULES`) | `cards`, `groom`, `strands` |

## Overview

General hair/groom inspection pack: strand statistics, groom-chain wiring validation, hair-card fit.

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`card_fit_report`](#card_fit_report) | `cards` | Measure how well a hair-card mesh covers the source strands (distance statistics, coverage). |  |
| [`groom_chain_info`](#groom_chain_info) | `groom` | Validate the Guides/Skin/Skin VDB 3-stream wiring of a groom chain and report violations. |  |
| [`strand_stats`](#strand_stats) | `strands` | Summarize guide/hair curves: count, length distribution, points per curve, width range, root spread, anomalies. |  |

## Details by module

### `cards`

Measure how well hair cards cover the source strands.

#### card_fit_report

```python
card_fit_report(cards_path: str, strands_path: str, tolerance: float | None = None, card_attrib: str | None = None, skin_path: str | None = None)
```

Measure how well a hair-card mesh covers the source strands (distance statistics, coverage).

| Argument | Type | Default | Description |
|---|---|---|---|
| `cards_path` | `str` | required | Path of the SOP that outputs the card polygon mesh, e.g. /obj/haircard/cards_out. |
| `strands_path` | `str` | required | Path of the SOP that outputs the source strands (curves). |
| `tolerance` | `float \| None` | `None` | Distance (scene units) within which a strand counts as covered. Default: 1% of the strands bbox diagonal. |
| `card_attrib` | `str \| None` | `None` | Int prim attribute holding the card number. Default: each connected polygon piece is one card. |
| `skin_path` | `str \| None` | `None` | Path of the head (skin) mesh SOP. If given, cards facing the skin are counted. |

### `groom`

Groom-chain 3-stream (Guides / Skin / Skin VDB) wiring validation.

#### groom_chain_info

```python
groom_chain_info(path: str)
```

Validate the Guides/Skin/Skin VDB 3-stream wiring of a groom chain and report violations.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | A groom node path (that node and its whole upstream chain are checked) or the path of a network containing groom nodes (e.g. /obj/groom; all groom nodes inside are checked). |

### `strands`

Strand (guide / hair curve) statistics.

#### strand_stats

```python
strand_stats(path: str, output: int = 0, group: str | None = None, width_attribs: Sequence[str] = DEFAULT_WIDTH_ATTRIBS)
```

Summarize guide/hair curves: count, length distribution, points per curve, width range, root spread, anomalies.

| Argument | Type | Default | Description |
|---|---|---|---|
| `path` | `str` | required | Path of the SOP that outputs the curves, e.g. /obj/groom/guide_groom. |
| `output` | `int` | `0` | Which output to read. Groom nodes: 0=Guides, 1=Skin, 2=Skin VDB. |
| `group` | `str \| None` | `None` | Only inspect strands in this prim group. Default: all. |
| `width_attribs` | `Sequence[str]` | `DEFAULT_WIDTH_ATTRIBS` | Names of float attributes to treat as width/thickness (point or prim). Missing names are skipped. Always measured over the whole geometry, regardless of group. |
