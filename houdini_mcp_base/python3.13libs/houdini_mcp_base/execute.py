"""툴로 안 되는 일을 하는 탈출구.

툴은 흔한 작업을 안전하게 만들지만 Houdini 가 할 수 있는 일의 일부만 덮는다.
덮이지 않은 곳에서 막히면 작업 자체가 멈추므로 탈출구를 둔다. 조사한 기존 구현
다섯 중 넷이 같은 툴을 갖고 있다.

**이건 위험한 툴이다.** 임의 코드가 사용자 씬에서 그대로 실행된다. 다음을
지킨다.

  - 전용 툴이 있으면 그것을 쓴다. 이건 마지막 수단이다.
  - 무엇을 왜 하는지 comment 에 남긴다. 로그에 코드와 함께 기록된다.
  - 되돌릴 수 있도록 Undo 그룹으로 묶는다.
  - 캐시·렌더·익스포트처럼 디스크로 나가는 결과물은 여기서 만들지 않는다. ROP 툴
    (run_rop, write_cache, 각 팩의 익스포트 툴)로 만든다 - ROP 은 씬에 남아 사람이
    다시 돌릴 수 있고, 파이썬 직접 쓰기는 흔적이 남지 않는다.

HScript 전용 기능(opparm, chwrite 등)도 여기서 `hou.hscript("...")` 로 부른다. 따로
있던 run_hscript 툴은 comment 도 Undo 도 없어 이 툴로 합쳤다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import contextlib
import io
import json
import traceback
from typing import Any

import hou

from houdini_mcp import tool, undoable
from houdini_mcp.logs import get_logger

_log = get_logger("execute")

MAX_OUTPUT = 8000


@tool()
@undoable("Run Python")
def run_python(code: str, comment: str) -> dict[str, Any]:
    """Houdini 안에서 Python 을 실행한다. 전용 툴로 안 될 때만 쓴다.

    `hou` 는 이미 import 되어 있다. 돌려받고 싶은 값은 `result` 변수에 담는다.
    print 출력도 함께 온다. HScript 명령은 `hou.hscript("opparm ...")` 로 부른다.

    **캐시·렌더·익스포트에는 쓰지 않는다** - run_rop / write_cache / 각 팩의 익스포트
    툴을 쓴다. 파라미터 이름·메뉴·노드 타입을 찾으려고 쓰지도 않는다 - list_parms(search=),
    parm_info, node_type_info, list_node_types(query=) 가 한다.

        code:    "geo = hou.node('/obj/castle')\\n"
                 "result = [n.name() for n in geo.children()]"
        comment: "Why: 노드 이름만 빠르게 훑어보려고"

    임의 코드가 사용자 씬에서 실행되므로, 씬을 바꾸는 코드는 신중히 쓴다.
    Undo 한 번으로 되돌아가도록 묶여 있지만 되돌릴 수 없는 동작(파일 쓰기 등)은
    그렇지 않다.

    Args:
        code: 실행할 Python 코드.
        comment: 무엇을 왜 하는지. 로그에 코드와 함께 남는다. 필수.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment 가 비어 있습니다. 이 코드가 무엇을 위한 것인지 적어 주세요."
        )
    if not code or not code.strip():
        raise ValueError("code 가 비어 있습니다.")

    _log.info("run_python: %s", comment.strip())
    _log.debug("code:%s%s", "\n", code)

    namespace: dict[str, Any] = {"hou": hou, "__name__": "__mcp_exec__"}
    stdout = io.StringIO()

    try:
        with contextlib.redirect_stdout(stdout):
            exec(compile(code, "<mcp>", "exec"), namespace)  # noqa: S102 - 의도된 탈출구
    except Exception as exc:
        _log.exception("run_python 실패: %s", comment.strip())
        detail = traceback.format_exc().splitlines()
        # 사용자 코드의 마지막 프레임만 보여 준다. 내부 스택은 잡음이다.
        raise ValueError(
            f"{type(exc).__name__}: {exc}\n" + "\n".join(detail[-4:])
        ) from exc

    printed = stdout.getvalue()
    result: dict[str, Any] = {"comment": comment.strip()}
    if printed:
        result["stdout"] = printed[:MAX_OUTPUT]
        result["stdout_truncated"] = len(printed) > MAX_OUTPUT
    if "result" in namespace:
        value = namespace["result"]
        try:
            # JSON 으로 못 내는 값(hou.Node, Vector ...)은 미리 repr 로 내린다.
            json.dumps(value)
            result["result"] = value
        except (TypeError, ValueError):
            result["result"] = repr(value)[:MAX_OUTPUT]
            result["result_note"] = "JSON 으로 낼 수 없는 값이라 repr 로 바꿨습니다."
    elif not printed:
        result["note"] = "result 변수도 print 도 없어 돌려줄 값이 없습니다."
    return result
