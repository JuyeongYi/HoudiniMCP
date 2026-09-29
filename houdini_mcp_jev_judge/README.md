# houdini_mcp_jev_judge

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the
> tool docstrings and regenerate. For the full pack list and installation see the
> [repository README](../README.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_jev_judge.json.example` |
| requires | `houdini_mcp` |
| Tools | 4 |
| Modules (`TOOL_MODULES`) | `query`, `lookup` |

## Overview

Judgment pack: asks TypeSafe (System One) what numbers alone cannot decide.

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`ask_noul`](#ask_noul) | `query` | Ask yes/no questions about facts you already measured and get the probability of "yes". Several at once. |  |
| [`ask_choice`](#ask_choice) | `query` | Have the model pick one of fixed options based on measured facts and get the probability distribution. |  |
| [`ask_score`](#ask_score) | `query` | Measure a degree from measured facts and get the position on a level scale plus the probability distribution. |  |
| [`suggest_node_type`](#suggest_node_type) | `lookup` | Describe what you want to do and get the node type that does it, chosen from candidates. |  |

## Details by module

### `query`

Exposes the three answer types of TypeSafe (System One) as three tools.

#### ask_noul

```python
ask_noul(state: dict[str, Any] | str, questions: list[str], model: str | None = None)
```

Ask yes/no questions about facts you already measured and get the probability of "yes". Several at once.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | The basis for judging; only values you already measured. With several parts, pass a named object whose key names say what each is, e.g. {"frame_brightness": [...], "shot_intent": "..."}. |
| `questions` | `list[str]` | required | Yes/no questions, in English, at most 16. They cannot see each other, so each must read on its own, e.g. ["Compare frame 12 in `frame_brightness` with the frames around it. Is it an unintended flicker: a jump `shot_intent` does not call for?"]. |
| `model` | `str \| None` | `None` | Model name to use. Default: the SDK default. |

#### ask_choice

```python
ask_choice(state: dict[str, Any] | str, questions: list[str], options: dict[str, str], model: str | None = None)
```

Have the model pick one of fixed options based on measured facts and get the probability distribution.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | The basis for judging; only values you already measured. |
| `questions` | `list[str]` | required | What to pick, in English, at most 16. Each question points at what in state to look at. |
| `options` | `dict[str, str]` | required | {"option name": "what that option means"}, at least two, in English; shared by all questions, e.g. {"looks_intended": "The statistics match the described shot.", "too_dark": "Darker than the shot intends.", "blown_out": "Brighter than the shot intends, up to clipped highlights."}. |
| `model` | `str \| None` | `None` | Model name to use. Default: the SDK default. |

#### ask_score

```python
ask_score(state: dict[str, Any] | str, questions: list[str], levels: list[str], model: str | None = None)
```

Measure a degree from measured facts and get the position on a level scale plus the probability distribution.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | The basis for judging; only values you already measured. |
| `questions` | `list[str]` | required | What to measure the degree of, in English, at most 16, e.g. ["How much rework does this render need before a shot review?"]. |
| `levels` | `list[str]` | required | Descriptions from the lowest level to the highest, at least two, in English; shared by all questions, e.g. ["Nothing to fix: the frames can be used as they are.", "Cosmetic: one or two frames need a re-render.", "The exposure of the whole sequence has to be redone.", "Unusable: the pixels are broken or nothing was rendered."]. |
| `model` | `str \| None` | `None` | Model name to use. Default: the SDK default. |

### `lookup`

Pick-from-candidates tool: Houdini node type names cannot be guessed.

#### suggest_node_type

```python
suggest_node_type(description: str, category: str = 'Sop', pattern: str | None = None, candidates: list[str] | None = None, limit: int = MAX_CANDIDATES, model: str | None = None)
```

Describe what you want to do and get the node type that does it, chosen from candidates.

| Argument | Type | Default | Description |
|---|---|---|---|
| `description` | `str` | required | What you want to do, in English, e.g. "break a mesh into pieces for a rigid body destruction". |
| `category` | `str` | `'Sop'` | Node category: Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top. |
| `pattern` | `str \| None` | `None` | Substring that narrows the candidates; kept if it appears in the name or label, e.g. "fracture". |
| `candidates` | `list[str] \| None` | `None` | Candidate type names given directly; pattern is ignored when set, e.g. ["scatter", "scatterandalign", "copytopoints"]. For versioned types the base name is enough (`boolean` -> `boolean::2.0`). Names missing from this installation are dropped and reported in `unknown_candidates`. |
| `limit` | `int` | `MAX_CANDIDATES` | Maximum number of candidates, at most 60. |
| `model` | `str \| None` | `None` | Model name to use. Default: the SDK default. |
