"""Escape hatch for what no tool covers: run Python inside Houdini. A last resort.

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
    """Run Python inside Houdini. Use only when no dedicated tool can do the job.

    `hou` is already imported. Put the value you want back in the `result` variable; print
    output is returned too. Call HScript with `hou.hscript("opparm ...")`.

    **Do not use it for caches, renders or exports** - use run_rop / write_cache / the
    export tools of each package. Do not use it to look up parameter names, menus or node
    types either - list_parms(search=), parm_info, node_type_info and
    list_node_types(query=) do that.

        code:    "geo = hou.node('/obj/castle')\\n"
                 "result = [n.name() for n in geo.children()]"
        comment: "Why: quickly list node names"

    Arbitrary code runs in the user's scene, so write scene-changing code carefully. It is
    wrapped in one Undo group, but irreversible actions (writing files, etc.) are not undone.

    Args:
        code: Python code to run.
        comment: What and why, in English. Logged together with the code. Required.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say what this code is for."
        )
    if not code or not code.strip():
        raise ValueError("code is empty.")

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
            result["result_note"] = "Value is not JSON-serializable, so it was converted with repr."
    elif not printed:
        result["note"] = "Neither a result variable nor print output, so there is nothing to return."
    return result
