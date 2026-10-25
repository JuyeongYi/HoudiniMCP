"""Shared helpers to build and read `hou.ParmTemplate`; not a tool module.

This is `houdini_mcp_base.parmtemplate` copied into this pack. Packs must be fully
independent of each other, so it does not reference base. It reflects this pack's own needs (disable_when/hide_when/script_callback
of HDA definition parameters), so it has more arguments than the base original - they are not merged back.

**No string assembly.** Existing implementations piece together `.ds` file syntax or HScript `opparm`
strings when attaching a parameter. Then escapes leak, and a wrong type is not known until it is
run. Here only subclass constructors and methods like `setConditional` are used.

It is not put in TOOL_MODULES. There are no tools here.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/ParmTemplate.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import codeguard

# Kind names accepted from tools -> description. Used as-is in error messages.
KINDS: dict[str, str] = {
    "float": "float; size makes it a vector (size 3 gives components like tx/ty/tz)",
    "int": "integer",
    "string": "string; string_type makes it a file or node path",
    "toggle": "checkbox; default is True/False",
    "menu": "fixed menu; requires menu_items",
    "button": "button that runs script_callback when pressed; pass script_callback too",
    "ramp_float": "float ramp",
    "ramp_color": "color ramp",
    "separator": "divider line; has no value",
}

STRING_TYPES = {
    "regular": hou.stringParmType.Regular,
    "file": hou.stringParmType.FileReference,
    "node": hou.stringParmType.NodeReference,
    "node_list": hou.stringParmType.NodeReferenceList,
}

CALLBACK_LANGUAGES = {
    "python": hou.scriptLanguage.Python,
    "hscript": hou.scriptLanguage.Hscript,
}


MULTIPARM_FOLDER_TYPES = frozenset(
    {
        hou.folderType.MultiparmBlock,
        hou.folderType.ScrollingMultiparmBlock,
        hou.folderType.TabbedMultiparmBlock,
    }
)
"""Multiparm block folder. On an instance only one count parameter named after the folder appears."""


def is_ramp(template: hou.ParmTemplate) -> bool:
    return isinstance(template, hou.RampParmTemplate)


def is_multiparm(template: hou.ParmTemplate) -> bool:
    return (
        isinstance(template, hou.FolderParmTemplate)
        and template.folderType() in MULTIPARM_FOLDER_TYPES
    )


def folder_children(template: hou.ParmTemplate) -> tuple | None:
    """The child templates if it is a **plain folder**, otherwise None.

    In H22 a `hou.RampParmTemplate` also has `parmTemplates` (measured: rp#pos,
    rp#value, rp#interp). If folders were told apart by the presence of `parmTemplates`, a ramp would be
    taken as a folder, and instance template names like `rp#pos` would be mistaken for real parameters. So
    a ramp and a multiparm block are seen as **a single leaf** (the count parameter), not a folder.
    """
    if is_ramp(template) or is_multiparm(template):
        return None
    if isinstance(template, hou.FolderParmTemplate):
        return template.parmTemplates()
    return None


def menu_index(items: list[str] | tuple[str, ...], value: Any) -> int:
    """A menu default value as an index. Accepts both a token string ("b") and an index (1).

    `hou.MenuParmTemplate.setDefaultValue` takes a bare int, not a tuple (measured).
    """
    items = list(items)
    if isinstance(value, (list, tuple)):
        if len(value) != 1:
            raise ValueError(
                f"A menu default is a single value: {value!r}. "
                f"Pass one token or one index. Choices: {', '.join(items)}"
            )
        value = value[0]
    if isinstance(value, str):
        if value in items:
            return items.index(value)
        if not value.strip().lstrip("-").isdigit():
            raise ValueError(
                f"Menu has no token {value!r}. Choices: "
                f"{', '.join(items) or '(none)'} (pass a token or a 0-based index)"
            )
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"A menu default must be a token string or an index: {value!r}. "
            f"Choices: {', '.join(items)}"
        )
    index = int(value)
    if items and not 0 <= index < len(items):
        raise ValueError(
            f"Menu index {index} is out of range (0-{len(items) - 1}). "
            f"Choices: {', '.join(f'{i}={t}' for i, t in enumerate(items))}"
        )
    return index


def _kind_error(kind: str) -> ValueError:
    lines = [f"  {name:<12} {desc}" for name, desc in KINDS.items()]
    return ValueError(
        f"Unsupported parameter kind: {kind!r}\n"
        + "Supported kinds:\n"
        + "\n".join(lines)
    )


def _callback_language_error(language: str) -> ValueError:
    return ValueError(
        f"script_callback_language must be one of {', '.join(CALLBACK_LANGUAGES)}: "
        f"{language!r}"
    )


def _string_default(name: str, default: Any, size: int) -> tuple:
    """A string default. A backtick runs as HScript when evaluated - rejected in sessions where code execution is off."""
    values = _as_tuple(default, size, str) or ("",) * size
    for value in values:
        codeguard.check_text(f"The default of {name!r}", value)
    return values


def _as_tuple(default: Any, size: int, cast) -> tuple:
    """Expand default into a tuple matching the component count.

    If only one is given, all components get the same value. Giving a vector parameter a single
    value is common, so that case is made convenient.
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
    hide_when: str | None = None,
    script_callback: str | None = None,
    script_callback_language: str = "python",
) -> hou.ParmTemplate:
    """Build a `hou.ParmTemplate` from a kind name.

    Args:
        kind: A key of KINDS. float / int / string / toggle / menu / button /
            ramp_float / ramp_color / separator.
        name: Internal parameter name. Expressions and set_parms use it.
        label: Name shown in the UI. It appears as-is in the Houdini UI, so write it in English.
        size: Number of components. Meaningful only for float/int/string.
        default: Default value. For a vector, give a list or fill everything with one value.
        min_value: Slider minimum (float/int).
        max_value: Slider maximum (float/int).
        menu_items: The values to choose from when the kind is menu.
        menu_labels: Display names of those values. If omitted, the values are used as they are.
        string_type: regular / file / node / node_list when the kind is string.
        help_text: Parameter tooltip.
        disable_when: Condition expression to disable. E.g. `{ usefile == 0 }`
        hide_when: Condition expression to hide. E.g. `{ mode != 1 }`
        script_callback: Script to run when the value changes (most kinds) or when pressed
            (button). For the button kind it is practically required - without it nothing
            happens when pressed.
        script_callback_language: Language of script_callback. python / hscript.
            Ignored if script_callback is not given.

    Returns:
        An instance of a hou.ParmTemplate subclass.
    """
    if kind not in KINDS:
        raise _kind_error(kind)
    if not name or not name.strip():
        raise ValueError("name is empty. Give the internal name used in expressions.")
    if size < 1:
        raise ValueError(f"size must be at least 1: {size}")

    # Only what all subclasses accept in common is collected here.
    common: dict[str, Any] = {}
    if help_text:
        common["help"] = help_text
    if disable_when:
        common["disable_when"] = disable_when
    if script_callback:
        codeguard.check_code(f"The script_callback of {name!r}", "a parameter callback is a script")
        if script_callback_language not in CALLBACK_LANGUAGES:
            raise _callback_language_error(script_callback_language)
        common["script_callback"] = script_callback
        common["script_callback_language"] = CALLBACK_LANGUAGES[script_callback_language]

    if kind == "separator":
        template: hou.ParmTemplate = hou.SeparatorParmTemplate(name, **common)
    elif kind == "toggle":
        template = hou.ToggleParmTemplate(
            name, label, default_value=bool(default), **common
        )
    elif kind == "button":
        template = hou.ButtonParmTemplate(name, label, **common)
    elif kind in ("ramp_float", "ramp_color"):
        ramp_type = (
            hou.rampParmType.Float if kind == "ramp_float" else hou.rampParmType.Color
        )
        template = hou.RampParmTemplate(name, label, ramp_type, **common)
    elif kind == "menu":
        if not menu_items:
            raise ValueError(
                "The menu kind requires menu_items. Pass the choices as a list."
            )
        template = hou.MenuParmTemplate(
            name,
            label,
            tuple(menu_items),
            menu_labels=tuple(menu_labels or menu_items),
            default_value=menu_index(menu_items, default) if default is not None else 0,
            **common,
        )
    elif kind == "string":
        if string_type not in STRING_TYPES:
            raise ValueError(
                f"string_type must be one of {', '.join(STRING_TYPES)}: "
                f"{string_type!r}"
            )
        template = hou.StringParmTemplate(
            name,
            label,
            size,
            default_value=_string_default(name, default, size),
            string_type=STRING_TYPES[string_type],
            menu_items=tuple(menu_items or ()),
            menu_labels=tuple(menu_labels or menu_items or ()),
            **common,
        )
    else:
        # float / int - if no range is given, the constructor default is left as it is.
        cast = float if kind == "float" else int
        numeric: dict[str, Any] = dict(common)
        if min_value is not None:
            numeric["min"] = cast(min_value)
        if max_value is not None:
            numeric["max"] = cast(max_value)
        cls = hou.FloatParmTemplate if kind == "float" else hou.IntParmTemplate
        template = cls(
            name,
            label,
            size,
            default_value=_as_tuple(default, size, cast),
            **numeric,
        )

    if hide_when:
        # Not in the constructor - unlike disable_when, it can only be set with setConditional (measured).
        template.setConditional(hou.parmCondType.HideWhen, hide_when)
    return template


def describe_parm_template(template: hou.ParmTemplate) -> dict[str, Any]:
    """The template as a human-readable summary. Returned for confirmation after attaching."""
    entry: dict[str, Any] = {
        "name": template.name(),
        "label": template.label(),
        "kind": type(template).__name__.replace("ParmTemplate", "").lower(),
    }
    if is_ramp(template):
        # A ramp's defaultValue is the default point count. Kept separate so it is not mistaken for a value default.
        entry["ramp_type"] = str(template.parmType()).rsplit(".", 1)[-1]
        entry["default_points"] = template.defaultValue()
        return _describe_common(template, entry)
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
    return _describe_common(template, entry)


def _describe_common(template: hou.ParmTemplate, entry: dict[str, Any]) -> dict[str, Any]:
    disable_when = template.disableWhen()
    if disable_when:
        entry["disable_when"] = disable_when
    callback = template.scriptCallback()
    if callback:
        entry["script_callback"] = callback
    return entry


def component_names(template: hou.ParmTemplate) -> list[str]:
    """The actual parameter names the template will make.

    If there are several components, the names split like `size1`/`size2`. This is needed to tell
    what name to give set_parms. The nodetypes module does the same thing, but that one extracts from the
    node type and this one from the template.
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
