"""Helpers shared by `diagnose.py` and `constraints.py`.

It is not in TOOL_MODULES, so it is not registered as a tool. If this breaks, the
two files that use this module die together - so nothing beyond a hou/numpy combination goes in.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, NamedTuple, Sequence

import hou
import numpy

MAX_LIMIT = 50

# The SOP-level "RBD Bullet Solver" SOP (type name rbdbulletsolver, including the version suffix) is
# not supported, by settled decision - it hides a DOP inside so the user cannot see the dopnet directly
# (measured: /dopnet/bulletrbdsolver1 (rigidbodysolver) and /dopnet/constraintnetwork
# are created automatically inside). Instead, place an RBD Bullet Solver DOP directly inside a dopnet and give
# its output, or the SOP that comes out of dopimport.
_UNSUPPORTED_SOP_SOLVER_PREFIXES = ("rbdbulletsolver",)


def _require_sop(path: str) -> hou.SopNode:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is not a SOP ({node.type().category().name()}). Pass the path of a SOP "
            f"that outputs RBD pieces, e.g. rbdmaterialfracture, assemble, dopimport"
        )
    base_type = node.type().name().split("::", 1)[0]
    if base_type in _UNSUPPORTED_SOP_SOLVER_PREFIXES:
        raise ValueError(
            f"{path} is a SOP-level RBD Bullet Solver ({node.type().name()}). "
            f"This pack only handles dopnet-based simulations: the SOP solver hides its DOPs, "
            f"so the DOP diagnostic tools cannot see inside. Build a dopnet yourself, place a "
            f"Bullet RBD Solver DOP in it, then pass the dopnet's output SOP or a dopimport SOP path."
        )
    return node


def _port(node: hou.SopNode, output: int) -> None:
    labels = list(node.outputLabels())
    if output < 0 or output >= len(labels):
        listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
        raise ValueError(f"{node.path()} has no output {output}. Output ports: {listed}")


def _geometry(node: hou.SopNode, output: int, frame: float | None = None) -> hou.Geometry:
    _port(node, output)
    geo = node.geometry(output) if frame is None else node.geometryAtFrame(frame, output)
    if geo is None:
        raise ValueError(
            f"Could not read output {output} of {node.path()}. Check the cook errors with node_errors."
        )
    return geo


class Pieces(NamedTuple):
    """Name, center and size per piece. Read into the same shape even if the geometry layout differs."""

    names: list[str]
    centers: numpy.ndarray
    extents: numpy.ndarray | None
    """bbox size (n, 3). None for a point output that has no piece shape."""
    kind: str
    """packed / polygons / points"""


def _pieces(geo: hou.Geometry, path: str) -> Pieces:
    """Read the RBD pieces. Accepts three layouts.

    - packed: assemble, solver output (when the input is packed). One prim is one piece.
    - polygons: output of rbdmaterialfracture, voronoifracture. Prims with the same name are one piece.
      The RBD Bullet Solver makes this packed by itself (measured).
    - points: output of DOP Import (Import Style=Create Points to Represent Objects).
      One point is one piece. The lightest.
    """
    total = geo.intrinsicValue("primitivecount")
    packed = geo.countPrimType(hou.primType.PackedPrim)
    if total == 0:
        if geo.intrinsicValue("pointcount") and geo.findPointAttrib("name") is not None:
            return Pieces(list(geo.pointStringAttribValues("name")), _positions(geo), None, "points")
        raise ValueError(
            f"{path} has no pieces: no prims and no points with a name attribute. "
            f"Check that the output number is the one that produces pieces."
        )
    if packed == total:
        extents = numpy.array([
            (b[1] - b[0], b[3] - b[2], b[5] - b[4])
            for b in (prim.intrinsicValue("bounds") for prim in geo.prims())
        ])
        return Pieces(_names(geo), _positions(geo), extents, "packed")
    if packed:
        raise ValueError(
            f"{path} mixes {packed} packed prims with {total - packed} regular prims. "
            f"Make the pieces uniform: pack all of them or unpack all of them."
        )
    if geo.findPrimAttrib("name") is None:
        raise ValueError(
            f"The polygons of {path} have no name prim attribute, so pieces cannot be separated. "
            f"Bullet splits pieces by name. Pass rbdmaterialfracture/voronoifracture output, "
            f"or add the attribute with a name SOP."
        )
    points = _positions(geo)
    members: dict[str, list[int]] = {}
    for prim, name in zip(geo.prims(), geo.primStringAttribValues("name")):
        members.setdefault(name, []).extend(v.point().number() for v in prim.vertices())
    lows = numpy.array([points[idx].min(axis=0) for idx in members.values()])
    highs = numpy.array([points[idx].max(axis=0) for idx in members.values()])
    return Pieces(list(members), (lows + highs) / 2, highs - lows, "polygons")


def _names(geo: hou.Geometry) -> list[str]:
    """Name per packed prim. If the prim has no name, use the name of that prim's point."""
    if geo.findPrimAttrib("name") is not None:
        return list(geo.primStringAttribValues("name"))
    if geo.findPointAttrib("name") is not None:
        point_names = geo.pointStringAttribValues("name")
        return [point_names[prim.vertices()[0].point().number()] for prim in geo.prims()]
    raise ValueError(
        "The pieces have no name attribute. Bullet tells pieces apart by name. "
        "Turn on Create Name Attribute in assemble."
    )


def _positions(geo: hou.Geometry) -> numpy.ndarray:
    """One point per packed prim. The point order equals the prim order."""
    return numpy.asarray(geo.pointFloatAttribValues("P"), dtype=numpy.float64).reshape(-1, 3)


def _sig(value: Any) -> float:
    """Four significant digits. Truncating by decimal places makes the volume of a thin fragment look like 0.0."""
    return float(f"{float(value):.4g}")


def _percentiles(values: numpy.ndarray) -> dict[str, float] | None:
    if values.size == 0:
        return None
    return {f"p{p}": _sig(numpy.percentile(values, p)) for p in (1, 10, 50, 90, 99)}


def _patterns(text: str) -> list[str]:
    return [p for p in text.split() if p]


def _matches(name: str, patterns: Sequence[str]) -> bool:
    import fnmatch

    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


# --------------------------------------------------------------------------
# Shared by constraint geometry - used together by rbd_piece_stats and rbd_constraint_stats.
# --------------------------------------------------------------------------

# Measured (Houdini 22.0.368, rbdconstraintproperties): if pieces (assemble output) go into input 0,
# the connectadjacentpieces output goes into input 1 ("Constraint Geometry"), and
# default parameters are kept - even without UI painting - constraint prims come out as is on
# output 1 ("Constraint Geometry"). With constrainttype=glue (default), constraint_name="Glue"
# and the prim attributes strength/propagate_rate/propagationiterations/
# impulse_halflife are carried together. With hard, constraint_name="Hard" and
# cfm/erp/constraint_type/numiterations/disablecollisions; with soft,
# constraint_name="Soft" and stiffness/dampingratio/numiterations/
# enableplasticity/enableangular... are carried. The point name (piece connection) also
# remains as is on output 1 - it is not erased. (The earlier version's claims that "it is not
# filled by parameters alone" and "the Constraint Geometry output erases the point name" were mismeasured -
# the test wired only input 0 and left input 1 (Constraint Geometry) empty, so
# no prims came out at all.)
CONSTRAINT_NAME_ATTRIB = "constraint_name"

# Candidate names of the string attribute that marks the kind of constraint (glue/hard/soft/custom).
# constraint_name is the proper contract - without it the Bullet RBD Solver gives a cook error
# "Missing constraint_name primitive attribute on constraints". The fallback to the prim
# "name" targets setups that build constraints directly in code (e.g. setting s@name instead of s@constraint_name
# with a wrangle), but whether rbdconstraintsfromlines/
# rbdconstraintsfromrules really fill a value that fits this fallback has not been confirmed
# - measuring the two nodes with default parameters showed neither name nor constraint_name on
# output 1 (Constraint Geometry) (rbdconstraintsfromlines had no attribute
# at all, and rbdconstraintsfromrules had only restlength). So
# constraint_type_values gives a hint together with this fallback, "the piece name may be
# mistaken for the constraint kind" - until verification is settled, the result is not trusted as is.
CONSTRAINT_TYPE_ATTRIBS = (CONSTRAINT_NAME_ATTRIB, "name")

# Strength of one constraint (strength). Measured: a glue constraint (rbdconstraintproperties default)
# carries the prim attribute "strength" directly - it does not exist only as a parameter.
# hard/soft constraints use differently named parameters (cfm/erp, stiffness/dampingratio) -
# see TYPE_PARAM_ATTRIBS.
CONSTRAINT_STRENGTH_ATTRIBS = ("strength",)

# Prim attribute names that express strength, per constraint_name value (lowercase). All measured on the
# constrainttype=glue/hard/soft output of rbdconstraintproperties (output 1, Constraint
# Geometry) (Houdini 22.0.368).
TYPE_PARAM_ATTRIBS: dict[str, tuple[str, ...]] = {
    "glue": ("strength", "propagate_rate"),
    "hard": ("cfm", "erp"),
    "soft": ("stiffness", "dampingratio"),
}


def _string_attrib_values(geo: hou.Geometry, owner: str, name: str) -> list[str] | None:
    if owner == "prim":
        if geo.findPrimAttrib(name) is None:
            return None
        return list(geo.primStringAttribValues(name))
    if geo.findPointAttrib(name) is None:
        return None
    return list(geo.pointStringAttribValues(name))


def constraint_type_values(geo: hou.Geometry) -> tuple[str, list[str], bool] | None:
    """Find the prim attribute that holds the kind string for each constraint. None if not found.

    Look only in prims - not in points. The point "name" of constraint geometry is almost
    always the piece connection (which piece joins which piece), not the constraint kind.
    If points are searched here too, a piece name gets mistaken for a constraint kind (measured - this bug
    was actually hit).

    The third value is whether the fallback (prim "name") was used - True means constraint_name was
    absent and "name" was used instead, and this fallback has not been verified on rbdconstraintsfromlines/
    rbdconstraintsfromrules (see the CONSTRAINT_TYPE_ATTRIBS comment)
    - the caller must attach a hint.
    """
    for name in CONSTRAINT_TYPE_ATTRIBS:
        values = _string_attrib_values(geo, "prim", name)
        if values is not None:
            return name, values, name != CONSTRAINT_NAME_ATTRIB
    return None


def _attrib_values_at(geo: hou.Geometry, attrib: str, idx: numpy.ndarray) -> numpy.ndarray | None:
    if geo.findPrimAttrib(attrib) is None:
        return None
    return numpy.asarray(geo.primFloatAttribValues(attrib), dtype=numpy.float64)[idx]


def infer_constraint_type(geo: hou.Geometry, name: str, idx: numpy.ndarray) -> str | None:
    """Decide what one constraint_name value really is among glue/hard/soft.

    rbdconstraintproperties can rename them with glue_constraintname/hard_constraintname/
    soft_constraintname (measured), so the name alone does not tell.
    If the name is glue/hard/soft, trust it as is; otherwise tell by the parameters carried -
    in merged geometry, attributes of other kinds also exist with a default of 0, so look not at
    whether they exist but at whether those prims have a non-zero value.
    strength → glue, stiffness/dampingratio → soft, cfm/erp → hard.
    If none of them, None (custom).
    """
    lowered = name.lower()
    if lowered in TYPE_PARAM_ATTRIBS:
        return lowered
    for type_name in ("glue", "soft", "hard"):
        for attrib in TYPE_PARAM_ATTRIBS[type_name]:
            values = _attrib_values_at(geo, attrib, idx)
            if values is not None and values.size and numpy.any(values != 0):
                return type_name
    return None


def constraint_type_indices(type_values: list[str]) -> dict[str, numpy.ndarray]:
    by_type: dict[str, list[int]] = {}
    for i, value in enumerate(type_values):
        by_type.setdefault(value, []).append(i)
    return {k: numpy.asarray(v, dtype=numpy.int64) for k, v in by_type.items()}


def constraint_param_distributions(
    geo: hou.Geometry, type_attrib: str, type_values: list[str]
) -> dict[str, dict[str, Any]]:
    """For each constraint_name value, give the inferred kind (inferred_type) and the distribution of that kind's parameters.

    The kind is decided by infer_constraint_type - a renamed hard constraint ("wall_hard") is
    also caught as hard via cfm/erp. If the kind cannot be decided, inferred_type=None and the parameters are
    left empty. If type_attrib is not constraint_name (the name fallback), the value may not match the
    real kind name, so it is left entirely empty.
    """
    if type_attrib != CONSTRAINT_NAME_ATTRIB:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for type_name, idx in constraint_type_indices(type_values).items():
        inferred = infer_constraint_type(geo, type_name, idx)
        params: dict[str, dict[str, float] | None] = {}
        for attrib in TYPE_PARAM_ATTRIBS.get(inferred or "", ()):
            values = _attrib_values_at(geo, attrib, idx)
            params[attrib] = None if values is None else _percentiles(values)
        out[type_name] = {"inferred_type": inferred, **params}
    return out


def constraint_strength_values(geo: hou.Geometry) -> tuple[str, numpy.ndarray] | None:
    """Find the strength float attribute for each constraint. Prims first, otherwise points."""
    for owner_check, getter in (
        ("prim", geo.findPrimAttrib), ("point", geo.findPointAttrib),
    ):
        for name in CONSTRAINT_STRENGTH_ATTRIBS:
            attrib = getter(name)
            if attrib is None:
                continue
            values = (
                geo.primFloatAttribValues(name) if owner_check == "prim"
                else geo.pointFloatAttribValues(name)
            )
            return name, numpy.asarray(values, dtype=numpy.float64)
    return None


def constraint_counts_per_piece(geo: hou.Geometry) -> dict[str, int]:
    """Constraint count per piece name (point name) in the constraint geometry. 1 per vertex of a constraint prim."""
    if geo.findPointAttrib("name") is None:
        raise ValueError(
            "The constraint geometry points have no name, so it is unknown which piece each constraint attaches to. "
            "Pass the output of connectadjacentpieces or the constraint output (1) of RBD Constraint Properties."
        )
    point_names = geo.pointStringAttribValues("name")
    counts: dict[str, int] = {}
    for prim in geo.prims():
        for vertex in prim.vertices():
            key = point_names[vertex.point().number()]
            counts[key] = counts.get(key, 0) + 1
    return counts
