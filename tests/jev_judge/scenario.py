"""houdini_mcp_jev_judge gate scenario. Runs inside hython.

It does not use the network. Only one thing is checked: **if the settings are absent, does it
send nothing and explain how to configure.** This pack uses an external API, so if this
protection circuit quietly came off, calls would go out without a key, or with a key would be
billed unintentionally.

The actual judgement quality can only be measured with a key, so it is not covered here.
"""

from __future__ import annotations

import json
import os
import traceback

MARKER = "JUDGETEST_JSON:"
"""Only the single line with this prefix is read by the test."""


def main() -> int:
    for name in ("ENABLE_TYPESAFE_API", "TYPESAFE_API_KEY"):
        os.environ.pop(name, None)

    out: dict[str, object] = {}
    errors: dict[str, str] = {}

    def check(name, fn):
        try:
            out[name] = fn()
        except Exception as exc:  # The test needs to know which check broke and why.
            errors[name] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-400:]}"

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    register_pack("houdini_mcp_jev_judge", load=True)
    names = get_registry().names()
    out["registered"] = sorted(
        n for n in names
        if n in ("ask_noul", "ask_choice", "ask_score", "suggest_node_type")
    )

    from houdini_mcp_jev_judge import ask, lookup, query

    check("enabled_without_env", lambda: ask.enabled())

    def blocked(fn):
        try:
            fn()
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return "no error"

    state = {"mean": 0.02}
    questions = ["Is the frame dark?"]
    options = {"dark": "The frame is dark.", "bright": "The frame is bright."}
    levels = ["The frame is dark.", "The frame is bright."]
    check("ask_noul_blocked", lambda: blocked(
        lambda: query.ask_noul(state=state, questions=questions)))
    check("ask_choice_blocked", lambda: blocked(
        lambda: query.ask_choice(state=state, questions=questions, options=options)))
    check("ask_score_blocked", lambda: blocked(
        lambda: query.ask_score(state=state, questions=questions, levels=levels)))
    check("suggest_blocked", lambda: blocked(
        lambda: lookup.suggest_node_type(description="scatter points", pattern="scatter")))

    # Even if enabled, it must be blocked without a key.
    os.environ["ENABLE_TYPESAFE_API"] = "1"
    check("enabled_with_flag", lambda: ask.enabled())
    check("blocked_without_key", lambda: blocked(
        lambda: query.ask_noul(state=state, questions=questions)))

    # Argument validation must not run before the gate (the setup guidance must be seen first).
    os.environ["TYPESAFE_API_KEY"] = "not-a-real-key"
    check("empty_state_rejected", lambda: blocked(
        lambda: query.ask_noul(state={}, questions=questions)))
    check("empty_question_rejected", lambda: blocked(
        lambda: query.ask_noul(state=state, questions=["  "])))
    check("too_many_questions_rejected", lambda: blocked(
        lambda: query.ask_noul(state=state, questions=[f"Is frame {i} dark?" for i in range(20)])))
    check("single_option_rejected", lambda: blocked(
        lambda: query.ask_choice(state=state, questions=questions, options={"dark": "It is dark."})))
    check("unexplained_option_rejected", lambda: blocked(
        lambda: query.ask_choice(state=state, questions=questions,
                                 options={"dark": "It is dark.", "bright": ""})))
    check("single_level_rejected", lambda: blocked(
        lambda: query.ask_score(state=state, questions=questions, levels=["dark"])))
    check("unnarrowed_candidates_rejected", lambda: blocked(
        lambda: lookup.suggest_node_type(description="scatter points")))

    print(MARKER + json.dumps({"results": out, "errors": errors}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
