"""Shared helper that builds and reads `hou.ParmTemplate`. Not a tool module.

Attaching spare parameters (`parmedit`) and laying out an HDA interface
(`houdini_mcp_hda`) need the same thing - taking a type name and building the matching
`hou.ParmTemplate` subclass. Building it separately in two places would soon diverge, so
it is kept here only once.

**No string assembly.** Existing implementations piece together `.ds` file syntax or HScript
`opparm` strings when attaching parameters. That leaks escaping, and a wrong type is not
known until execution. Here only the subclass constructors are used.

Not put in TOOL_MODULES. There are no tools here.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/ParmTemplate.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import codeguard

# Kind name accepted by the tools -> description. Used as is in error messages.
KINDS: dict[str, str] = {
    "float": "float. size makes it a vector (size 3 gives three components, like tx/ty/tz)",
    "int": "integer",
    "string": "string. string_type makes it a file or node path",
    "toggle": "checkbox. default is True/False",
    "menu": "fixed menu. Requires menu_items",
    "button": "button that runs script_callback when pressed",
    "ramp_float": "float ramp",
    "ramp_color": "color ramp",
    "separator": "separator line. Has no value",
}

STRING_TYPES = {
    "regular": hou.stringParmType.Regular,
    "file": hou.stringParmType.FileReference,
    "node": hou.stringParmType.NodeReference,
    "node_list": hou.stringParmType.NodeReferenceList,
}


def _kind_error(kind: str) -> ValueError:
    lines = [f"  {name:<12} {desc}" for name, desc in KINDS.items()]
    return ValueError(
        f"Unsupported parameter kind: {kind!r}\n"
        + "Supported kinds:\n"
        + "\n".join(lines)
    )


def _string_default(name: str, default: Any, size: int) -> tuple:
    """String default. Backticks run as HScript when evaluated - refused in sessions with code execution off."""
    values = _as_tuple(default, size, str) or ("",) * size
    for value in values:
        codeguard.check_text(f"The default of {name!r}", value)
    return values


def _as_tuple(default: Any, size: int, cast) -> tuple:
    """Expand default into a tuple matching the component count.

    Giving a single value fills every component with the same value. Giving a single value
    to a vector parameter is common, so that case is made easy.
    """
    if default is None:
        return ()
    if isinstance(default, (list, tuple)):
        values = list(default)
        if len(values) != size:
            raise ValueError(
                f"default has {len(values)} values but size is {size}. "
                f"Match the component count, or pass a single value (it fills every component)."
            )
        return tuple(cast(v) for v in values)
    return tuple(cast(default) for _ in range(size))


def build_parm_template(
    kind: str,
    name: str,
    label: str,
    size: int = 1,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
    menu_items: list[str] | None = None,
    menu_labels: list[str] | None = None,
    string_type: str = "regular",
    help_text: str | None = None,
    disable_when: str | None = None,
) -> hou.ParmTemplate:
    """Build a `hou.ParmTemplate` from a kind name.

    Args:
        kind: Key of KINDS. float / int / string / toggle / menu / button /
            ramp_float / ramp_color / separator.
        name: Internal parameter name. Expressions and set_parms use it.
        label: Name shown in the UI. It appears in the Houdini UI as is, so write it in English.
        size: Component count. Meaningful only for float/int/string.
        default: Default value. For a vector, give a list or one value to fill all.
        min_value: Slider minimum (float/int).
        max_value: Slider maximum (float/int).
        menu_items: Values to choose from for the menu kind.
        menu_labels: Display names of those values. If omitted, the values are used as is.
        string_type: For the string kind, regular / file / node / node_list.
        help_text: Parameter tooltip.
        disable_when: Disable condition expression. Example: `{ usefile == 0 }`

    Returns:
        Instance of a hou.ParmTemplate subclass.
    """
    if kind not in KINDS:
        raise _kind_error(kind)
    if not name or not name.strip():
        raise ValueError("name is empty. Give the internal name that expressions will use.")
    if size < 1:
        raise ValueError(f"size must be at least 1: {size}")

    # Gather here only what every subclass accepts in common.
    common: dict[str, Any] = {}
    if help_text:
        common["help"] = help_text
    if disable_when:
        common["disable_when"] = disable_when

    if kind == "separator":
        return hou.SeparatorParmTemplate(name, **common)

    if kind == "toggle":
        return hou.ToggleParmTemplate(
            name, label, default_value=bool(default), **common
        )

    if kind == "button":
        return hou.ButtonParmTemplate(name, label, **common)

    if kind in ("ramp_float", "ramp_color"):
        ramp_type = (
            hou.rampParmType.Float if kind == "ramp_float" else hou.rampParmType.Color
        )
        return hou.RampParmTemplate(name, label, ramp_type, **common)

    if kind == "menu":
        if not menu_items:
            raise ValueError(
                "kind menu requires menu_items. Pass the selectable values as a list."
            )
        return hou.MenuParmTemplate(
            name,
            label,
            tuple(menu_items),
            menu_labels=tuple(menu_labels or menu_items),
            default_value=int(default) if default is not None else 0,
            **common,
        )

    if kind == "string":
        if string_type not in STRING_TYPES:
            raise ValueError(
                f"string_type must be one of {', '.join(STRING_TYPES)}: "
                f"{string_type!r}"
            )
        return hou.StringParmTemplate(
            name,
            label,
            size,
            default_value=_string_default(name, default, size),
            string_type=STRING_TYPES[string_type],
            menu_items=tuple(menu_items or ()),
            menu_labels=tuple(menu_labels or menu_items or ()),
            **common,
        )

    # float / int - if no range is given, leave the constructor defaults as they are.
    cast = float if kind == "float" else int
    numeric: dict[str, Any] = dict(common)
    if min_value is not None:
        numeric["min"] = cast(min_value)
    if max_value is not None:
        numeric["max"] = cast(max_value)
    cls = hou.FloatParmTemplate if kind == "float" else hou.IntParmTemplate
    return cls(
        name,
        label,
        size,
        default_value=_as_tuple(default, size, cast),
        **numeric,
    )


def describe_parm_template(template: hou.ParmTemplate) -> dict[str, Any]:
    """Turn a template into a human-readable summary. Returned for confirmation after attaching."""
    entry: dict[str, Any] = {
        "name": template.name(),
        "label": template.label(),
        "kind": type(template).__name__.replace("ParmTemplate", "").lower(),
    }
    for key, getter in (
        ("size", "numComponents"),
        ("default", "defaultValue"),
        ("min", "minValue"),
        ("max", "maxValue"),
    ):
        method = getattr(template, getter, None)
        if method is None:
            continue
        try:
            value = method()
        except hou.OperationFailed:
            continue
        entry[key] = list(value) if isinstance(value, tuple) else value

    items = getattr(template, "menuItems", None)
    if items is not None:
        try:
            values = list(items())
        except hou.OperationFailed:
            values = []
        if values:
            entry["menu"] = values
    return entry


def component_names(template: hou.ParmTemplate) -> list[str]:
    """The actual parameter names the template will create.

    With several components the names split, like `size1`/`size2`. This is needed to tell
    which names to give set_parms. The nodetypes module does the same thing,
    but it extracts from the node type, whereas this extracts from the template.
    """
    getter = getattr(template, "numComponents", None)
    count = getter() if getter else 1
    if count <= 1:
        return [template.name()]
    scheme = str(template.namingScheme()).rsplit(".", 1)[-1]
    suffix = {
        "Base1": lambda i: str(i + 1),
        "XYZW": lambda i: "xyzw"[i],
        "XYWH": lambda i: "xywh"[i],
        "UVW": lambda i: "uvw"[i],
        "RGBA": lambda i: "rgba"[i],
        "MinMax": lambda i: ("min", "max")[i],
        "MaxMin": lambda i: ("max", "min")[i],
        "StartEnd": lambda i: ("start", "end")[i],
        "BeginEnd": lambda i: ("begin", "end")[i],
    }.get(scheme)
    if suffix is None:
        return [template.name()]
    return [template.name() + suffix(i) for i in range(count)]
