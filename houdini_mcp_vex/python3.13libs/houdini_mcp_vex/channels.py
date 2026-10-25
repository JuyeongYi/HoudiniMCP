"""Turn a wrangle's ch()-family calls into spare parameters, check whether ch() references
resolve, and compute simple statistics for the attributes written. It has no tools - the
`wrangle` module uses it from create_wrangle/update_wrangle/diagnose_wrangle.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any

import hou

from .validate import ELEMENT_CLASSES

_VALID_PARM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""Names that can become spare parameters. Same as the Houdini parameter name rules -
start with a letter/underscore, then only letters, digits and underscores. Names containing
`/` (paths to another node's parameter like `../ctrl/amp`) or spaces do not match."""

MAX_SUMMARY_ELEMENTS = 2_000_000
"""Upper limit on the number of values pulled wholesale into Python for attribute statistics. Skipped above it."""

GENERATED_FOLDER_PREFIX = "folder_generatedparms_"
GENERATED_LABEL = "Generated Channel Parameters"
"""Folder that collects the parameters add_channel_parms creates. Same name, label and shape as
Houdini's "Create spare parameters" button (`vexpressionmenu._addSpareParmsToStandardFolder`,
22.0.368) - `folder_generatedparms_<snippet parameter>`, a headless (blank) Simple folder, right
before the snippet. So a person pressing the button again uses the same folder. It shows up in the
Houdini UI, so it stays in English."""

CHANNEL_PARM_SIZES: dict[str, int] = {"chu": 2, "chv": 3, "chp": 4, "ch2": 4, "ch3": 9, "ch4": 16}
"""Number of components of the float parameter that ch-family functions create. 1 if absent
(measured; same as Houdini's `vexpressionmenu.ch_size`)."""

_ATTRIB_FINDERS = {
    "point": lambda geo, name: geo.findPointAttrib(name),
    "prim": lambda geo, name: geo.findPrimAttrib(name),
    "vertex": lambda geo, name: geo.findVertexAttrib(name),
    "detail": lambda geo, name: geo.findGlobalAttrib(name),
}

_VALUE_GETTERS = {
    ("point", hou.attribData.Float): "pointFloatAttribValues",
    ("point", hou.attribData.Int): "pointIntAttribValues",
    ("prim", hou.attribData.Float): "primFloatAttribValues",
    ("prim", hou.attribData.Int): "primIntAttribValues",
    ("vertex", hou.attribData.Float): "vertexFloatAttribValues",
    ("vertex", hou.attribData.Int): "vertexIntAttribValues",
}
"""Names of the hou.Geometry methods that pull a whole class's values at once. detail has a
single value, so it is handled separately."""

_COUNTERS = {"point": "pointCount", "prim": "primCount", "vertex": "vertexCount"}


# ---- attribute statistics ------------------------------------------------


def summarize_attrib(geo: hou.Geometry, run_over: str, name: str) -> dict[str, Any] | None:
    """min/max/mean of one written attribute. None if absent.

    Looks in the run_over class first, then falls back to the other classes - a wrangle
    usually writes to its own run_over class, but not always.
    """
    order = [run_over] + [c for c in ELEMENT_CLASSES if c != run_over]
    for cls in order:
        attrib = _ATTRIB_FINDERS[cls](geo, name)
        if attrib is None:
            continue

        if cls == "detail":
            try:
                return {"class": cls, "value": geo.attribValue(name)}
            except hou.OperationFailed:
                return None

        count = getattr(geo, _COUNTERS[cls])()
        if count == 0:
            return {"class": cls, "count": 0}

        getter_name = _VALUE_GETTERS.get((cls, attrib.dataType()))
        if getter_name is None:
            return {"class": cls, "count": count, "note": "String/dict attribute: no statistics computed."}
        if attrib.isArrayType():
            # For array attributes *AttribValues raises OperationFailed("Attribute must support tuple
            # access") (measured in 22.0). One summary must not fail the whole tool.
            return {"class": cls, "count": count, "note": "Array attribute: no statistics computed."}

        size = attrib.size()
        if count * size > MAX_SUMMARY_ELEMENTS:
            return {"class": cls, "count": count, "note": "Too many values: statistics skipped."}

        try:
            flat = getattr(geo, getter_name)(name)
        except hou.OperationFailed:
            return {"class": cls, "count": count, "note": "Values could not be read: statistics skipped."}
        if not flat:
            return {"class": cls, "count": count}
        columns = [flat[i::size] for i in range(size)] if size > 1 else [flat]
        mins = [min(column) for column in columns]
        maxs = [max(column) for column in columns]
        means = [sum(column) / len(column) for column in columns]
        if size == 1:
            return {"class": cls, "count": count, "min": mins[0], "max": maxs[0], "mean": means[0]}
        return {"class": cls, "count": count, "min": mins, "max": maxs, "mean": means}
    return None


# ---- automatic spare parameter creation ----------------------------------


def channel_parm_template(entry: dict[str, Any]) -> hou.ParmTemplate:
    """Turn one channels() entry into a spare parameter template.

    Follows the same type rules as the Houdini UI's "Create Spare Parameters"
    (`vexpressionmenu.createSpareParmsFromChCalls`, measured). However, that function shows
    a confirmation dialog via `hou.ui.displayCustomConfirmation` when names conflict
    (measured) - an MCP call has no person watching and pressing buttons, so this never does
    that. A conflict is not created and is reported via conflicts (see add_channel_parms).
    """
    name = entry["name"]
    function = entry["function"]
    label = name.replace("_", " ").title()
    if function in ("chramp", "chrampderiv"):
        kind = hou.rampParmType.Color if entry.get("ramp") == "color" else hou.rampParmType.Float
        return hou.RampParmTemplate(name, label, kind)
    if function == "chs":
        return hou.StringParmTemplate(name, label, 1)
    if function == "chsop":
        return hou.StringParmTemplate(
            name, label, 1, string_type=hou.stringParmType.NodeReference
        )
    if function == "chi":
        return hou.IntParmTemplate(name, label, 1)
    if function == "chdict":
        return hou.DataParmTemplate(
            name, label, 1, data_parm_type=hou.dataParmType.KeyValueDictionary
        )
    size = CHANNEL_PARM_SIZES.get(function, 1)
    return hou.FloatParmTemplate(name, label, size, min=0, max=1)


def is_local_name(name: str) -> bool:
    """Whether the name can become a spare parameter. Paths containing `/` and names with
    spaces (`ch("../ctrl/amp")`, `ch("my amp")`) cannot become parameters of this node, so
    False."""
    return bool(_VALID_PARM_NAME.match(name))


def _target_path(target: hou.Parm | hou.ParmTuple) -> str:
    """Full path of a parameter (tuple). hou.ParmTuple has no path() - pointing at a vector
    parameter like `chv("../ctrl/t")` used to fail the whole tool with AttributeError (tool log, 2026-10-06)."""
    if isinstance(target, hou.Parm):
        return target.path()
    return f"{target.node().path()}/{target.name()}"


def resolve_external_ref(node: hou.Node, name: str) -> dict[str, Any]:
    """Check whether a ch() argument containing `/` (a path to another node's parameter) exists.

    `node.parm(path)` resolves both absolute and relative paths relative to this node, but
    its result must not be misreported as a conflict with a "node's own parameter" (it is
    actually another node's parameter), so this checks separately with `hou.parm` (the
    module function). An absolute path (starting with `/`) is used as is; a relative path
    is appended to this node's path and resolved the same way as `hou.node().parm()`.
    """
    target_path = name if name.startswith("/") else f"{node.path()}/{name}"
    target = hou.parm(target_path) or hou.parmTuple(target_path)
    if target is not None:
        return {"name": name, "resolved": True, "target": _target_path(target)}
    return {
        "name": name,
        "resolved": False,
        "reason": (
            "Looks like a path to another node's parameter, but it was not found. "
            "Check the node path and parameter name. Spare parameters cannot be "
            "created on other nodes for you."
        ),
    }


def apply_channel_values(
    node: hou.Node, values: dict[str, Any]
) -> tuple[list[str], list[dict[str, Any]]]:
    """Apply the initial values received as channel_values.

    Unknown names are collected as (skipped, ...) and values of the wrong type as
    (..., invalid) and returned - if the exception were thrown as is, the node would already
    be created and wired up, and would stay in the scene broken.
    """
    skipped: list[str] = []
    invalid: list[dict[str, Any]] = []
    for name, value in values.items():
        parm = node.parm(name) or node.parmTuple(name)
        if parm is None:
            skipped.append(name)
            continue
        template = parm.parmTemplate()
        try:
            parm.set(value)
        except (TypeError, hou.Error) as exc:
            invalid.append(
                {
                    "name": name,
                    "value": value,
                    "expected_type": template.type().name(),
                    "expected_size": template.numComponents(),
                    "error": str(exc).splitlines()[0],
                }
            )
    return skipped, invalid


def _generated_folder(ptg: hou.ParmTemplateGroup, snippet_parm: str) -> hou.FolderParmTemplate:
    """The folder for the new parameters. If absent, creates it right before the snippet, like the Houdini button."""
    folder = ptg.find(GENERATED_FOLDER_PREFIX + snippet_parm)
    if folder is not None:
        return folder
    folder = hou.FolderParmTemplate(
        GENERATED_FOLDER_PREFIX + snippet_parm, GENERATED_LABEL, folder_type=hou.folderType.Simple
    )
    folder.setTags({"sidefx::look": "blank"})
    if ptg.find(snippet_parm) is not None:
        ptg.insertBefore(snippet_parm, folder)
    else:
        ptg.append(folder)
    return ptg.find(folder.name())


def rebind_snippet(node: hou.Node, snippet_parm: str) -> bool:
    """Re-enter the snippet with the same value so the node sees the new parameters. True if re-entered.

    A wrangle binds only the parameters that existed when the code was entered to ch(). For
    spare parameters made after the code was entered, changing the value leaves the result
    unchanged (measured in 22.0.368: 0.5 -> 0.5, 2.5 after re-entering). The Houdini button
    does the same workaround (vexpressionmenu, bug #123616). A snippet with keyframes or an
    expression is left alone, because re-entering would erase them.
    """
    parm = node.parm(snippet_parm)
    if parm is None or parm.keyframes():
        return False
    parm.set(parm.unexpandedString())
    return True


def add_channel_parms(
    node: hou.Node,
    channels: list[dict[str, Any]],
    values: dict[str, Any] | None,
    snippet_parm: str,
) -> dict[str, Any]:
    """Create a spare parameter for each ch() call that channels() found.

    Only valid parameter names (letters/digits/underscores, no `/`) become spare
    parameters. Paths pointing to another node like `ch("../ctrl/amp")` and names that
    are not valid in themselves like `ch("my amp")` are not created; they are returned
    separately as `external_refs` - because they are not parameters that can be made on
    this node.

    Built-in node parameters, existing spare parameters of a different type, and reading
    the same name in the code with differently shaped ch functions (chf("k") and chv("k"))
    are left untouched and reported as conflicts.
    """
    if not channels:
        return {"created": [], "conflicts": [], "external_refs": [], "skipped_values": [], "invalid_values": []}

    created: list[str] = []
    conflicts: list[dict[str, Any]] = []
    external_refs: list[dict[str, Any]] = []
    to_add: list[tuple[str, hou.ParmTemplate]] = []

    for entry in channels:
        name = entry["name"]
        if "/" in name:
            external_refs.append({**resolve_external_ref(node, name), "function": entry["function"]})
            continue
        if not is_local_name(name):
            external_refs.append(
                {
                    "name": name,
                    "resolved": False,
                    "function": entry["function"],
                    "reason": (
                        "Not a valid parameter name (letters, digits and underscores "
                        "only; cannot start with a digit). No spare parameter was created."
                    ),
                }
            )
            continue

        if entry.get("mismatched"):
            conflicts.append(
                {
                    "name": name,
                    "functions": entry["mismatched"],
                    "reason": (
                        f"The same name is read by functions of different shapes ({', '.join(entry['mismatched'])}). "
                        f"One parameter cannot satisfy both, so none was created. "
                        f"Split the name in the code or use a single function."
                    ),
                }
            )
            continue

        template = channel_parm_template(entry)
        existing = node.parm(name) or node.parmTuple(name)
        if existing is None:
            to_add.append((name, template))
            continue
        if not existing.isSpare():
            conflicts.append({"name": name, "reason": "Built-in node parameter; left untouched."})
            continue
        existing_template = existing.parmTemplate()
        if (existing_template.type(), existing_template.numComponents()) != (
            template.type(),
            template.numComponents(),
        ):
            conflicts.append(
                {
                    "name": name,
                    "reason": (
                        f"A spare parameter of a different type already exists "
                        f"({existing_template.type().name()}). Delete it with remove_spare_parm "
                        f"and call again."
                    ),
                }
            )
        # If the type is the same it already exists, so leave it alone.

    if to_add:
        ptg = node.parmTemplateGroup()
        folder = _generated_folder(ptg, snippet_parm)
        indices = ptg.findIndices(folder)
        for name, template in to_add:
            ptg.appendToFolder(indices, template)
            created.append(name)
        node.setParmTemplateGroup(ptg)

    skipped_values, invalid_values = apply_channel_values(node, values) if values else ([], [])
    if created:
        rebind_snippet(node, snippet_parm)
    return {
        "created": created,
        "conflicts": conflicts,
        "external_refs": external_refs,
        "skipped_values": skipped_values,
        "invalid_values": invalid_values,
    }


def channel_report(
    node: hou.Node,
    ch_calls: list[dict[str, Any]],
    create: bool,
    values: dict[str, Any] | None,
    snippet_parm: str,
) -> dict[str, Any] | None:
    """The channel_parms result of create_wrangle/update_wrangle. None if there is nothing to do.

    If create, creates a spare parameter per ch() call (add_channel_parms - re-enters the
    snippet if any were created); otherwise only applies values to existing parameters.
    """
    if create and ch_calls:
        return add_channel_parms(node, ch_calls, values, snippet_parm)
    if not values:
        return None
    skipped, invalid = apply_channel_values(node, values)
    return {
        "created": [],
        "conflicts": [],
        "external_refs": [],
        "skipped_values": skipped,
        "invalid_values": invalid,
    }


# ---- ch() reference checks -----------------------------------------------


def missing_local(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """**Local** spare parameters that ch() points at but this node lacks.

    Paths pointing at another node (`ch("../ctrl/amp")`) are excluded here - creating them
    on this node with create_channel_parms would not make the reference resolve. Those are
    handled separately by unresolved_external.
    """
    missing = []
    for channel in ch_calls:
        name = channel["name"]
        if not is_local_name(name):
            continue
        if node.parm(name) is None and node.parmTuple(name) is None:
            missing.append(channel)
    return missing


def unresolved_external(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """ch() targets that cannot become spare parameters of this node (another node's path,
    or an invalid name) and also cannot actually be found.
    """
    unresolved = []
    for channel in ch_calls:
        name = channel["name"]
        if is_local_name(name):
            continue
        if "/" not in name:
            unresolved.append({**channel, "resolved": False})
            continue
        ref = resolve_external_ref(node, name)
        if not ref["resolved"]:
            unresolved.append({**channel, "resolved": False})
    return unresolved
