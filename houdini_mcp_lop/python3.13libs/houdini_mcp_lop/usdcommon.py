"""Helpers shared by the LOP tools (no tools here): node/stage resolution, JSON conversion, authoring via pythonscript LOPs.

There are five key points.

    resolve_lop / stage_of   which stage of which LOP node to look at
    jsonify                  make pxr values (Gf, Vt, Sdf) exportable as JSON
    author_python            value writes that change the scene, via a pythonscript LOP
    insert_lop / place_lop   insert an edit node while keeping downstream connections
    set_usd_parm             set a LOP parameter by USD attribute name (including _control)

**About how values are written.** `hou.LopNode.editableStage()` is valid only inside the cook
of a Python LOP. Called on an ordinary LOP node it returns `None` without any exception (measured).
So every tool that writes values to the stage creates a `pythonscript` LOP node and
writes inside it. This way (1) the edit remains as a node, so recook, Undo and save work naturally,
(2) the user can see in the code what was written, and (3) the stage is not silently
polluted.

The generated code does not import this pack. This is because the node must cook
even when the scene is opened on a machine without the pack.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

import hou

HOUDINI_LAYER_INFO = "HoudiniLayerInfo"
"""The type of the bookkeeping prim Houdini plants in each layer.

It is Houdini's internal record (which node made this layer), not scene content.
If it were mixed into traversal results the model would mistake it for a real prim, so it is filtered out. That information is instead
turned into a human-readable name by layer_brief.
"""

MAX_ARRAY = 16
"""Number of elements to keep when exporting an array value as JSON. Attributes with hundreds of thousands of
elements are common on a stage. Sending them all only burns context."""


# ---- Nodes and stages ------------------------------------------------


def resolve_lop(path: str) -> hou.LopNode:
    """Find a LOP node by path. If a LOP network is given, use its display node.

    Giving a network such as `/stage` is usually the more convenient - the model can point at
    "the stage currently visible" as it is.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Pass a LOP node path or a LOP network path (usually /stage)."
        )

    if isinstance(node, hou.LopNode):
        return node

    if node.childTypeCategory() == hou.lopNodeTypeCategory():
        display = node.displayNode()
        if display is None:
            raise ValueError(
                f"{path} has no LOP node with the display flag set. "
                f"Create a node and turn on its display flag, or pass a LOP node "
                f"path directly."
            )
        return display

    raise ValueError(
        f"{path} is not a LOP node (type {node.type().name()}). "
        f"Pass a LOP node path or a LOP network path (usually /stage)."
    )


def stage_of(node: hou.LopNode, frame: float | None = None):
    """The node's output stage. Calling it cooks as much as needed by itself (confirmed by measurement).

    If the cook fails `None` comes back, so it is filtered here and what to do is reported.
    """
    stage = node.stage(frame=frame) if frame is not None else node.stage()
    if stage is None:
        errors = "\n".join(node.errors()) or "(no error message)"
        raise ValueError(
            f"{node.path()} produced no stage. Fix its cook errors first:\n{errors}"
        )
    return stage


def prim_at(stage, primpath: str):
    """Take a prim out of the stage. If it does not exist, say what to do."""
    from pxr import Sdf

    if not Sdf.Path.IsValidPathString(primpath):
        raise ValueError(
            f"Not a USD prim path: {primpath!r}. "
            f"Pass an absolute path starting with a slash, like '/world/ball'."
        )
    prim = stage.GetPrimAtPath(primpath)
    if not prim:
        raise ValueError(
            f"No such prim on the stage: {primpath}. "
            f"Check real paths first with list_prims or find_prims."
        )
    return prim


# ---- Value conversion -------------------------------------------------


def jsonify(value: Any, max_array: int = MAX_ARRAY) -> Any:
    """Turn a pxr value into a shape that can go out as JSON.

    Gf vectors and matrices as lists, Vt arrays truncated into lists, Sdf.Path and Tf.Token as
    strings. If an array is truncated it is wrapped in `{"truncated": ...}` which also gives the original length.
    """
    from pxr import Gf, Sdf

    if value is None or isinstance(value, (bool, int, float, str)):
        return value

    if isinstance(value, Sdf.AssetPath):
        return {"asset_path": value.path, "resolved": value.resolvedPath or None}

    if isinstance(value, (Sdf.Path, Sdf.ValueTypeName)):
        return str(value)

    # Vt arrays have no common base class (pxr.Vt.Array does not exist).
    # Tell them apart by module and name.
    if type(value).__module__ == "pxr.Vt" and type(value).__name__.endswith("Array"):
        total = len(value)
        head = [jsonify(v, max_array) for v in value[:max_array]]
        if total <= max_array:
            return head
        return {"count": total, "head": head, "truncated": True}

    if isinstance(value, (Gf.Matrix2d, Gf.Matrix3d, Gf.Matrix4d, Gf.Matrix4f)):
        return [list(row) for row in value]

    if isinstance(value, dict):
        return {str(k): jsonify(v, max_array) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [jsonify(v, max_array) for v in value]

    # Gf.Vec*, Gf.Quat*, Gf.Range* and the like, which unpack as sequences.
    try:
        return [jsonify(v, max_array) for v in value]
    except TypeError:
        return str(value)


def brief_prim(prim) -> dict[str, Any]:
    """One prim, briefly. Used in lists."""
    return {
        "path": str(prim.GetPath()),
        "name": prim.GetName(),
        "type": str(prim.GetTypeName()) or None,
        "specifier": str(prim.GetSpecifier()).rsplit(".", 1)[-1],
        "active": prim.IsActive(),
        "children": len(prim.GetChildren()),
    }


def arc_brief(arc) -> dict[str, Any]:
    """Summarize one `Usd.CompositionArc`.

    References, payloads, variants, inherits, specializes and sublayers all come out
    here. The key is which prim of which layer was pulled in, and where.
    """
    target_layer = arc.GetTargetLayer()
    introducing = arc.GetIntroducingLayer()
    return {
        "arc": str(arc.GetArcType().displayName),
        "target_layer": target_layer.identifier if target_layer else None,
        "target_path": str(arc.GetTargetPrimPath()),
        "introducing_layer": introducing.identifier if introducing else None,
        "introducing_path": str(arc.GetIntroducingPrimPath()),
        "has_specs": arc.HasSpecs(),
        "ancestral": arc.IsAncestral(),
        "implicit": arc.IsImplicit(),
        "in_root_layer_stack": arc.IsIntroducedInRootLayerStack(),
    }


def layer_brief(layer) -> dict[str, Any]:
    """One layer, briefly. An anonymous layer uses the name husd attaches.

    Nearly every layer in a Houdini LOP stage is anonymous. Just showing the identifier
    would be an address like `anon:0000000041645800:LOP`, which is of no use.
    `husd.GetLabelForLayer` attaches the path of the LOP node that made that layer.
    """
    import husd

    try:
        label = husd.GetLabelForLayer(layer)
    except Exception:
        label = layer.GetDisplayName()

    try:
        editors = [node.path() for node in husd.GetEditorNodesForLayer(layer)]
    except Exception:
        editors = []

    return {
        "identifier": layer.identifier,
        "label": label,
        "anonymous": layer.anonymous,
        "editor_nodes": editors,
    }


# ---- Paths that change the scene ----------------------------------------

_HEADER = "# Authored by houdini_mcp_lop. Edit freely - this is plain USD."


def python_lop_code(body: str, spec: Any) -> str:
    """Build the code to put in a pythonscript LOP.

    `spec` is serialized as JSON and embedded in the code. The code is self-contained and does not import
    this pack, so it cooks even when the scene is opened on a machine without the pack.
    """
    # json.dumps escapes quotes, so it is safe inside r\"\"\" ... \"\"\".
    payload = json.dumps(spec, indent=4)
    return f'{_HEADER}\nimport json\n\nfrom pxr import Sdf, Usd\n\nnode = hou.pwd()\nstage = node.editableStage()\nspec = json.loads(r"""{payload}""")\n\n{body}'


def insert_lop(
    lop: hou.LopNode, type_name: str, name: str, comment: str
) -> tuple[hou.LopNode, list[str]]:
    """Insert a node right after `lop`. The node made and the downstream nodes reconnected.

    Connections that originally went from `lop`'s output are reconnected after the new node (splice). That way
    the edit is actually reflected downstream. The display flag follows too.

    Args:
        lop: The LOP node that will be the input of the edit.
        type_name: The LOP node type to create.
        name: The new node's name. Name it so the role is visible.
        comment: The node comment. Why this node exists. It stays in Houdini, so in English.
    """
    parent = lop.parent()
    downstream = list(lop.outputConnections())

    node = parent.createNode(type_name, name)
    node.setInput(0, lop)

    # A comment cannot be set at node creation time. Set it right after creating, and make it
    # visible in the network view too.
    node.setComment(comment)
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    rewired = []
    for connection in downstream:
        target = connection.outputNode()
        target.setInput(connection.inputIndex(), node, 0)
        rewired.append(target.path())

    if lop.isDisplayFlagSet():
        node.setDisplayFlag(True)
    node.moveToGoodPosition()

    return node, rewired


def resolve_target(path: str) -> tuple[hou.Node, hou.LopNode | None]:
    """Where to put a new LOP node. (parent network, the LOP node that will be the input or None).

    Given a LOP node, insert after it. Given a LOP network, insert after the display node,
    and if the network is empty (no display node), create without an input -
    that is the case when first bringing a camera or SOP geometry into an empty /stage.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Pass a LOP node path or a LOP network path (usually /stage)."
        )
    if isinstance(node, hou.LopNode):
        return node.parent(), node
    if node.childTypeCategory() == hou.lopNodeTypeCategory():
        return node, node.displayNode()
    raise ValueError(
        f"{path} is neither a LOP node nor a LOP network (type {node.type().name()}). "
        f"Pass a LOP node path or a LOP network path (usually /stage)."
    )


def place_lop(
    target: str, type_name: str, name: str, comment: str
) -> tuple[hou.LopNode, list[str]]:
    """Insert a node after `target`, or create it without an input if the network is empty.

    Follows the same rules as insert_lop (comment, splice, display flag). When there is no
    input, the new node becomes the display node.
    """
    parent, source = resolve_target(target)
    if source is not None:
        return insert_lop(source, type_name, name, comment)

    node = parent.createNode(type_name, name)
    node.setComment(comment)
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    node.setDisplayFlag(True)
    node.moveToGoodPosition()
    return node, []


def author_python(
    lop: hou.LopNode,
    name: str,
    comment: str,
    code: str,
) -> dict[str, Any]:
    """Insert a pythonscript LOP right after `lop` to write values to the stage."""
    node, rewired = insert_lop(lop, "pythonscript", name, comment)
    node.parm("python").set(code)
    return {"node": node, "rewired": rewired}


SET_ATTR_BODY = '''\
for item in spec:
    prim = stage.GetPrimAtPath(item["prim"])
    if not prim:
        raise hou.NodeError("No such prim: " + item["prim"])

    if item.get("apply") and not prim.HasAPI(item["apply"]):
        prim.ApplyAPI(item["apply"])

    attr = prim.GetAttribute(item["name"])
    if not attr:
        attr = prim.CreateAttribute(
            item["name"], Sdf.ValueTypeNames.Find(item["type"])
        )

    value = item["value"]
    type_name = attr.GetTypeName()
    if type_name == Sdf.ValueTypeNames.Asset and isinstance(value, str):
        value = Sdf.AssetPath(value)
    else:
        python_class = type_name.type.pythonClass
        if python_class is not None and value is not None:
            value = python_class(value)

    if item["time"] is None:
        attr.Set(value)
    else:
        attr.Set(value, item["time"])
'''
"""The pythonscript body that sets attributes.

`spec` is a list of {prim, name, type, value, time, apply?} dictionaries. One item is
one attribute, and the whole list is one node (the values of set_usd_attribute). Light
attributes are attributes after all, so they are written by this path. If `apply` is present, that API schema (e.g.
ShapingAPI) is applied first - the renderer reads shaping/shadow attributes only when the API is attached.
Which API to apply is decided by the tool from the schema registry and written into spec (the generated code does not
import this pack). `hou.NodeError` shows up on the node as a cook error.
"""


def attr_spec(
    primpath: str,
    name: str,
    type_name: str,
    value: Any,
    time: float | None = None,
    apply: str | None = None,
) -> dict[str, Any]:
    """One item that SET_ATTR_BODY consumes."""
    spec = {
        "prim": primpath,
        "name": name,
        "type": type_name,
        "value": value,
        "time": time,
    }
    if apply:
        spec["apply"] = apply
    return spec


def author_attributes(
    lop: hou.LopNode, name: str, comment: str, spec: list[dict[str, Any]]
) -> dict[str, Any]:
    """Set several attributes with one node."""
    return author_python(lop, name, comment, python_lop_code(SET_ATTR_BODY, spec))


def node_report(node: hou.LopNode, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Common report used when returning the node that was made. Always give warnings and errors with it."""
    report: dict[str, Any] = {
        "node": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "errors": list(node.errors()),
        "warnings": list(node.warnings()),
    }
    if extra:
        report.update(extra)
    return report


# ---- Setting LOP parameters by USD name ---------------------------------

CONTROL_SUFFIX = "_control"
"""Suffixes of the paired menu attached to each LOP parameter. set / setnotauthored / block / none etc.

With `none`, no matter what value is put in, it is not written to the stage. Shadow attributes
(`inputs:shadow:*`) and Karma-specific attributes default to `none` (measured on 22.0.368).
The paired name is the USD name with the suffix added and then **encoded**:
`hou.text.encode("inputs:intensity_control")` -> `xn__inputsintensity_control_jeb`.
"""


def usd_parm_names(node: hou.Node) -> dict[str, str]:
    """The node's parameter names -> decoded USD names. The `_control` partners are left out."""
    names: dict[str, str] = {}
    for parm_tuple in node.parmTuples():
        name = parm_tuple.name()
        decoded = hou.text.decode(name) if name.startswith("xn__") else name
        if decoded.endswith(CONTROL_SUFFIX):
            continue
        names[name] = decoded
    return names


def _parm_hint(node: hou.Node, usd_name: str) -> str:
    """When an unknown USD name is received, tell the nearby names along with the encoding rule."""
    decoded = sorted(set(usd_parm_names(node).values()))
    close = difflib.get_close_matches(usd_name, decoded, n=5, cutoff=0.5)
    listed = ", ".join(
        f"{name} (parm {hou.text.encode(name)})" for name in close
    ) or "(nothing similar)"
    return (
        f"{node.type().name()} has no parameter for USD attribute {usd_name!r}. "
        f"LOP parameter names are the USD names punycode-encoded "
        f"(hou.text.encode: {usd_name!r} -> {hou.text.encode(usd_name)!r}). "
        f"Closest: {listed}. If this node type lacks the attribute, author it "
        f"directly on the stage with set_usd_attribute."
    )


def set_usd_parm(node: hou.Node, usd_name: str, value: Any) -> dict[str, Any]:
    """Set a LOP parameter by USD attribute name, and raise the paired `_control` to set.

    The encoded name (`xn__inputsintensity_i0a`) is not hardcoded but made with
    `hou.text.encode`. Vectors are set with `parmTuple`. Returns what was set
    (the encoded name, control before and after).
    """
    encoded = hou.text.encode(usd_name)
    if isinstance(value, (list, tuple)):
        target = node.parmTuple(encoded)
        if target is None:
            raise ValueError(_parm_hint(node, usd_name))
        if len(target) != len(value):
            raise ValueError(
                f"{usd_name!r} is a parameter with {len(target)} components. "
                f"Received: {list(value)!r}"
            )
        target.set(tuple(value))
    else:
        target = node.parm(encoded)
        if target is None:
            tuple_parm = node.parmTuple(encoded)
            if tuple_parm is not None:
                raise ValueError(
                    f"{usd_name!r} is a vector parameter. Pass a list "
                    f"({len(tuple_parm)} components)."
                )
            raise ValueError(_parm_hint(node, usd_name))
        target.set(value)

    report: dict[str, Any] = {"usd": usd_name, "parm": encoded, "control": None}
    control = node.parm(hou.text.encode(usd_name + CONTROL_SUFFIX))
    if control is not None:
        before = control.evalAsString()
        if before != "set":
            control.set("set")
        report["control"] = {"parm": control.name(), "was": before, "now": "set"}
    return report


# ---- Prim selection and bounds ------------------------------------------


def expand_pattern(
    node: hou.LopNode, pattern: str, include_inactive: bool = True
) -> list[str]:
    """A Houdini prim pattern to the actual list of prim paths. If empty, say what to do."""
    rule = hou.LopSelectionRule()
    rule.setPathPattern(pattern)
    rule.setTraversalDemands(
        hou.lopTraversalDemands.NoDemands
        if include_inactive
        else hou.lopTraversalDemands.Default
    )
    try:
        paths = [str(p) for p in rule.expandedPaths(node)]
    except hou.Error as exc:
        raise ValueError(
            f"Could not expand the pattern: {pattern!r} ({exc}). "
            f"Use a form like '/world/ball', '/world/**' or '%type:Mesh'."
        ) from exc
    if not paths:
        raise ValueError(
            f"No prim on the {node.path()} stage matches {pattern!r}. "
            f"Check real paths first with find_prims or list_prims."
        )
    return paths


def world_bound(stage, paths: list[str], frame: float | None = None):
    """Sum of the prims' world bounds. [min, max, center, radius], or None if empty.

    radius is half the bound's diagonal - this one sphere contains all the targets.
    """
    from pxr import Gf, Usd, UsdGeom

    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
    cache = UsdGeom.BBoxCache(time, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    total = Gf.Range3d()
    for path in paths:
        prim = (
            stage.GetPseudoRoot() if path in ("", "/") else stage.GetPrimAtPath(path)
        )
        if not prim:
            continue
        rng = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if not rng.IsEmpty():
            total.UnionWith(rng)
    if total.IsEmpty():
        return None
    lo, hi = total.GetMin(), total.GetMax()
    center = (lo + hi) * 0.5
    radius = max((hi - lo).GetLength() * 0.5, 1e-6)
    return [list(lo), list(hi), list(center), radius]


def up_vector(stage) -> tuple[float, float, float]:
    """The unit vector of the stage's up axis. Houdini's default is Y."""
    from pxr import UsdGeom

    if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z:
        return (0.0, 0.0, 1.0)
    return (0.0, 1.0, 0.0)


def look_at_rotation(eye, target, up) -> list[float]:
    """Rotation [rx, ry, rz] (degrees, xyz order) that makes the -Z axis look from eye toward target.

    Both cameras and lights look along local -Z. Extracted in the same order as LOP's default
    transform order (srt, xyz) (measured on 22.0.368: looking at the origin from +Z gives [0, 0, 0]).
    """
    matrix = hou.hmath.buildRotateLookAt(
        hou.Vector3(eye), hou.Vector3(target), hou.Vector3(up)
    )
    return list(matrix.extractRotates(transform_order="srt", rotate_order="xyz"))


def set_xform_parms(
    node: hou.Node, translate: list[float] | None, rotate: list[float] | None
) -> None:
    """Set LOP's transform parameters (tx..rz). Vectors are set by component name."""
    for values, parms in (
        (translate, ("tx", "ty", "tz")),
        (rotate, ("rx", "ry", "rz")),
    ):
        if values is None:
            continue
        if len(values) != 3:
            raise ValueError(
                f"translate and rotate must each have exactly three values: {values!r}"
            )
        for value, parm in zip(values, parms):
            node.parm(parm).set(float(value))
