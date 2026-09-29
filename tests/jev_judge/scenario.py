"""houdini_mcp_jev_judge 게이트 시나리오. hython 안에서 돈다.

네트워크를 쓰지 않는다. 확인하는 것은 하나다. **설정이 없으면 아무것도 보내지
않고 설정 방법을 알려 주는가.** 외부 API 를 쓰는 팩이라 이 보호회로가 조용히
풀리면 키 없이 호출이 나가거나, 키가 있는 채로 의도치 않게 과금된다.

실제 판정 품질은 키가 있어야 재므로 여기서 다루지 않는다.
"""

from __future__ import annotations

import json
import os
import traceback

MARKER = "JUDGETEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다."""


def main() -> int:
    for name in ("ENABLE_TYPESAFE_API", "TYPESAFE_API_KEY"):
        os.environ.pop(name, None)

    out: dict[str, object] = {}
    errors: dict[str, str] = {}

    def check(name, fn):
        try:
            out[name] = fn()
        except Exception as exc:  # 어느 검사가 왜 깨졌는지 테스트가 알아야 한다.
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

    # 켜져 있어도 키가 없으면 막혀야 한다.
    os.environ["ENABLE_TYPESAFE_API"] = "1"
    check("enabled_with_flag", lambda: ask.enabled())
    check("blocked_without_key", lambda: blocked(
        lambda: query.ask_noul(state=state, questions=questions)))

    # 인자 검증은 게이트보다 먼저 걸리지 않아야 한다(설정 안내가 먼저 보여야 한다).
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
