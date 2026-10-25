"""Modify parameters themselves rather than values: spare parms, links, locks, revert, buttons, ramps.

The `parms` module only reads and `set_parms` (edit) only sets values. This is what lies in
between that did not exist - attach a new parameter that is missing, tie two parameters together,
lock one against accidental change, revert to default, press a button, set a ramp.

The list of spare parameters is given by `list_parms(spare_only=True)`.

Building parameter templates lives in the `parmtemplate` helper. The `houdini_mcp_hda`
pack uses the same helper when it assembles an HDA interface.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/Parm.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import messages, ramp_keys
from .parmtemplate import build_parm_template, component_names, describe_parm_template


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _require_parm(path: str, name: str) -> hou.Parm:
    """Find one parameter. Points out the case where a whole vector was passed."""
    node = _require(path)
    parm = node.parm(name)
    if parm is not None:
        return parm
    tuple_parm = node.parmTuple(name)
    if tuple_parm is not None:
        components = ", ".join(p.name() for p in tuple_parm)
        raise ValueError(
            f"{name!r} is a vector parameter. Use a component name: {components}"
        )
    raise ValueError(
        f"{path} has no parameter {name}. "
        f"Check the names with list_parms."
    )


@tool()
@undoable("Add spare parameter")
def add_spare_parm(
    path: str,
    kind: Literal[
        "float", "int", "string", "toggle", "menu", "button", "ramp_float", "ramp_color", "separator"
    ],
    name: str,
    label: str,
    size: int = 1,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
    menu_items: list[str] | None = None,
    menu_labels: list[str] | None = None,
    string_type: Literal["regular", "file", "node", "node_list"] = "regular",
    help_text: str | None = None,
    folder: list[str] | None = None,
) -> dict[str, Any]:
    """Add a spare parameter to a node.

    Add a value the node lacks and let other parameters reference it, so changing one value
    changes many places (e.g. a control knob on a subnet). Bind it afterwards with
    `link_parms`.

    label is shown in the Houdini UI, so write English. name is the internal name used by
    expressions and `set_parms`; keep it short and lowercase.

    Adding a vector (size > 1) splits the real parameter names - `component_names` in the
    result are the names to give `set_parms`.

    Args:
        path: Node path.
        kind: float / int / string / toggle / menu / button / ramp_float /
            ramp_color / separator.
        name: Internal name, e.g. wall_height.
        label: UI label, English. E.g. "Wall Height".
        size: Component count. Only meaningful for float/int/string.
        default: Default value. For a vector pass a list or one value to fill all components.
        min_value: Slider minimum.
        max_value: Slider maximum.
        menu_items: Values to choose from when kind is menu.
        menu_labels: Display names for those values.
        string_type: For string kind: regular / file (file path) / node (node path) / node_list.
        help_text: Parameter tooltip, English.
        folder: Folder path to put it in, e.g. ["Controls"]. Created if missing.
    """
    node = _require(path)
    if node.parm(name) is not None or node.parmTuple(name) is not None:
        raise ValueError(
            f"{path} already has a parameter {name!r}. Use another name or, if it is a "
            f"spare parameter, remove it first with remove_spare_parm."
        )

    template = build_parm_template(
        kind=kind,
        name=name,
        label=label,
        size=size,
        default=default,
        min_value=min_value,
        max_value=max_value,
        menu_items=menu_items,
        menu_labels=menu_labels,
        string_type=string_type,
        help_text=help_text,
    )

    try:
        node.addSpareParmTuple(
            template, in_folder=tuple(folder or ()), create_missing_folders=True
        )
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not add {name!r} to {path}. ({exc}) "
            f"Check that this node accepts spare parameters."
        ) from exc

    names = component_names(template)
    return {
        "path": node.path(),
        "template": describe_parm_template(template),
        "component_names": names,
        "folder": list(folder or ()),
        "spare_count": len(node.spareParms()),
    }


@tool()
@undoable("Remove spare parameter")
def remove_spare_parm(path: str, name: str) -> dict[str, Any]:
    """Remove a spare parameter. Only spare parameters can be removed, not the node's built-in ones.

    Args:
        path: Node path.
        name: Parameter to remove. For a vector give the tuple name.
    """
    node = _require(path)
    spare_names = {p.name() for p in node.spareParms()}
    if not spare_names:
        raise ValueError(f"{path} has no spare parameters.")

    parm_tuple = node.parmTuple(name)
    if parm_tuple is None:
        parm = node.parm(name)
        parm_tuple = parm.tuple() if parm is not None else None
    if parm_tuple is None:
        raise ValueError(
            f"{path} has no parameter {name}. "
            f"Current spare parameters: {', '.join(sorted(spare_names)) or 'none'}"
        )

    members = [p.name() for p in parm_tuple]
    if not any(member in spare_names for member in members):
        raise ValueError(
            f"{name!r} is a built-in parameter of {node.type().name()} and cannot be removed. "
            f"Removable: {', '.join(sorted(spare_names))}"
        )

    node.removeSpareParmTuple(parm_tuple)
    return {
        "path": node.path(),
        "removed": members,
        "spare_count": len(node.spareParms()),
    }


@tool()
@undoable("Link parameters")
def link_parms(
    source: str,
    source_parm: str,
    target: str,
    target_parm: str,
    relative: bool = True,
) -> dict[str, Any]:
    """Set an expression so the target parameter follows the source parameter.

    Lets many places share one value, e.g. inner nodes referencing a spare parameter on a
    subnet, so one edit outside changes them all.

    The default relative path keeps the link alive when both nodes are copied together. Use
    an absolute path only when it must point to the same place from anywhere in the scene.

    String parameters use `chs()`, numeric ones `ch()` - chosen automatically by type.

    Args:
        source: Path of the node providing the value.
        source_parm: Parameter name on that node.
        target: Path of the node receiving the value.
        target_parm: Parameter name on that node.
        relative: If True, use a relative path.
    """
    src = _require_parm(source, source_parm)
    dst = _require_parm(target, target_parm)
    if src.path() == dst.path():
        raise ValueError(
            f"Cannot link a parameter to itself: {src.path()}. "
            f"An expression referencing itself is circular."
        )

    src_node, dst_node = src.node(), dst.node()
    if relative:
        node_path = dst_node.relativePathTo(src_node)
    else:
        node_path = src_node.path()

    # A string cannot be read with ch(). Choose by the template type.
    is_string = src.parmTemplate().type() == hou.parmTemplateType.String
    function = "chs" if is_string else "ch"
    expression = f'{function}("{node_path}/{src.name()}")'

    try:
        dst.setExpression(expression, language=hou.exprLanguage.Hscript)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not set the expression on {dst.path()}: {expression} ({exc})"
        ) from exc

    return {
        "source": src.path(),
        "target": dst.path(),
        "expression": expression,
        "value": dst.eval(),
    }


@tool()
@undoable("Lock parameter")
def lock_parm(path: str, names: list[str], locked: bool = True) -> dict[str, Any]:
    """Lock or unlock parameters.

    A locked parameter cannot change - neither `set_parms` nor expressions take effect.
    Use it to protect values that must stay put while you experiment elsewhere.

    This is not freezing the whole node; to freeze a node's cook result use `set_node_lock`.

    Args:
        path: Node path.
        names: Parameter names; for vectors use component names. E.g. ["tx", "ty"].
        locked: True to lock, False to unlock.
    """
    if not names:
        raise ValueError("names is empty. Pass the parameter names to lock.")
    changed = []
    for name in names:
        parm = _require_parm(path, name)
        parm.lock(locked)
        changed.append({"name": parm.name(), "locked": parm.isLocked(), "value": parm.eval()})
    return {"path": _require(path).path(), "locked": locked, "parms": changed}


@tool()
@undoable("Revert parameters")
def revert_parm(path: str, names: list[str] | None = None) -> dict[str, Any]:
    """Revert parameters to their defaults, returning the previous values.

    Use it to undo values set by mistake. If names is omitted **every parameter that differs
    from its default** is reverted, wiping all changes on that node. The returned previous
    values can be restored with `set_parms` if needed.

    Locked parameters are skipped; unlock them first with `lock_parm(locked=False)`.

    Args:
        path: Node path.
        names: Parameters to revert. If omitted, all non-default ones.
    """
    node = _require(path)
    if names:
        targets = [_require_parm(path, name) for name in names]
    else:
        targets = [parm for parm in node.parms() if not parm.isAtDefault()]

    reverted: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for parm in targets:
        if parm.isLocked():
            skipped.append({"name": parm.name(), "why": "locked"})
            continue
        before = parm.eval()
        try:
            parm.revertToDefaults()
        except hou.OperationFailed as exc:
            skipped.append({"name": parm.name(), "why": str(exc).splitlines()[0][:200]})
            continue
        reverted.append({"name": parm.name(), "was": before, "now": parm.eval()})

    result: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "reverted": reverted,
        "count": len(reverted),
    }
    if skipped:
        result["skipped"] = skipped
    return result


@tool()
@undoable("Press button")
def press_button(path: str, name: str) -> dict[str, Any]:
    """Press a button parameter and return the node's errors and warnings afterwards.

    Use it for callback-driven actions such as Reload Geometry or an HDA's Build/Update
    button. You can see what will run beforehand in `callback` of `parm_info`.

    Do not use it to run ROPs (use `run_rop`), bake a File Cache (`write_cache`) or reset a
    DOP (dedicated tool in the dop package) - those tools handle result checks and frame
    ranges. A button that opens a modal dialog can freeze Houdini, and one that starts a
    long cook can hit the main-thread time limit (120 s by default).

    Args:
        path: Node path.
        name: Button parameter name, e.g. reload, execute.
    """
    node = _require(path)
    parm = node.parm(name)
    buttons = [
        p.name() for p in node.parms()
        if p.parmTemplate().type() == hou.parmTemplateType.Button
    ]
    if parm is None or parm.parmTemplate().type() != hou.parmTemplateType.Button:
        what = "does not exist" if parm is None else "is not a button (set values with set_parms)"
        raise ValueError(
            f"{name!r} on {path} {what}. Buttons on this node: {', '.join(buttons) or '(none)'}"
        )
    try:
        parm.pressButton()
    except hou.Error as exc:
        raise ValueError(
            f"Pressing {parm.path()} failed ({exc}). Check the cause with node_errors."
        ) from exc
    result: dict[str, Any] = {"path": node.path(), "comment": node.comment(), "pressed": name}
    result.update(messages(node))
    result["clean"] = "errors" not in result and "warnings" not in result
    return result


RampInterp = Literal[
    "constant", "linear", "catmull-rom", "monotonecubic", "bezier", "bspline", "hermite"
]

_BASES = {
    "constant": hou.rampBasis.Constant,
    "linear": hou.rampBasis.Linear,
    "catmull-rom": hou.rampBasis.CatmullRom,
    "catmullrom": hou.rampBasis.CatmullRom,
    "monotonecubic": hou.rampBasis.MonotoneCubic,
    "bezier": hou.rampBasis.Bezier,
    "bspline": hou.rampBasis.BSpline,
    "hermite": hou.rampBasis.Hermite,
}


@tool()
@undoable("Set ramp")
def set_ramp(
    path: str,
    name: str,
    keys: list[dict[str, Any]],
    default_interp: RampInterp = "linear",
) -> dict[str, Any]:
    """Set a whole ramp parameter from a key list and return the resulting ramp in the same shape.

    Use it instead of setting scattered `ramp1pos/ramp1value` parameters one by one
    (attribremap, color ramps, pyro/vellum ramps). Read the current value from `ramp` in
    `parm_info`, edit its keys and pass them back.

    For a value ramp, value is a number; for a color ramp it is [r, g, b]. pos is 0-1.

    Args:
        path: Node path.
        name: Ramp parameter name, e.g. remap, ramp.
        keys: Key list. E.g. [{"pos": 0, "value": 0}, {"pos": 1, "value": 1, "interp": "linear"}].
            interp is one of constant / linear / catmull-rom / monotonecubic / bezier / bspline / hermite.
        default_interp: Interpolation for keys that have no interp.
    """
    node = _require(path)
    parm = node.parm(name)
    if parm is None or parm.parmTemplate().type() != hou.parmTemplateType.Ramp:
        ramps = [
            p.name() for p in node.parms()
            if p.parmTemplate().type() == hou.parmTemplateType.Ramp
        ]
        raise ValueError(
            f"{name!r} on {path} is not a ramp parameter. Ramps on this node: {', '.join(ramps) or '(none)'}"
        )
    if not keys:
        raise ValueError("keys is empty. Pass at least one key: [{'pos': 0, 'value': 0}]")

    is_color = bool(parm.eval().isColor())
    ordered = sorted(keys, key=lambda k: float(k.get("pos", 0.0)))
    bases, positions, values = [], [], []
    for index, key in enumerate(ordered):
        if "pos" not in key or "value" not in key:
            raise ValueError(f"keys[{index}] needs both pos and value: {key}")
        interp = str(key.get("interp", default_interp)).lower()
        if interp not in _BASES:
            raise ValueError(
                f"Unknown interp {interp!r} in keys[{index}]. Valid values: "
                f"constant, linear, catmull-rom, monotonecubic, bezier, bspline, hermite"
            )
        value = key["value"]
        if is_color:
            if not isinstance(value, (list, tuple)) or len(value) != 3:
                raise ValueError(f"{name} is a color ramp. Give keys[{index}] value as [r, g, b].")
            value = tuple(float(v) for v in value)
        else:
            if isinstance(value, (list, tuple)):
                raise ValueError(f"{name} is a value ramp. Give keys[{index}] value as a single number.")
            value = float(value)
        bases.append(_BASES[interp])
        positions.append(float(key["pos"]))
        values.append(value)

    parm.set(hou.Ramp(tuple(bases), tuple(positions), tuple(values)))
    return {"path": node.path(), "name": name, **ramp_keys(parm.eval())}
