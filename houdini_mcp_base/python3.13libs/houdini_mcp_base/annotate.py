"""Make a network readable for people: node color, shape and position, network boxes and sticky notes.

결과(지오메트리·렌더)에는 영향이 없다. 나중에 씬을 여는 사람이 그래프를 읽게 하는 것이 목적이다 -
노드 코멘트(노드를 만들 때 강제한다)가 노드 하나를 설명한다면, 네트워크 박스는 노드 묶음의 역할을,
스티키 노트는 그래프 한 부분의 사정(미완성, 손대지 말 것)을 적는다. 박스 제목과 노트 텍스트는 씬에
저장되므로 영어로 쓴다. 읽기는 info.network_graph 와 analyze.network_overview 가 한다(_common 의
network_annotations).

Houdini 22.0.368 실측:

- 박스·노트는 노드처럼 경로가 있다(`/obj/geo1/__netbox1`, `__stickynote1`). `parent.item(name)` 과
  `hou.item(path)` 가 노드·노트·박스를 모두 찾는다. 이름이 겹치면 Houdini 가 뒤에 숫자를 붙인다.
- 박스를 지워도 안의 노드는 남는다. 박스는 안의 항목이 밖으로 움직이면 넓어지지만 줄지는 않는다 -
  fitAroundContents 로 다시 맞춘다.
- 새 노트는 2.5 x 2.5, Houdini 노란색이고 텍스트에 맞춰 크기가 바뀌지 않는다. 그래서 텍스트 길이로
  크기를 잡는다(`_note_size` - 글자 폭은 GUI 기본 글꼴 기준의 어림값).
- Undo 그룹 하나로 만든 박스·노트는 Undo 한 번에 함께 사라진다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/NetworkBox.html,
https://www.sidefx.com/docs/houdini/hom/hou/StickyNote.html
"""

from __future__ import annotations

import math
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import item_rect, require

MAX_NOTE_TEXT = 4000
"""노트 텍스트 상한. 긴 설명은 노드 코멘트나 문서로 보낸다."""

NOTE_GAP = 0.5
"""노트와 이웃 항목 사이 간격(네트워크 단위)."""

_CHAR_WIDTH = 0.11
_LINE_HEIGHT = 0.26
_NOTE_PADDING = 0.4
_NOTE_WIDTH = (2.5, 6.0)
_NOTE_HEIGHT = (1.0, 15.0)
"""노트 크기 어림값. 글자 폭·줄 높이는 GUI 기본 글꼴에서 눈으로 맞춘 값이다 - hython 에서는 글꼴을
잴 수 없다. 최소 폭은 Houdini 기본 노트(2.5)와 같다."""

_MAX_PLACEMENT_TRIES = 50


# ---- 공통 --------------------------------------------------------------------


def _network(path: str) -> hou.Node:
    """박스·노트를 담을 네트워크. 네트워크가 아닌 노드(box SOP 등)면 부모를 쓰라고 알린다."""
    node = require(path, "Pass the network that holds the nodes, e.g. /obj/geo1.")
    if not node.isNetwork():
        parent = node.parent()
        hint = f" Use its parent {parent.path()}." if parent is not None else ""
        raise ValueError(f"{node.path()} is not a network, so it cannot hold boxes or notes.{hint}")
    return node


def _item(network: hou.Node, ref: str) -> Any:
    """노드·노트·박스를 이름(network 안) 또는 경로로 찾는다. 다른 네트워크의 것은 거절한다."""
    item = hou.item(ref) if ref.startswith("/") else network.item(ref)
    if item is None:
        raise ValueError(
            f"No node, sticky note or network box {ref!r} in {network.path()}. "
            f"Check the names with network_graph({network.path()!r})."
        )
    owner = item.parent()
    if owner is None or owner.path() != network.path():
        where = owner.path() if owner is not None else "nowhere"
        raise ValueError(
            f"{item.path()} is in {where}, not in {network.path()}. A box or note only works with "
            f"items of its own network."
        )
    return item


def _color(color: list[float] | None) -> hou.Color | None:
    if color is None:
        return None
    if len(color) != 3 or not all(isinstance(c, (int, float)) and 0.0 <= c <= 1.0 for c in color):
        raise ValueError(f"color must be three RGB values between 0 and 1, e.g. [0.3, 0.4, 0.6]: {color}")
    return hou.Color(tuple(float(c) for c in color))


def _rgb(item: Any) -> list[float]:
    return [round(c, 3) for c in item.color().rgb()]


# ---- 노드 모양 ---------------------------------------------------------------


def _node_shapes() -> list[str] | None:
    """네트워크 에디터가 아는 노드 모양 이름. UI 가 없으면 None."""
    if not hou.isUIAvailable():
        return None
    for tab in hou.ui.paneTabs():
        if tab.type() == hou.paneTabType.NetworkEditor:
            try:
                return list(tab.nodeShapes())
            except hou.Error:
                return None
    return None


@tool()
@undoable("Set node appearance")
def set_node_appearance(
    path: str,
    color: list[float] | None = None,
    position: list[float] | None = None,
    shape: str | None = None,
) -> dict[str, Any]:
    """Set a node's color, position and shape in the network view.

    Use it to make the graph readable for people; it does not affect the resulting
    geometry. A wrong shape name is refused with the list of shapes the network editor
    knows (GUI session). To group nodes by purpose use set_network_box; to leave an
    explanation use set_sticky_note.

    Args:
        path: Node path.
        color: Three RGB values in 0-1. E.g. [0.9, 0.3, 0.3].
        position: Two network-view coordinates. E.g. [3.0, -2.0].
        shape: Node shape name. E.g. circle, oval, rect, bulge, cloud.
    """
    node = require(path)
    changed: dict[str, Any] = {}

    tint = _color(color)
    if tint is not None:
        node.setColor(tint)
        changed["color"] = list(color or [])

    if position is not None:
        if len(position) != 2:
            raise ValueError(f"position must be two values: {position}")
        node.setPosition(hou.Vector2(tuple(position)))
        changed["position"] = list(position)

    if shape is not None:
        known = _node_shapes()
        if known is not None and shape not in known:
            raise ValueError(f"No such node shape: {shape!r}. Available: {', '.join(known)}")
        try:
            node.setUserData("nodeshape", shape)
        except hou.OperationFailed as exc:
            raise ValueError(f"Could not change the shape: {shape} ({exc})") from exc
        changed["shape"] = shape
        if known is None:
            changed["shape_note"] = "No UI available, so the shape name was not validated."

    if not changed:
        raise ValueError("Pass at least one of color, position, shape.")
    return {"path": node.path(), **changed}


# ---- 네트워크 박스 -------------------------------------------------------------


def _box_entry(box: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "name": box.name(),
        "path": box.path(),
        "title": box.comment(),
        "items": [item.name() for item in box.items()],
        "color": _rgb(box),
    }
    if box.isMinimized():
        entry["minimized"] = True
    return entry


def _find_box(network: hou.Node, name: str) -> Any:
    box = network.findNetworkBox(name)
    if box is None:
        boxes = [f"{b.name()} ({b.comment()!r})" for b in network.networkBoxes()]
        raise ValueError(
            f"No network box {name!r} in {network.path()}. Boxes there: {', '.join(boxes) or 'none'}. "
            f"Omit name to create a new box."
        )
    return box


@tool()
@undoable("Set network box")
def set_network_box(
    parent: str,
    title: str | None = None,
    items: list[str] | None = None,
    name: str | None = None,
    color: list[float] | None = None,
    minimized: bool | None = None,
    remove: bool = False,
) -> dict[str, Any]:
    """Wrap nodes in a titled network box, or change or remove an existing box.

    A network box shows people which nodes belong together and why ("Wall body",
    "Window cutters"). The title is the box's comment, stored in the scene, so write it in
    English. network_graph and network_overview list the boxes of a network. When you build
    the nodes in the same call, create_network(box=...) draws the box for you.

    - Create: omit `name`; give `title` and `items`. The box fits around the items.
    - Change: give `name`. `title`, `color` and `minimized` change only what you pass;
      `items` are added and the box fits around everything it holds.
    - Remove: `name` and `remove=True`. The nodes inside stay.

    Args:
        parent: The network the box is in, e.g. /obj/geo1.
        title: Box title in English, e.g. "Wall body". Required when creating.
        items: Nodes (names in parent, or paths), sticky notes or other boxes (names) to put
            in the box.
        name: An existing box's name from network_graph, e.g. __netbox1. Omit to create a box.
        color: Three RGB values in 0-1, e.g. [0.3, 0.4, 0.6].
        minimized: True collapses the box to its title bar, False opens it.
        remove: Delete the box given by name. Its contents stay.
    """
    network = _network(parent)
    tint = _color(color)
    members = [_item(network, ref) for ref in (items or [])]

    if remove:
        if not name:
            raise ValueError("remove=True needs the name of the box to delete (see network_graph).")
        if title is not None or items or color is not None or minimized is not None:
            raise ValueError("remove=True deletes the box; leave title, items, color and minimized out.")
        box = _find_box(network, name)
        removed = _box_entry(box)
        box.destroy()
        return {"parent": network.path(), "removed": removed}

    if name:
        box = _find_box(network, name)
        if title is None and not members and tint is None and minimized is None:
            raise ValueError("Pass at least one of title, items, color, minimized, or remove=True.")
    else:
        if not title or not title.strip():
            raise ValueError('title is empty. Give the box a title in English, e.g. "Wall body".')
        if not members:
            raise ValueError(
                'items is empty. Name the nodes to wrap, e.g. ["wall_body", "wall_bevel"]; an empty '
                "box has nothing to fit around."
            )
        box = network.createNetworkBox()

    if title is not None:
        if not title.strip():
            raise ValueError("title is empty. Give a title in English, or leave title out to keep it.")
        box.setComment(title.strip())
    for member in members:
        if member.path() != box.path():
            box.addItem(member)
    if members:
        box.fitAroundContents()
    if tint is not None:
        box.setColor(tint)
    if minimized is not None:
        box.setMinimized(minimized)
    return {"parent": network.path(), "created": not name, **_box_entry(box)}


# ---- 스티키 노트 ---------------------------------------------------------------


def _note_size(text: str) -> tuple[float, float]:
    """텍스트가 다 보이는 노트 크기(어림). 가장 긴 줄로 폭을 정하고 넘치는 줄은 접는다."""
    lines = text.split("\n")
    longest = max((len(line) for line in lines), default=0)
    width = min(max(longest * _CHAR_WIDTH + _NOTE_PADDING, _NOTE_WIDTH[0]), _NOTE_WIDTH[1])
    per_line = max(1, int((width - _NOTE_PADDING) / _CHAR_WIDTH))
    rows = sum(max(1, math.ceil(len(line) / per_line)) for line in lines)
    height = min(max(rows * _LINE_HEIGHT + _NOTE_PADDING, _NOTE_HEIGHT[0]), _NOTE_HEIGHT[1])
    return width, height


def _overlaps(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place(network: hou.Node, note: Any, near: Any | None) -> None:
    """near 의 오른쪽, 위를 맞춰 놓는다. 다른 항목과 겹치면 그 항목 오른쪽으로 비켜 간다.

    near 를 담은 박스는 장애물로 보지 않는다 - 박스 안 노드 옆의 노트가 박스 배경 위에
    놓이는 것은 괜찮다. near 가 없으면 네트워크의 모든 항목 오른쪽 위에 놓는다.
    """
    width, height = note.size()[0], note.size()[1]
    others = [item for item in network.allItems() if item.path() != note.path()]
    holders = set()
    if near is not None:
        holder = near.parentNetworkBox()
        while holder is not None:
            holders.add(holder.path())
            holder = holder.parentNetworkBox()
    obstacles = [item_rect(item) for item in others if item.path() not in holders]

    if near is not None:
        _x0, _y0, x1, y1 = item_rect(near)
        x, top = x1 + NOTE_GAP, y1
    elif obstacles:
        x = max(rect[2] for rect in obstacles) + NOTE_GAP * 2
        top = max(rect[3] for rect in obstacles)
    else:
        x, top = 0.0, height
    for _ in range(_MAX_PLACEMENT_TRIES):
        rect = (x, top - height, x + width, top)
        blocking = [other for other in obstacles if _overlaps(rect, other)]
        if not blocking:
            break
        x = max(other[2] for other in blocking) + NOTE_GAP
    note.setPosition(hou.Vector2(x, top - height))


def _note_entry(note: Any) -> dict[str, Any]:
    return {
        "name": note.name(),
        "path": note.path(),
        "text": note.text(),
        "position": [round(c, 3) for c in note.position()],
        "size": [round(c, 3) for c in note.size()],
        "color": _rgb(note),
    }


def _find_note(network: hou.Node, name: str) -> Any:
    note = network.findStickyNote(name)
    if note is None:
        notes = [n.name() for n in network.stickyNotes()]
        raise ValueError(
            f"No sticky note {name!r} in {network.path()}. Notes there: {', '.join(notes) or 'none'}. "
            f"Omit name to create a new note."
        )
    return note


@tool()
@undoable("Set sticky note")
def set_sticky_note(
    parent: str,
    text: str | None = None,
    name: str | None = None,
    near: str | None = None,
    color: list[float] | None = None,
    remove: bool = False,
) -> dict[str, Any]:
    """Put a sticky note in a network, or change or remove an existing one.

    A note tells the people who open the scene later what a part of the graph does, what is
    unfinished, or what must not be touched. The text is stored in the scene, so write it in
    English. network_graph and network_overview list the notes of a network, including the
    ones the user left - read them before changing that part of the graph.

    - Create: omit `name`; give `text`. The note is sized to the text and placed to the
      right of `near` (or of everything in the network) without covering other items.
    - Change: give `name`. `text` (resized to fit), `color` and `near` (moves it) change
      only what you pass.
    - Remove: `name` and `remove=True`.

    Args:
        parent: The network the note is in, e.g. /obj/geo1.
        text: Note text in English. Required when creating. Line breaks are kept.
        name: An existing note's name from network_graph, e.g. __stickynote1. Omit to
            create a note.
        near: Node (name in parent, or path), sticky note or network box to put the note beside.
        color: Background as three RGB values in 0-1. Default: Houdini's yellow.
        remove: Delete the note given by name.
    """
    network = _network(parent)
    tint = _color(color)
    anchor = _item(network, near) if near else None
    if text is not None:
        if not text.strip():
            raise ValueError("text is empty. Write the note in English, or leave text out to keep it.")
        if len(text) > MAX_NOTE_TEXT:
            raise ValueError(
                f"text has {len(text)} characters; a note holds at most {MAX_NOTE_TEXT}. Shorten it or "
                f"split it into several notes."
            )

    if remove:
        if not name:
            raise ValueError("remove=True needs the name of the note to delete (see network_graph).")
        if text is not None or near or color is not None:
            raise ValueError("remove=True deletes the note; leave text, near and color out.")
        note = _find_note(network, name)
        removed = _note_entry(note)
        note.destroy()
        return {"parent": network.path(), "removed": removed}

    if name:
        note = _find_note(network, name)
        if text is None and anchor is None and tint is None:
            raise ValueError("Pass at least one of text, near, color, or remove=True.")
    else:
        if text is None:
            raise ValueError("text is empty. Write the note in English, e.g. \"WIP: windows not cut yet\".")
        note = network.createStickyNote()

    if text is not None:
        note.setText(text)
        note.setSize(hou.Vector2(*_note_size(text)))
    if tint is not None:
        note.setColor(tint)
    if not name or anchor is not None:
        _place(network, note, anchor)
    return {"parent": network.path(), "created": not name, **_note_entry(note)}
