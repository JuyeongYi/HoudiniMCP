# houdini_mcp_jev_judge

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_jev_judge.json` |
| requires | `houdini_mcp`, `houdini_mcp_base` |
| Tools | 3 |
| Modules (`TOOL_MODULES`) | `review`, `lookup` |

## Overview

```text
Judgement pack - asks TypeSafe (System One) what numbers alone cannot settle.

Our tools return facts as numbers: point counts, NaN counts, per-frame displacement. But
**whether a number is a problem or the intent** does not follow from the number. A night
shot is meant to be dark; an explosion frame is meant to spike. Until now that reading was
done by fixed thresholds (false alarms) or by the model in prose (not recorded).

This pack does only that reading. It sends numbers we already measured, plus the intent the
user stated, and gets back a typed answer (Choice/Score/Noul) with probabilities and confidence.

    ask        TypeSafe gate and shared helpers (no tools)
    review     judge_render, judge_flicker - reading results
    lookup     suggest_node_type - picking from candidates

Two settings are required: `ENABLE_TYPESAFE_API=1` and `TYPESAFE_API_KEY`, both declared in a
Houdini package JSON (`packages/houdini_mcp_jev_judge.json`). Without them the tools send nothing and
explain the setup. This is the only pack that uses an external API, so leaving it out keeps
everything offline.

Facts used for judgement must be **values we measured**. The model is never asked to invent
them. Questions and state are written in English (Jev's primary training language).

Modules are not imported here. register_pack reads TOOL_MODULES and loads each module in
isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`judge_render`](#judge_render) | `review` | Judges whether a rendered frame's statistics match the intended picture, using the shot intent instead of fixed thresholds. |  |
| [`judge_flicker`](#judge_flicker) | `review` | Decides frame by frame whether a brightness jump is unintended flicker or a change the shot calls for. |  |
| [`suggest_node_type`](#suggest_node_type) | `lookup` | Describe the job and it picks the node type that does it, out of candidates that exist in this installation. |  |

## Details by module

### `review`

Tools that read results - we measure the numbers, the model says whether they are the intent or a problem.

#### judge_render

```python
judge_render(stats: dict[str, Any], intent: str, model: str | None = None)
```

Judges whether a rendered frame's statistics match the intended picture, using the shot intent instead of fixed thresholds.

| Argument | Type | Default | Description |
|---|---|---|---|
| `stats` | `dict[str, Any]` | required | The response from image_info (or a dict of the same shape): per-channel min/max/mean, NaN and Inf counts, resolution. |
| `intent` | `str` | required | What this shot should look like, in English. Example: "Night shot of a castle lit only by moonlight; the silhouette should read." |
| `model` | `str \| None` | `None` | Model name to use. The SDK default if omitted. |

#### judge_flicker

```python
judge_flicker(frames: list[dict[str, Any]], suspects: list[float], intent: str, model: str | None = None)
```

Decides frame by frame whether a brightness jump is unintended flicker or a change the shot calls for.

| Argument | Type | Default | Description |
|---|---|---|---|
| `frames` | `list[dict[str, Any]]` | required | Per-frame brightness, for example [{"frame": 12, "mean": 0.31}, ...]. The frames list from image_sequence_report works as is. |
| `suspects` | `list[float]` | required | Frame numbers to judge. Up to 16. |
| `intent` | `str` | required | What should happen over this range, in English. Example: "The castle explodes at frame 24; dust rises afterwards." |
| `model` | `str \| None` | `None` | Model name to use. The SDK default if omitted. |

### `lookup`

Tools that pick from candidates - Houdini node type names cannot be guessed.

#### suggest_node_type

```python
suggest_node_type(description: str, category: str = 'Sop', pattern: str | None = None, candidates: list[str] | None = None, limit: int = MAX_CANDIDATES, model: str | None = None)
```

Describe the job and it picks the node type that does it, out of candidates that exist in this installation.

| Argument | Type | Default | Description |
|---|---|---|---|
| `description` | `str` | required | The job to do, in English. Example: "scatter points on a surface" |
| `category` | `str` | `'Sop'` | Node category: Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top. |
| `pattern` | `str \| None` | `None` | String that narrows the candidates; kept when it appears in the name or the label. Example: "fracture" |
| `candidates` | `list[str] \| None` | `None` | Candidate type names given directly. Overrides pattern. Example: ["scatter", "scatterandalign", "copytopoints"] |
| `limit` | `int` | `MAX_CANDIDATES` | Maximum number of candidates. Up to 60. |
| `model` | `str \| None` | `None` | Model name to use. The SDK default if omitted. |
