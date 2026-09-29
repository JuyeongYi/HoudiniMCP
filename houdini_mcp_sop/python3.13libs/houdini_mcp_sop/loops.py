"""SOP 루프 블록(For-Each / 반복)을 만드는 툴.

루프는 노드 하나가 아니라 짝이다. Block Begin 과 Block End 가 서로를
blockpath 로 가리켜야 하고, 조각별 루프는 End 의 templatepath 도 Begin 을
가리켜야 한다. 메타데이터(iteration, numiterations)를 읽으려면 method=metadata
인 Block Begin 이 하나 더 필요하다. 셸프 도구가 해 주는 이 배선을 스크립트로는
하나라도 빠뜨리기 쉽다 — 빠뜨리면 "Invalid sop specified" 로 쿡이 깨진다.

22.0 실측:
- Block Begin 의 blockpath 는 메타데이터 노드까지 포함해 전부 **Block End** 를
  가리킨다. 메타데이터 노드가 Begin 을 가리키면 "Invalid sop specified" 다.
- 메타데이터 노드를 쿡하면 detail 어트리뷰트 iteration / numiterations 가 나온다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    geometry_at,
    report,
    require_comment,
    rollback_on_error,
    set_comment,
    set_menu,
    snapshot,
)

DEFAULT_ITERATIONS = 10
"""count/feedback 에서 iterations 를 생략했을 때. Block End 의 기본값과 같다."""

_BASE_NAMES = {"feedback": "repeat", "pieces": "foreach", "count": "foreach_count"}

# kind -> (Begin method, End itermethod, End method)
_KINDS = {
    "feedback": ("feedback", "count", "feedback"),
    "pieces": ("piece", "pieces", "merge"),
    "count": ("input", "count", "merge"),
}

_PIECE_CLASS = {"prim": "primitive", "point": "point"}


@tool()
@undoable("Create loop block")
@rollback_on_error("path")
def create_loop_block(
    path: str,
    comment: str,
    kind: Literal["feedback", "pieces", "count"],
    iterations: int | None = None,
    piece_attrib: str | None = None,
    piece_class: Literal["prim", "point"] = "prim",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """루프 블록(Block Begin/End 짝 + 메타데이터 노드)을 만들어 입력 SOP 뒤에 잇는다.

    만든 직후에는 몸통이 비어 있다(Begin 이 End 에 바로 이어진다). 몸통은
    begin 경로를 path 로 주어 SOP 툴을 부르고, 마지막 노드를 connect_nodes 로
    end 의 입력 0 에 이은 뒤 sop_report(end) 로 확인한다. 몸통 안에서 몇 번째
    반복인지는 메타데이터 노드의 detail 어트리뷰트 iteration 으로 읽는다
    (VEX: detail("../<meta>", "iteration")).

    kind 별 동작:

    - feedback: 앞 반복의 결과를 다음 반복의 입력으로(For Loop with Feedback).
      점점 자라는 구조, 반복 변형.
    - pieces: 조각마다 한 번씩(For-Each Named Primitive / Point). 조각은
      piece_attrib 값이 같은 것끼리 묶인다.
    - count: 입력 전체를 iterations 번 돌려 결과를 합친다(For-Each Number).

    Args:
        path: 루프에 들어갈 입력 SOP 경로.
        comment: 이 루프가 무엇을 반복하는지. 필수. 영어로.
            예: "Per-piece random rotation of fractured rocks"
        kind: feedback / pieces / count.
        iterations: 반복 횟수. feedback/count 에서 생략하면 10. pieces 에서
            주면 처음 그만큼의 조각만 도는 테스트용 상한이 된다.
        piece_attrib: pieces 일 때 조각을 가르는 어트리뷰트. 생략하면 prim 의
            name 이 있으면 name, 없으면 프림(점) 하나하나가 조각이다.
        piece_class: pieces 일 때 조각 단위. prim / point.
        name: 노드 이름 접두어. <name>_begin, <name>_end, <name>_meta 가 된다.
            생략하면 foreach / repeat / foreach_count. 예: rock_pieces
        display: True 면 표시·렌더 플래그를 새 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다(합치는 노드의 플래그가 새 노드로 넘어가지 않게).
    """
    require_comment(comment)
    if kind not in _KINDS:
        raise ValueError(f"kind {kind!r} 는 모릅니다. 쓸 수 있는 값: {', '.join(_KINDS)}")
    if piece_class not in _PIECE_CLASS:
        raise ValueError(
            f"piece_class {piece_class!r} 는 모릅니다. 쓸 수 있는 값: prim, point"
        )
    if iterations is not None and iterations < 1:
        raise ValueError(f"iterations 는 1 이상이어야 합니다: {iterations}")

    source, geo = geometry_at(path)
    before = snapshot(geo)
    notes: list[str] = []
    use_attrib, attrib = _piece_attrib(geo, kind, piece_attrib, piece_class, notes)

    parent = source.parent()
    base = name or _BASE_NAMES[kind]
    begin = parent.createNode("block_begin", node_name=f"{base}_begin")
    end = parent.createNode("block_end", node_name=f"{base}_end")
    meta = parent.createNode("block_begin", node_name=f"{base}_meta")

    begin_method, iter_method, gather = _KINDS[kind]
    begin.setFirstInput(source)
    meta.setFirstInput(source)
    end.setFirstInput(begin)

    set_menu(begin, "method", begin_method)
    set_menu(meta, "method", "metadata")
    set_menu(end, "itermethod", iter_method)
    set_menu(end, "method", gather)
    # Begin 쪽은 메타데이터 노드까지 전부 End 를 가리킨다(실측).
    begin.parm("blockpath").set(f"../{end.name()}")
    meta.parm("blockpath").set(f"../{end.name()}")
    end.parm("blockpath").set(f"../{begin.name()}")
    end.parm("templatepath").set(f"../{begin.name()}")

    if kind == "pieces":
        set_menu(end, "class", _PIECE_CLASS[piece_class])
        end.parm("useattrib").set(int(use_attrib))
        end.parm("attrib").set(attrib)
        if iterations is not None:
            end.parm("usemaxiter").set(1)
            end.parm("maxiter").set(int(iterations))
            notes.append(
                f"iterations={iterations} 는 조각 수 상한입니다. 확인이 끝나면 "
                f"set_parms 로 {end.name()} 의 usemaxiter 를 0 으로 끄세요."
            )
    else:
        end.parm("iterations").set(int(iterations or DEFAULT_ITERATIONS))

    set_comment(begin, f"{comment} (loop begin)")
    set_comment(meta, f"{comment} (loop metadata: iteration, numiterations)")
    set_comment(end, comment)
    for node in (begin, meta, end):
        try:
            node.moveToGoodPosition()
        except hou.Error:
            pass
    if display:
        end.setDisplayFlag(True)
        end.setRenderFlag(True)

    result = report(end, before)
    result["loop"] = {
        "kind": kind,
        "begin": begin.path(),
        "end": end.path(),
        "metadata": meta.path(),
        "iterations": _iteration_count(meta),
    }
    if kind == "pieces":
        result["loop"]["piece"] = {
            "class": piece_class,
            "attrib": attrib if use_attrib else None,
        }
    notes.append(
        f"몸통이 비어 있습니다. SOP 툴에 path={begin.path()} 를 주어 몸통을 만들고, "
        f"마지막 노드를 connect_nodes 로 {end.path()} 의 입력 0 에 이은 뒤 "
        f"sop_report 로 {end.path()} 를 확인하세요. 반복 번호는 "
        f'detail("../{meta.name()}", "iteration") 로 읽습니다.'
    )
    result["notes"] = notes
    return result


def _piece_attrib(
    geo: hou.Geometry,
    kind: str,
    piece_attrib: str | None,
    piece_class: str,
    notes: list[str],
) -> tuple[bool, str]:
    """pieces 루프가 쓸 어트리뷰트. 노드를 만들기 전에 검사한다."""
    if kind != "pieces":
        if piece_attrib:
            notes.append("piece_attrib 는 kind='pieces' 에서만 씁니다. 무시했습니다.")
        return False, ""

    find = geo.findPrimAttrib if piece_class == "prim" else geo.findPointAttrib
    listing = geo.primAttribs if piece_class == "prim" else geo.pointAttribs
    if piece_attrib:
        if find(piece_attrib) is None:
            existing = ", ".join(a.name() for a in listing()) or "(없음)"
            raise ValueError(
                f"{piece_class} 어트리뷰트 {piece_attrib!r} 가 입력에 없습니다. "
                f"있는 {piece_class} 어트리뷰트: {existing}. 덩어리별로 돌리려면 "
                f"connectivity 노드로 class 어트리뷰트를 먼저 만드세요."
            )
        return True, piece_attrib
    if piece_class == "prim" and find("name") is not None:
        notes.append("piece_attrib 를 생략해 prim 어트리뷰트 name 으로 조각을 나눴습니다.")
        return True, "name"
    notes.append(
        f"조각을 나눌 어트리뷰트가 없어 {piece_class} 하나하나가 조각입니다. 붙은 "
        f"덩어리별로 돌리려면 connectivity 로 class 를 만들고 piece_attrib='class' 를 주세요."
    )
    return False, ""


def _iteration_count(meta: hou.SopNode) -> int | None:
    """메타데이터 노드가 보고하는 전체 반복 수. 읽지 못하면 None."""
    try:
        meta.cook(force=True)
        geo = meta.geometry()
        if geo is not None and geo.findGlobalAttrib("numiterations") is not None:
            return int(geo.attribValue("numiterations"))
    except hou.Error:
        pass
    return None
