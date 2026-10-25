"""Make a network readable for people: node color, shape and position, network boxes and sticky notes.

This does not affect results (geometry, renders). The goal is to let whoever opens the scene later read the graph -
if a node comment (enforced when creating a node) explains one node, a network box describes the role of a group
of nodes, and a sticky note records the circumstances of a part of the graph (unfinished, do not touch). Box
titles and note text are saved in the scene, so they are written in English. Reading is done by
info.network_graph and analyze.network_overview (network_annotations in _common).

Measured on Houdini 22.0.368:

- Boxes and notes have paths like nodes (`/obj/geo1/__netbox1`, `__stickynote1`). `parent.item(name)` and
  `hou.item(path)` find nodes, notes and boxes alike. If names collide, Houdini appends a number.
- Deleting a box leaves the nodes inside. A box widens when an item inside moves outside but does not shrink -
  refit it with fitAroundContents.
- A new note is 2.5 x 2.5, Houdini yellow, and does not resize to fit its text. So the size is
  set from the text length (`_note_size` - the character width is an estimate based on the GUI default font).
- Boxes and notes made in one Undo group disappear together with one Undo.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/NetworkBox.html,
https://www.sidefx.com/docs/houdini/hom/hou/StickyNote.html
"""

from __future__ import annotations

import math
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import item_rect, require

MAX_NOTE_TEXT = 4000
"""Upper limit on note text. Send long explanations to node comments or documents."""

NOTE_GAP = 0.5
"""Gap between a note and neighboring items (network units)."""

_CHAR_WIDTH = 0.11
_LINE_HEIGHT = 0.26
_NOTE_PADDING = 0.4
_NOTE_WIDTH = (2.5, 6.0)
_NOTE_HEIGHT = (1.0, 15.0)
"""Estimated note size. Character width and line height are values tuned by eye with the GUI default font - fonts
cannot be measured in hython. The minimum width equals the Houdini default note (2.5)."""

_MAX_PLACEMENT_TRIES = 50


# ---- Common ------------------------------------------------------------------


def _network(path: str) -> hou.Node:
    """Network that holds boxes and notes. If the node is not a network (box SOP etc.), say to use its parent."""
    node = require(path, "Pass the network that holds the nodes, e.g. /obj/geo1.")
    if not node.isNetwork():
        parent = node.parent()
        hint = f" Use its parent {parent.path()}." if parent is not None else ""
        raise ValueError(f"{node.path()} is not a network, so it cannot hold boxes or notes.{hint}")
    return node


def _item(network: hou.Node, ref: str) -> Any:
    """Find a node, note or box by name (inside network) or by path. Items of another network are refused."""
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


# ---- Node shape --------------------------------------------------------------


def _node_shapes() -> list[str] | None:
    """Node shape names the network editor knows. None if there is no UI."""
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


# ---- Network box -------------------------------------------------------------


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


# ---- Sticky note -------------------------------------------------------------


def _note_size(text: str) -> tuple[float, float]:
    """Estimated note size that shows all the text. The longest line sets the width and overflowing lines wrap."""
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
    """Place at the right of near, with the top aligned. If it overlaps another item, step aside to its right.

    The box that contains near is not treated as an obstacle - a note next to a node inside a box
    may sit on the box background. If near is absent, place it at the upper right of all items in the network.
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
