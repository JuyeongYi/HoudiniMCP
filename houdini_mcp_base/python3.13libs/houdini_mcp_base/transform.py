"""OBJ node transforms and hierarchy: read/set transform and pivot, parent and unparent.

An OBJ node has its own transform. But the question "where is this node" has several
answers. The differences confirmed by measurement are as follows.

| What | What it holds |
|---|---|
| `worldTransform()` | The final position accumulated through the parent chain. What you see in the viewport |
| `parmTransform()` | Only the t/r/s parameters. Ignores the parent |
| `localTransform()` | parmTransform multiplied by the pre-transform |
| `preTransform()` | The hidden transform not visible in the parameters. "Clean Transform" accumulates here |

Put tx=5 on the parent and look at the child: world's translate is [5,0,0] but
parm/local is [0,0,0]. **Moving the parent leaves the child's parameters unchanged.**
If you are unsure which to fix, look at all four with `get_transform` and then decide.

It does not return a `hou.Matrix4` as is. Sixteen numbers are unreadable, so it is
decomposed into t/r/s with `explode()`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/ObjNode.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

SPACES = ("world", "parm", "local", "pre")

# t/r/s parameter names. OBJ nodes all use these names.
PARM_TRIPLES = {
    "translate": ("tx", "ty", "tz"),
    "rotate": ("rx", "ry", "rz"),
    "scale": ("sx", "sy", "sz"),
    "pivot": ("px", "py", "pz"),
    "pivot_rotate": ("prx", "pry", "prz"),
}


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _require_transformable(path: str) -> hou.Node:
    """Check that the node has a transform. Passing a SOP by mistake is common."""
    node = _require(path)
    if getattr(node, "worldTransform", None) is None:
        raise ValueError(
            f"{path} has no transform. Pass an OBJ node path. "
            f"(This node is a {node.type().category().name()} node. To move SOP geometry, "
            f"use a transform SOP or pass its parent OBJ.)"
        )
    return node


def _explode(matrix: hou.Matrix4) -> dict[str, list[float]]:
    """Decompose a matrix into t/r/s. Sixteen numbers are unreadable for people and models alike."""
    try:
        parts = matrix.explode()
    except hou.OperationFailed as exc:
        # A singular matrix cannot be decomposed. Say so.
        raise ValueError(
            f"Could not decompose the transform matrix into t/r/s ({exc}). A scale may be 0 "
            f"or the matrix may be singular."
        ) from exc
    return {key: [v[0], v[1], v[2]] for key, v in parts.items()}


def _parm_values(node: hou.Node) -> dict[str, list[float]]:
    """t/r/s/pivot parameter values. So that what needs fixing is immediately visible."""
    out: dict[str, list[float]] = {}
    for key, names in PARM_TRIPLES.items():
        parms = [node.parm(name) for name in names]
        if all(parm is not None for parm in parms):
            out[key] = [parm.eval() for parm in parms]
    return out


def _set_triple(node: hou.Node, key: str, values: list[float]) -> list[str]:
    """Set the three t/r/s components. Returns the names of the parameters set."""
    names = PARM_TRIPLES[key]
    if len(values) != 3:
        raise ValueError(f"{key} needs exactly three values: {values}")
    applied = []
    for name, value in zip(names, values):
        parm = node.parm(name)
        if parm is None:
            raise ValueError(
                f"{node.path()} has no {name} parameter. "
                f"This node does not support {key}."
            )
        parm.set(float(value))
        applied.append(name)
    return applied


@tool()
def get_transform(path: str) -> dict[str, Any]:
    """Read a node's transform in all four spaces.

    Look at all four together to decide which one to edit.

      - `world`: final position accumulated through the parent chain (what the viewport shows)
      - `parm`: only the t/r/s parameters, ignoring parents
      - `local`: parm multiplied by the pre-transform
      - `pre`: the hidden transform not visible in parameters

    If world and parm differ, a parent is involved. If local and parm differ, a
    pre-transform has accumulated.

    Args:
        path: OBJ node path. E.g. /obj/castle
    """
    node = _require_transformable(path)
    parent = node.parent()
    result: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "world": _explode(node.worldTransform()),
        "parm": _explode(node.parmTransform()),
        "local": _explode(node.localTransform()),
        "pre": _explode(node.preTransform()),
        "parms": _parm_values(node),
        "network_parent": parent.path() if parent is not None else None,
    }

    # The parent in the OBJ hierarchy is input 0. It is different from the network parent (/obj).
    inputs = node.inputs()
    result["transform_parent"] = inputs[0].path() if inputs and inputs[0] else None
    return result


@tool()
@undoable("Set transform")
def set_transform(
    path: str,
    translate: list[float] | None = None,
    rotate: list[float] | None = None,
    scale: list[float] | None = None,
    space: Literal["parm", "world"] = "parm",
) -> dict[str, Any]:
    """Set an OBJ node's transform (t/r/s parameters). Only the values you pass change.

    Object level only. To move geometry points add a Transform SOP (create_node with
    node_type="xform"); for a USD prim's xformOp use `set_prim_transform` (lop package).

    With space `parm` (default) the t/r/s parameters are set as given. If a parent is
    involved, the resulting position has the parent transform multiplied in.

    With space `world` you specify the **final position**: the parameters are back-computed
    to cancel the parent transform. Omitted values keep their current world value.

    Rotation is Euler angles in degrees, in Houdini's default xyz order.

    Args:
        path: OBJ node path.
        translate: Three position values. E.g. [0, 2, 0]
        rotate: Three rotation values (degrees). E.g. [0, 45, 0]
        scale: Three scale values. E.g. [1, 2, 1]
        space: parm (set the parameters as given) or world (back-compute parameters to reach the final position).
    """
    if space not in ("parm", "world"):
        raise ValueError(
            f"space must be 'parm' or 'world': {space!r}. "
            f"parm sets the parameters as given; world sets the final position."
        )
    if translate is None and rotate is None and scale is None:
        raise ValueError("Pass at least one of translate, rotate, scale.")

    node = _require_transformable(path)

    if space == "parm":
        applied: list[str] = []
        for key, values in (
            ("translate", translate),
            ("rotate", rotate),
            ("scale", scale),
        ):
            if values is not None:
                applied.extend(_set_triple(node, key, values))
        return {
            "path": node.path(),
            "applied": applied,
            "parms": _parm_values(node),
            "world": _explode(node.worldTransform()),
        }

    # world - replace only what was given relative to the current world, and rebuild the matrix.
    current = _explode(node.worldTransform())
    matrix = hou.hmath.buildTransform(
        {
            "translate": hou.Vector3(translate if translate is not None else current["translate"]),
            "rotate": hou.Vector3(rotate if rotate is not None else current["rotate"]),
            "scale": hou.Vector3(scale if scale is not None else current["scale"]),
        }
    )
    try:
        node.setWorldTransform(matrix)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not set the world transform of {path} ({exc}). It cannot be back-computed "
            f"if the parent transform is a singular matrix."
        ) from exc
    return {
        "path": node.path(),
        "space": "world",
        "parms": _parm_values(node),
        "world": _explode(node.worldTransform()),
    }


@tool()
@undoable("Set pivot")
def set_pivot(
    path: str, pivot: list[float] | None = None, pivot_rotate: list[float] | None = None
) -> dict[str, Any]:
    """Set the pivot for rotation and scale.

    If a rotated node spins around the wrong point, its pivot is at the origin. For example,
    to swing a door around its hinge, move the pivot to the hinge position.

    Moving the pivot leaves the translate, rotate and scale values unchanged. If a rotation
    is already set, the final position moves too, so check the result with `get_transform`.

    Args:
        path: OBJ node path.
        pivot: Three pivot values. E.g. [0, 0, -1]
        pivot_rotate: Three values (degrees) for the pivot's reference rotation.
    """
    if pivot is None and pivot_rotate is None:
        raise ValueError("Pass at least one of pivot or pivot_rotate.")
    node = _require_transformable(path)

    applied: list[str] = []
    if pivot is not None:
        applied.extend(_set_triple(node, "pivot", pivot))
    if pivot_rotate is not None:
        applied.extend(_set_triple(node, "pivot_rotate", pivot_rotate))

    return {
        "path": node.path(),
        "applied": applied,
        "parms": _parm_values(node),
        "world": _explode(node.worldTransform()),
    }


@tool()
@undoable("Parent node")
def parent_node(path: str, parent: str, keep_position: bool = True) -> dict[str, Any]:
    """Attach an OBJ node to another OBJ node. When the parent moves, the child follows.

    Houdini's OBJ hierarchy is the **input 0** connection. It is different from where the
    node sits in the network (under `/obj` or inside a subnet).

    If keep_position is True, the visible position stays the same after parenting: the
    parameters are back-computed to cancel the parent transform. If False, the parameters
    stay and the parent transform is applied on top, so the node moves.

    To detach, use `unparent_node`.

    Args:
        path: Path of the node to become the child.
        parent: Path of the node to become the parent.
        keep_position: Keep the visible position after parenting.
    """
    child = _require_transformable(path)
    new_parent = _require_transformable(parent)
    if child.path() == new_parent.path():
        raise ValueError(f"A node cannot be its own parent: {path}")
    # Houdini blocks cycles, but the message is unfriendly. Point it out first.
    if new_parent in child.inputAncestors():
        raise ValueError(
            f"{parent} is already below {path}. Parenting would create a cycle. "
            f"Detach it first with unparent_node."
        )

    before = child.worldTransform()
    try:
        child.setFirstInput(new_parent)
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not parent {path} to {parent}. ({exc})") from exc
    if keep_position:
        child.setWorldTransform(before)

    return {
        "path": child.path(),
        "parent": new_parent.path(),
        "parent_comment": new_parent.comment(),
        "keep_position": keep_position,
        "parms": _parm_values(child),
        "world": _explode(child.worldTransform()),
    }


@tool()
@undoable("Unparent node")
def unparent_node(path: str, keep_position: bool = True) -> dict[str, Any]:
    """Detach an OBJ node from its parent.

    Args:
        path: Path of the node to detach.
        keep_position: Keep the visible position after detaching.
    """
    child = _require_transformable(path)
    inputs = child.inputs()
    if not inputs or inputs[0] is None:
        raise ValueError(
            f"{path} has no parent. You can check with transform_parent in "
            f"get_transform."
        )

    was = inputs[0].path()
    before = child.worldTransform()
    child.setFirstInput(None)
    if keep_position:
        child.setWorldTransform(before)

    return {
        "path": child.path(),
        "was_parented_to": was,
        "keep_position": keep_position,
        "parms": _parm_values(child),
        "world": _explode(child.worldTransform()),
    }
