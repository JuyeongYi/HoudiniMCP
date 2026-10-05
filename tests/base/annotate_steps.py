"""base 시나리오의 annotate 단계: 네트워크 박스, 스티키 노트, 읽기 툴의 박스·노트, layout_children 재맞춤.

scenario.py 가 800 줄을 넘어(전역 규칙) 새 단계는 여기 둔다. hython 안에서 scenario.main() 이
자기 run / expect_error 를 넘겨 부른다 - 호출 기록과 에러 수집은 시나리오 쪽에 쌓인다.
"""

from __future__ import annotations

from typing import Any, Callable


def _rect(item: Any) -> tuple[float, float, float, float]:
    position, size = item.position(), item.size()
    return position[0], position[1], position[0] + size[0], position[1] + size[1]


def _overlaps(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def annotate_steps(hou: Any, run: Callable[..., Any], expect_error: Callable[..., str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    geo = hou.node("/obj").createNode("geo", node_name="annotate_regression")
    parent = geo.path()
    wall = geo.createNode("box", node_name="wall_body")
    bevel = geo.createNode("polybevel", node_name="wall_bevel")
    bevel.setInput(0, wall)
    tail = geo.createNode("null", node_name="OUT_wall")
    tail.setInput(0, bevel)
    geo.layoutChildren()

    # --- 만들기 -------------------------------------------------------------
    box = run("set_network_box", parent=parent, title="Wall body", items=["wall_body", bevel.path()],
              color=[0.3, 0.4, 0.6])
    note = run("set_sticky_note", parent=parent, near="OUT_wall",
               text="WIP: windows are not cut yet.\nDo not move OUT_wall; the export reads it.")
    out["annotate_created"] = {
        "box": {key: box.get(key) for key in ("created", "title", "items", "color")} if box else None,
        "note_text": note.get("text") if note else None,
        "note_size": note.get("size") if note else None,
    }
    if note:
        placed = geo.findStickyNote(note["name"])
        others = [item for item in geo.allItems() if item.path() != placed.path()]
        out["annotate_note_overlaps"] = [o.name() for o in others if _overlaps(_rect(placed), _rect(o))]
        out["annotate_note_right_of_anchor"] = _rect(placed)[0] >= _rect(tail)[2]

    # --- 읽기: network_graph / network_overview 가 박스와 노트를 싣는다 ---------------
    graph = run("network_graph", path=parent)
    overview = run("network_overview", path=parent)
    out["annotate_graph"] = {
        "boxes": [(b["title"], sorted(b["items"])) for b in (graph or {}).get("network_boxes", [])],
        "notes": [(n["text"].splitlines()[0], n.get("near")) for n in (graph or {}).get("sticky_notes", [])],
    }
    out["annotate_overview"] = {
        "boxes": [b["title"] for b in (overview or {}).get("network_boxes", [])],
        "notes": len((overview or {}).get("sticky_notes", [])),
    }

    # --- 고치기 -------------------------------------------------------------
    if box and note:
        changed = run("set_network_box", parent=parent, name=box["name"], title="Wall body, beveled",
                      items=[note["name"]], minimized=True)
        out["annotate_box_changed"] = (
            {key: changed.get(key) for key in ("created", "title", "items", "minimized")} if changed else None
        )
        retexted = run("set_sticky_note", parent=parent, name=note["name"], text="Windows are cut now.")
        out["annotate_note_changed"] = retexted.get("text") if retexted else None
        laid = run("layout_children", path=parent)
        out["annotate_layout_refit"] = (laid or {}).get("network_boxes_refit")

    # --- 실패는 다음에 무엇을 할지 알려 준다 ----------------------------------------
    expect_error("annotate_box_no_title", "set_network_box", parent=parent, items=["wall_body"])
    expect_error("annotate_box_bad_item", "set_network_box", parent=parent, title="Nope", items=["nope"])
    expect_error("annotate_box_bad_name", "set_network_box", parent=parent, name="__netbox99", title="x")
    expect_error("annotate_note_not_network", "set_sticky_note", parent=wall.path(), text="x")
    other = hou.node("/obj").createNode("geo", node_name="annotate_other")
    stranger = other.createNode("null", node_name="stranger")
    expect_error("annotate_box_other_network", "set_network_box", parent=parent, title="Mixed",
                 items=[stranger.path()])

    # --- 지우기: 박스를 지워도 안의 노드는 남는다 --------------------------------------
    if box and note:
        run("set_sticky_note", parent=parent, name=note["name"], remove=True)
        run("set_network_box", parent=parent, name=box["name"], remove=True)
        out["annotate_removed"] = {
            "boxes_left": len(geo.networkBoxes()),
            "notes_left": len(geo.stickyNotes()),
            "nodes_kept": sorted(child.name() for child in geo.children()),
        }
    return out
