"""Takes: create, switch, delete, and choose which parameters a take overrides.

A take is a device that keeps variations of parameter values apart. When making a "day version"
and a "night version" of the same scene, splitting takes instead of duplicating nodes means only
the parameters that differ are remembered separately.

Only parameters **included** in a take move separately in that take. Those not included
share the same value across all takes. So after creating a take, you must decide
what to include - `take_include` does that.

Switching takes changes many parameter values in the scene at once, so it is
wrapped in `@undoable`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/Take.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

MAX_PARMS = 100


def _require_take(name: str) -> hou.Take:
    take = hou.takes.findTake(name)
    if take is None:
        available = ", ".join(t.name() for t in _all_takes(hou.takes.rootTake()))
        raise ValueError(
            f"No such take: {name!r}. Existing takes: {available}"
        )
    return take


def _all_takes(take: hou.Take) -> list[hou.Take]:
    """Flatten the take tree."""
    out = [take]
    for child in take.children():
        out.extend(_all_takes(child))
    return out


def _require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _describe(take: hou.Take) -> dict[str, Any]:
    parent = take.parent()
    return {
        "name": take.name(),
        "path": take.path(),
        "parent": parent.name() if parent is not None else None,
        "current": bool(take.isCurrent()),
        "children": [c.name() for c in take.children()],
        "parm_count": len(take.parmTuples()),
    }


@tool()
def list_takes(name: str | None = None) -> dict[str, Any]:
    """List the scene's takes and which one is current. With name, show the parameters that take includes.

    If a parameter value is not what you expect, first check whether you are in a different
    take. If switching takes does not change a value, that parameter is not included in the
    take: confirm with name, then include it with `take_include`.

    Args:
        name: Take name. If given, returns the parameters (node, name, value) included in that take.
    """
    if name:
        return _includes(name)
    root = hou.takes.rootTake()
    current = hou.takes.currentTake()
    takes = _all_takes(root)
    return {
        "current": current.name(),
        "root": root.name(),
        "count": len(takes),
        "takes": [_describe(t) for t in takes],
    }


@tool()
@undoable("Create take")
def create_take(
    name: str, parent: str | None = None, set_current: bool = True
) -> dict[str, Any]:
    """Create a take.

    It branches from a parent take, so changes made in the parent also apply to the child.
    If parent is omitted, it is created under the current take.

    A new take includes no parameters yet, so nothing varies independently. Use
    `take_include` to choose what to change separately in this take.

    The name is stored in the scene file and shown in the Houdini UI, so write it in English.

    Args:
        name: New take name, in English. E.g. "night_lighting"
        parent: Parent take name. Default: the current take.
        set_current: Switch to this take after creating it.
    """
    if not name or not name.strip():
        raise ValueError("name is empty.")
    name = name.strip()
    if hou.takes.findTake(name) is not None:
        raise ValueError(f"A take with this name already exists: {name!r}. Use another name.")

    base = _require_take(parent) if parent else hou.takes.currentTake()
    try:
        take = base.addChildTake(name)
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not create take {name!r}. ({exc})") from exc
    if set_current:
        hou.takes.setCurrentTake(take)
    return {**_describe(take), "created_under": base.name()}


@tool()
@undoable("Set current take")
def set_current_take(name: str) -> dict[str, Any]:
    """Switch the current take.

    The values of the parameters included in that take change all at once. To return to
    the default take, pass the root name from `list_takes` (usually "Main").

    Args:
        name: Name of the take to switch to.
    """
    take = _require_take(name)
    was = hou.takes.currentTake().name()
    hou.takes.setCurrentTake(take)
    return {"was": was, "current": hou.takes.currentTake().name(), **_describe(take)}


@tool()
@undoable("Delete take")
def delete_take(name: str, recurse: bool = False) -> dict[str, Any]:
    """Delete a take. Parameter values that existed only in that take are lost.

    The default (root) take cannot be deleted. If the take has children, recurse must be
    set, so nothing disappears unnoticed.

    Args:
        name: Name of the take to delete.
        recurse: Also delete child takes.
    """
    take = _require_take(name)
    root = hou.takes.rootTake()
    if take.path() == root.path():
        raise ValueError(
            f"The default take ({root.name()}) cannot be deleted. Delete another take."
        )

    children = [c.name() for c in take.children()]
    if children and not recurse:
        raise ValueError(
            f"{name!r} has {len(children)} child takes: "
            f"{', '.join(children)}. Pass recurse=True to delete them too."
        )

    if take.isCurrent():
        # The active take cannot be deleted. Step out of it first.
        hou.takes.setCurrentTake(root)
    removed = [t.name() for t in _all_takes(take)]
    take.destroy()
    return {
        "deleted": removed,
        "count": len(removed),
        "current": hou.takes.currentTake().name(),
    }


@tool()
@undoable("Include parameters in take")
def take_include(
    name: str, path: str, parms: list[str] | None = None, include: bool = True
) -> dict[str, Any]:
    """Choose which parameters vary independently in this take.

    Parameters not included share one value across all takes. To give a different value
    in this take only, include the parameter first.

    If parms is omitted, **all parameters that differ from their default** on that node are
    included. This is handy for putting a node whose values are already set into a take.

    Vector parameters are included as whole tuples: including only `tx` also includes
    `tx/ty/tz`. This is how Houdini handles them.

    Args:
        name: Take name.
        path: Node path.
        parms: Parameter names to include. Default: all non-default parameters.
        include: If False, remove the parameters from the take instead.
    """
    take = _require_take(name)
    node = _require_node(path)

    if parms:
        tuples = []
        for parm_name in parms:
            parm_tuple = node.parmTuple(parm_name)
            if parm_tuple is None:
                parm = node.parm(parm_name)
                parm_tuple = parm.tuple() if parm is not None else None
            if parm_tuple is None:
                raise ValueError(
                    f"{path} has no such parameter: {parm_name}. "
                    f"Check the name with list_parms."
                )
            tuples.append(parm_tuple)
    else:
        tuples = [
            parm.tuple()
            for parm in node.parms()
            if not parm.isAtDefault() and parm.tuple() is not None
        ]
        # A vector yields the same tuple for each component, so remove duplicates.
        tuples = list({t.name(): t for t in tuples}.values())

    if not tuples:
        raise ValueError(
            f"{path} has no parameters to include. If none differ from their defaults, "
            f"pass them explicitly via parms."
        )

    changed = []
    for parm_tuple in tuples:
        if include:
            take.addParmTuple(parm_tuple)
        else:
            take.removeParmTuple(parm_tuple)
        changed.append(parm_tuple.name())

    return {
        "take": take.name(),
        "path": node.path(),
        "included" if include else "removed": changed,
        "take_parm_count": len(take.parmTuples()),
    }


def _includes(name: str) -> dict[str, Any]:
    """Parameters this take holds."""
    take = _require_take(name)
    entries: list[dict[str, Any]] = []
    for parm_tuple in take.parmTuples():
        node = parm_tuple.node()
        entries.append(
            {
                "node": node.path(),
                "comment": node.comment(),
                "parm": parm_tuple.name(),
                "components": [p.name() for p in parm_tuple],
                "value": list(parm_tuple.eval()),
            }
        )
        if len(entries) >= MAX_PARMS:
            break

    return {
        **_describe(take),
        "parms": entries,
        "truncated": len(take.parmTuples()) > MAX_PARMS,
    }
