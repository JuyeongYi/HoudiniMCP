"""Judgment pack: asks TypeSafe (System One) what numbers alone cannot decide.

Our tools return facts as numbers: point counts, NaN counts, per-frame travel distances.
But whether **a number is a problem or intended** cannot be decided from the number alone.
A night scene is dark by nature, and the brightness of an explosion frame spikes by nature.
So far that interpretation was done by a fixed threshold (false positives) or by the model in
prose (not recorded).

This pack handles only that interpretation. It sends the numbers already extracted and the
intent the user stated as state, and receives typed answers (Noul/Choice/Score) with
probabilities and confidence.

    ask        TypeSafe call gate and shared helpers (no tools)
    query      ask_noul, ask_choice, ask_score - one tool per answer type
    lookup     suggest_node_type - pick from candidates

There is no tool per use case. All a per-use-case tool did was compose the question text, and
a caller that knows the context does that better. Instead, since there are only three answer
types, there is one tool per type, and the question-writing rules learned from measurement are
written in the `query` module and in each tool's docstring.

Only `suggest_node_type` is kept separate. It reads the actual node type list of this
installation from `hou` and offers it as candidates, which a general tool cannot do.

Two things are needed to use it: `ENABLE_TYPESAFE_API=1` and `TYPESAFE_API_KEY`. Without them
the tools send nothing and explain how to configure. This is the only pack that uses an
external API, so to avoid using the network just leave out this pack.

The facts used for judging must be **values we have already measured.** The model is not made
to invent facts. Questions and state are written in English (Jev's main training language).

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

TOOL_MODULES = (
    "query",
    "lookup",
)
