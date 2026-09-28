# houdini_mcp_jev_judge

한국어: [README.md](README.md)

> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change
> the tool docstrings (Korean) or the translation catalog `docs/i18n/en/` and regenerate.
> For the server and pack structure see [docs/architecture.en.md](../docs/architecture.en.md).

| Item | Value |
|---|---|
| Package JSON | `packages/houdini_mcp_jev_judge.json.example` |
| requires | `houdini_mcp` |
| Tools | 4 |
| Modules (`TOOL_MODULES`) | `query`, `lookup` |

## Overview

```text
Judgement pack - asks TypeSafe (System One) what numbers alone cannot settle.

Our tools return facts as numbers: point counts, NaN counts, per-frame displacement. But
**whether a number is a problem or the intent** does not follow from the number. A night
shot is meant to be dark; an explosion frame is meant to spike. Until now that reading was
done by fixed thresholds (false alarms) or by the model in prose (not recorded).

This pack does only that reading. It sends numbers we already measured, plus the intent the
user stated, and gets back a typed answer (Noul/Choice/Score) with probabilities and confidence.

    ask        TypeSafe gate and shared helpers (no tools)
    query      ask_noul, ask_choice, ask_score - one tool per answer type
    lookup     suggest_node_type - picking from candidates

There is no tool per use. What a per-use tool did was word the question, and the caller, who
knows the context, does that better. Since there are only three answer types, there is one
tool per type, and what the measurements taught us about wording lives in the `query` module
and in each tool's docstring.

`suggest_node_type` stays separate. It reads the node types this installation actually has
from `hou` and offers them as candidates - something the general tools cannot do.

Two settings are required: `ENABLE_TYPESAFE_API=1` and `TYPESAFE_API_KEY`, both declared in a
Houdini package JSON (`packages/houdini_mcp_jev_judge.json`). Without them the tools send nothing and
explain the setup. This is the only pack that uses an external API, so leaving it out keeps
everything offline.

Facts used for judgement must be **values we measured**. The model is never asked to invent
them. Questions and state are written in English (Jev's primary training language).

Modules are not imported here. register_pack reads TOOL_MODULES and imports them one by one
in isolation, so one broken module does not stop the other tools from registering.
```

## Tools

Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).

| Tool | Module | Description | Undo |
|---|---|---|---|
| [`ask_noul`](#ask_noul) | `query` | Asks yes/no questions grounded in measured facts and gets the probability of "yes". Several at once. |  |
| [`ask_choice`](#ask_choice) | `query` | Has one of a fixed set of options chosen, grounded in measured facts, and gets the probability distribution. |  |
| [`ask_score`](#ask_score) | `query` | Measures a degree, grounded in measured facts, and gets the position on the scale and the probability distribution. |  |
| [`suggest_node_type`](#suggest_node_type) | `lookup` | Describe what you want to do and it picks, from candidates, the node type that does it. |  |

## Details by module

### `query`

Opens the three answer types of TypeSafe (System One) as a tool each.

#### ask_noul

```python
ask_noul(state: dict[str, Any] | str, questions: list[str], model: str | None = None)
```

Asks yes/no questions grounded in measured facts and gets the probability of "yes". Several at once.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | Grounds for the judgment. Holds only values we have already measured. With several parts, give a named object and say what the key names are. Example: {"frame_brightness": [...], "shot_intent": "..."} |
| `questions` | `list[str]` | required | Questions answered yes or no, in English. At most 16. They cannot see each other, so each must read on its own. Example: ["Compare frame 12 in `frame_brightness` with the frames around it. Is it an unintended flicker: a jump `shot_intent` does not call for?"] |
| `model` | `str \| None` | `None` | Model name to use. SDK default if omitted. |

#### ask_choice

```python
ask_choice(state: dict[str, Any] | str, questions: list[str], options: dict[str, str], model: str | None = None)
```

Has one of a fixed set of options chosen, grounded in measured facts, and gets the probability distribution.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | Grounds for the judgment. Holds only values we have already measured. |
| `questions` | `list[str]` | required | What to choose, in English. At most 16. Each question points to what in state to look at when choosing. |
| `options` | `dict[str, str]` | required | {"option name": "what that option means"}, two or more. Written in English and shared by all questions. Example: {"looks_intended": "The statistics match the described shot.", "too_dark": "Darker than the shot intends.", "blown_out": "Brighter than the shot intends, up to clipped highlights."} |
| `model` | `str \| None` | `None` | Model name to use. SDK default if omitted. |

#### ask_score

```python
ask_score(state: dict[str, Any] | str, questions: list[str], levels: list[str], model: str | None = None)
```

Measures a degree, grounded in measured facts, and gets the position on the scale and the probability distribution.

| Argument | Type | Default | Description |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | required | Grounds for the judgment. Holds only values we have already measured. |
| `questions` | `list[str]` | required | What degree to measure, in English. At most 16. Example: ["How much rework does this render need before a shot review?"] |
| `levels` | `list[str]` | required | Descriptions from the lowest level to the highest, two or more. Written in English and shared by all questions. Example: ["Nothing to fix: the frames can be used as they are.", "Cosmetic: one or two frames need a re-render.", "The exposure of the whole sequence has to be redone.", "Unusable: the pixels are broken or nothing was rendered."] |
| `model` | `str \| None` | `None` | Model name to use. SDK default if omitted. |

### `lookup`

Tools that pick from candidates - Houdini node type names cannot be guessed.

#### suggest_node_type

```python
suggest_node_type(description: str, category: str = 'Sop', pattern: str | None = None, candidates: list[str] | None = None, limit: int = MAX_CANDIDATES, model: str | None = None)
```

Describe what you want to do and it picks, from candidates, the node type that does it.

| Argument | Type | Default | Description |
|---|---|---|---|
| `description` | `str` | required | What you want to do, in English. Example: "break a mesh into pieces for a rigid body destruction" |
| `category` | `str` | `'Sop'` | Node category. Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top. |
| `pattern` | `str \| None` | `None` | String that narrows the candidates. Kept if contained in the name or label. Example: "fracture" |
| `candidates` | `list[str] \| None` | `None` | Candidate type names given directly. When given, pattern is ignored. Example: ["scatter", "scatterandalign", "copytopoints"] For versioned types the base name is enough (`boolean` -> `boolean::2.0`). Names not in this installation are dropped and reported as `unknown_candidates`. |
| `limit` | `int` | `MAX_CANDIDATES` | Upper limit on candidates. At most 60. |
| `model` | `str \| None` | `None` | Model name to use. SDK default if omitted. |
