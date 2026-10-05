"""VEX 스니펫을 씬에 노드를 만들지 않고 돌린다(툴 없음) - volumes·measure 가 함께 쓴다.

Attribute VOP 의 verb(`hou.SopVerb`)에 스니펫을 넣어 지오메트리 사본 위에서 실행한다. 노드를
만들지 않으므로 씬도 Undo 기록도 그대로다. 계산은 VEX 가 하고 파이썬은 입력을 넣고 결과를
꺼내기만 한다.

실측(Houdini 22.0.368):
  - bindclass 는 0 detail / 1 prim / 2 point / 3 vertex.
  - bindgroup 에 그룹 이름·번호 범위를 주면 그 요소에서만 돈다. 나머지 요소의 새 어트리뷰트는
    기본값(0)으로 남는다 - 통계에 섞이지 않게 measure 가 표식 어트리뷰트로 가려낸다.
  - 점 100만 개에 `length(@P)` 한 줄이 약 0.1 초.
  - 컴파일 에러는 hou.OperationFailed 로 오고, 메시지에 `Error: <internal>: ... (줄,열)` 이
    스니펫 기준 위치로 들어 있다.
"""

from __future__ import annotations

from typing import Sequence

import hou

BIND_CLASS = {"detail": 0, "prim": 1, "point": 2, "vertex": 3}


class VexRunError(ValueError):
    """스니펫이 컴파일되지 않았거나 실행 중 실패했다. 메시지는 VEX 에러 줄만 추린 것이다."""


def run_snippet(
    inputs: Sequence[hou.Geometry], snippet: str, run_over: str = "point", group: str = ""
) -> hou.Geometry:
    """inputs[0] 의 사본 위에서 스니펫을 돌린 결과 지오메트리. inputs[1:] 은 입력 1~3."""
    verb = hou.sopNodeTypeCategory().nodeVerbs()["attribvop"]
    # verb 는 전역 하나라 이전 호출의 값이 남는다. 쓰는 파라미터는 매번 전부 건다.
    verb.setParms({
        "vexsrc": 3,
        "bindclass": BIND_CLASS[run_over],
        "vexsnippet": snippet,
        "bindgroup": group or "",
    })
    out = hou.Geometry()
    try:
        verb.execute(out, list(inputs))
    except hou.Error as exc:
        raise VexRunError(vex_errors(str(exc))) from exc
    return out


def vex_errors(text: str) -> str:
    """verb 에러 메시지에서 VEX 의 Error/Warning 줄만 추린다. 위치 (줄,열) 은 스니펫 기준이다."""
    found = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("Error:", "Warning:")):
            kind, _, rest = line.partition(":")
            found.append(f"{kind}: {rest.strip().replace('<internal>: ', '')}")
    return "\n".join(found) or text.strip()[:600]
