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

    register_pack("houdini_mcp_jev_judge")
    names = get_registry().names()
    out["registered"] = sorted(n for n in names if n in ("judge_render", "judge_flicker", "suggest_node_type"))

    from houdini_mcp_jev_judge import ask, lookup, review

    check("enabled_without_env", lambda: ask.enabled())

    def blocked(fn):
        try:
            fn()
        except Exception as exc:
            return f"{type(exc).__name__}: {exc}"
        return "no error"

    check("judge_render_blocked", lambda: blocked(
        lambda: review.judge_render(stats={"stats": []}, intent="Night shot")))
    check("judge_flicker_blocked", lambda: blocked(
        lambda: review.judge_flicker(frames=[{"frame": 1, "mean": 0.2}], suspects=[1], intent="An explosion")))
    check("suggest_blocked", lambda: blocked(
        lambda: lookup.suggest_node_type(description="scatter points", pattern="scatter")))

    # 켜져 있어도 키가 없으면 막혀야 한다.
    os.environ["ENABLE_TYPESAFE_API"] = "1"
    check("enabled_with_flag", lambda: ask.enabled())
    check("blocked_without_key", lambda: blocked(
        lambda: review.judge_render(stats={"stats": []}, intent="Night shot")))

    # 인자 검증은 게이트보다 먼저 걸리지 않아야 한다(설정 안내가 먼저 보여야 한다).
    os.environ["TYPESAFE_API_KEY"] = "not-a-real-key"
    check("empty_intent_rejected", lambda: blocked(
        lambda: review.judge_render(stats={"stats": []}, intent="  ")))
    check("unnarrowed_candidates_rejected", lambda: blocked(
        lambda: lookup.suggest_node_type(description="scatter points")))

    print(MARKER + json.dumps({"results": out, "errors": errors}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
