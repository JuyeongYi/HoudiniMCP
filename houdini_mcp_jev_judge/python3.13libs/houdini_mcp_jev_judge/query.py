"""Exposes the three answer types of TypeSafe (System One) as three tools.

Both input and output have a fixed structure, so there is no need for a tool per use case.
Before, there were per-use-case tools such as `judge_render` and `judge_flicker`, but all the
code did was compose the question text, and a caller that knows the context there does that better.

    ask_noul    Yes/no. The answer is the probability of "yes". There is no confidence
    ask_choice  One of fixed options. Per-option probabilities and confidence come back
    ask_score   A position on ordered levels. Per-level probabilities and confidence come back

All three **take several questions.** They ride in one request and are evaluated in parallel
against the same `state`, and the questions cannot see each other's answers. State is sent
only once, so bundling is cheaper - bundling 5 flicker questions took 0.53 seconds and 2,145
input tokens, while calling them one by one 5 times took 2.79 seconds and 9,109 tokens (measured).

Questions bundled in one go share a criterion - `ask_choice` looks at several targets with the
same options and `ask_score` with the same levels. The ranking pattern of the docs has this
shape (only values measured by the same criterion are comparable with each other). If the
criteria differ, split the tool calls.

## How to write questions (measured with 60 frames of castle destruction scene EXR)

1. **Do not assert the premise.** Asking "This frame differs in brightness from its neighbors.
   Is it flicker?" gives flicker 0.76 even for frames with the same brightness. If you tell it
   to "compare with the neighbors" and leave the judgement to the model, the same data drops to 0.16.
2. **Write the unit and encoding of numbers in state.** A normal daytime render with linear mean
   0.09 came out as `too_dark` 0.83. Adding "this value is scene-linear and not a display value"
   made `looks_intended` 0.98.
3. **Put the opposite direction and "not applicable" in the options.** If there is only dark and no
   bright, a bright failure has nowhere to go and confidence collapses to 0.37.
4. **One judgement per question.** If several questions must point at the same list, put that
   list in `state`. Questions cannot see each other's options.
5. **Write in English.** It is Jev's main training language. Keep the key names of state in English too.
6. **Do not include conclusions we already reached.** If the answer a fixed threshold gave, such as
   the `diagnosis` of `image_info`, is given together, the judgement is pulled toward it.
7. **Make the state key name say what it refers to.** Changing `image_statistics` to
   `image_statistics_frame_30` and pointing at that frame in the question raised confidence from
   0.55 to 0.78 on the same data. If it does not know whether it is one frame or the whole
   sequence, the model discounts by that much.

The same input gives almost the same answer (deviation ±0.02 over 3 repeats). If confidence
wavers, suspect the state or the options, not the model.

Docs: https://docs.typesafe.ai/primitives.md
"""

from __future__ import annotations

from typing import Any

from houdini_mcp import AFFINITY_ANY, tool

from . import ask

MAX_QUESTIONS = 16
"""Number of questions to put in one request. Parallel so it does not slow down, but tokens are spent per question."""

YES = 0.7
NO = 0.3
"""The boundary for reading a Noul. In between is "half and half", not "so-so"."""

STATE_HINT = (
    "state is empty. Put in the values the judgment is based on. If they still have to be "
    "measured, measure them first with a tool such as image_info or geometry_stats and pass the result."
)


def _check(state: Any, questions: Any) -> tuple[Any, list[str]]:
    """Tidy the state and the question list. Accepts a single question as well."""
    if isinstance(state, str):
        state = state.strip()
    if not state:
        raise ValueError(STATE_HINT)
    if isinstance(questions, str):
        questions = [questions]
    if not isinstance(questions, (list, tuple)) or not questions:
        raise ValueError(
            "questions is empty. Pass an array of strings, in English, saying what to judge. "
            "A single question is fine."
        )
    if len(questions) > MAX_QUESTIONS:
        raise ValueError(
            f"{len(questions)} questions given; one request takes at most {MAX_QUESTIONS}. "
            f"Split them into several calls."
        )
    cleaned = [str(question).strip() for question in questions]
    if any(not question for question in cleaned):
        raise ValueError(
            "A question is empty. Write what to judge as one English sentence each. "
            "Do not assert unverified premises; point at what in state to look at."
        )
    return state, cleaned


def _ask_all(state: Any, questions: list[str], spec_of, model: str | None) -> dict[str, Any]:
    """Send the questions in one request and return the answers in order.

    A question id is only the name by which code finds the answer and does not go to the
    model. So positional numbers are used, and the meaning is all put in the question sentence.
    """
    result = ask.ask(
        state, {f"q{index}": spec_of(question) for index, question in enumerate(questions)}, model=model
    )
    return result


@tool(affinity=AFFINITY_ANY)
def ask_noul(
    state: dict[str, Any] | str,
    questions: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Ask yes/no questions about facts you already measured and get the probability of "yes". Several at once.

    Use it to check whether a condition holds. The answer is a single probability with no
    confidence. Near 0.5 means **"even odds"**, not "moderate"; use `ask_score` to measure
    a degree.

    For several labels that can be true at the same time, send one question per label in
    one call. If exactly one label must be chosen, `ask_choice` fits better.

    **Do not build an unverified premise into the question.** Asking "This frame jumps. Is
    it flicker?" returns 0.76 even for frames that do not jump (measured). Tell the model
    to compare and let it judge.

    Args:
        state: The basis for judging; only values you already measured. With several parts,
            pass a named object whose key names say what each is,
            e.g. {"frame_brightness": [...], "shot_intent": "..."}.
        questions: Yes/no questions, in English, at most 16. They cannot see each other, so
            each must read on its own, e.g. ["Compare frame 12 in `frame_brightness` with
            the frames around it. Is it an unintended flicker: a jump `shot_intent` does
            not call for?"].
        model: Model name to use. Default: the SDK default.
    """
    state, questions = _check(state, questions)
    sdk = ask.require_client()
    result = _ask_all(state, questions, lambda q: sdk.Noul(instructions=q), model)

    answers = []
    for index, question in enumerate(questions):
        probability = result["answers"].get(f"q{index}", {}).get("noul")
        answers.append(
            {
                "question": question,
                "probability": probability,
                "reading": (
                    "unclear"
                    if probability is None
                    else "yes"
                    if probability >= YES
                    else "no"
                    if probability <= NO
                    else "unclear"
                ),
            }
        )
    return {
        "answers": answers,
        "yes": [entry["question"] for entry in answers if entry["reading"] == "yes"],
        "unclear": [entry["question"] for entry in answers if entry["reading"] == "unclear"],
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "noul carries no confidence. Near 0.5 means yes and no are about equally likely, "
            "not 'moderate'. To measure a degree use ask_score."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_choice(
    state: dict[str, Any] | str,
    questions: list[str],
    options: dict[str, str],
    model: str | None = None,
) -> dict[str, Any]:
    """Have the model pick one of fixed options based on measured facts and get the probability distribution.

    Questions sent together share the **same options**; batching several targets judged by
    the same criteria costs one round trip. Use separate calls for different criteria.

    Options must be **mutually exclusive**, each with a description of what it means. If the
    answer may be none of them, add a "not applicable" option. Offering only one direction
    leaves failures in the opposite direction nowhere to go and confidence collapses
    (measured: only "too dark" and no "too bright" gave 0.37).

    Confidence is how concentrated the probability is. Low does not mean wrong, it means
    the evidence is split. `action` is a suggestion derived from that band
    (act / review / ask).

    Args:
        state: The basis for judging; only values you already measured.
        questions: What to pick, in English, at most 16. Each question points at what in
            state to look at.
        options: {"option name": "what that option means"}, at least two, in English; shared
            by all questions, e.g. {"looks_intended": "The statistics match the described
            shot.", "too_dark": "Darker than the shot intends.", "blown_out": "Brighter than
            the shot intends, up to clipped highlights."}.
        model: Model name to use. Default: the SDK default.
    """
    state, questions = _check(state, questions)
    if not isinstance(options, dict) or len(options) < 2:
        raise ValueError(
            'options must be {"option": "what it means"} with at least two entries. '
            "For a single yes/no use ask_noul; to measure a degree use ask_score."
        )
    empty = [name for name, meaning in options.items() if not str(meaning).strip()]
    if empty:
        raise ValueError(
            f"Options with an empty description: {', '.join(map(str, empty[:5]))}. "
            f"A name alone does not say what it means. Write one sentence each."
        )

    sdk = ask.require_client()
    criteria = {str(name): str(meaning).strip() for name, meaning in options.items()}
    result = _ask_all(
        state, questions, lambda q: sdk.Choice(instructions=q, criteria=criteria), model
    )

    answers = []
    for index, question in enumerate(questions):
        answer = result["answers"].get(f"q{index}", {})
        confidence = answer.get("confidence")
        answers.append(
            {
                "question": question,
                "choice": answer.get("choice"),
                "confidence": confidence,
                "action": ask.action_for(confidence),
                "probabilities": answer.get("probabilities"),
            }
        )
    return {
        "answers": answers,
        "options": list(criteria),
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "Confidence is how concentrated the probability is. Low means the evidence is split, "
            "not that the answer is wrong. action is a suggestion: act = use as is, review = "
            "check by eye, ask = measure more or revisit the options."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_score(
    state: dict[str, Any] | str,
    questions: list[str],
    levels: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Measure a degree from measured facts and get the position on a level scale plus the probability distribution.

    Use it for "how much" questions. The answer is a value between level indices (0..3 for
    four levels). Being probability-weighted it can fall between levels, e.g. 1.37.

    Questions sent together share the **same levels**, as when ranking several targets;
    only values measured on the same scale are comparable.

    **Write each level as a sentence describing the situation.** Bare names such as
    "low/medium/high" give no criterion and the answer wobbles. Give levels from lowest to
    highest.

    Args:
        state: The basis for judging; only values you already measured.
        questions: What to measure the degree of, in English, at most 16,
            e.g. ["How much rework does this render need before a shot review?"].
        levels: Descriptions from the lowest level to the highest, at least two, in English;
            shared by all questions, e.g. ["Nothing to fix: the frames can be used as they
            are.", "Cosmetic: one or two frames need a re-render.", "The exposure of the
            whole sequence has to be redone.", "Unusable: the pixels are broken or nothing
            was rendered."].
        model: Model name to use. Default: the SDK default.
    """
    state, questions = _check(state, questions)
    if not isinstance(levels, (list, tuple)) or len(levels) < 2:
        raise ValueError(
            "levels must be an array ordered from the lowest to the highest level, with at least two entries. "
            "To pick a single option use ask_choice; for yes/no use ask_noul."
        )
    if any(not str(level).strip() for level in levels):
        raise ValueError(
            "A level is empty. Write a sentence describing the situation of each level. "
            'Bare names such as "low/medium/high" give no criterion and the answer wobbles.'
        )

    sdk = ask.require_client()
    criteria = [str(level).strip() for level in levels]
    result = _ask_all(
        state, questions, lambda q: sdk.Score(instructions=q, criteria=criteria), model
    )

    answers = []
    for index, question in enumerate(questions):
        answer = result["answers"].get(f"q{index}", {})
        confidence = answer.get("confidence")
        answers.append(
            {
                "question": question,
                "score": answer.get("score"),
                "confidence": confidence,
                "action": ask.action_for(confidence),
                "probabilities": answer.get("probabilities"),
                "legend": answer.get("legend"),
            }
        )
    return {
        "answers": answers,
        "levels": criteria,
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            f"score is a value from 0 (first level) to {len(criteria) - 1} (last level); being "
            "probability-weighted it can fall between levels. Only compare values measured "
            "with the same levels."
        ),
    }
