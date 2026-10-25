"""Shared helpers for the whole pack (no tools here).

Holds five things. This pack does not import other tool packs (pack independence),
so every helper it needs lives here and in `_output.py`.

1. **Node resolution and assembly** - takes a SOP path, pulls out the geometry, and
   creates a node next to its input and wires it up (`build`).
2. **Reading skeletons** - a KineFX skeleton is not a special data structure but
   **points and polylines**. `read_skeleton` pulls names, parents, world positions
   and rotation matrices out as numpy arrays in one go.
3. **Reading capture weights** - `boneCapture` is an index-pair attribute. The layout
   was confirmed by measurement (see the `read_capture` comment below). 100k points
   are read in one go with numpy. `weight_summary` produces the sum and
   influence-count distributions.
4. **Deriving parent indices** - skeletons without `parent_idx` (e.g. imported from
   FBX) get their parents from the polylines. It is a small Python loop that runs
   only as many times as there are joints (see the `_derive_parents` comment).
5. **Clip info** - unpacks the `clipinfo` detail dictionary into scene frames.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any, Sequence

import hou
import numpy

BONE_CAPTURE = "boneCapture"
"""Name of the point attribute holding the skin weights. A Houdini-wide convention."""

CAPTURE_PATH_PROP = "pCaptPath"
CAPTURE_DATA_PROP = "pCaptData"
"""Property names of the index-pair table: the joint names and the inverse bind matrices respectively."""

TRANSFORM_ATTRIB = "transform"
"""World rotation/scale of a joint. A matrix3 (9 floats). The position is held by P."""

PARENT_ATTRIB = "parent_idx"
"""Parent point number enabled by rigdoctor. If absent, derived from the polylines."""

NAME_ATTRIB = "name"
"""Joint name. Without it the geometry cannot be treated as a skeleton."""

WEIGHT_TOLERANCE = 1e-4
"""A weight sum deviating from 1 by more than this is treated as a problem. Kept larger than float32 accumulation error."""


# --------------------------------------------------------------------------
# Node resolution and assembly
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """Get a SOP node. If it is not one, fail and say what to pass instead."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network with list_children first."
        )
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass a SOP path, e.g. /obj/character/skeleton"
        )
    return node


def geometry_of(node: hou.SopNode) -> hou.Geometry:
    """Cook a SOP and fetch its geometry. A cook failure passes the node error through unchanged."""
    try:
        node.cook()
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
            f"Fix its parameters and input connections, then call again."
        ) from exc

    geo = node.geometry()
    if geo is None:
        raise ValueError(
            f"Could not read geometry from {node.path()}. "
            f"Check that its inputs are connected."
        )
    return geo


def geometry_at(path: str) -> tuple[hou.SopNode, hou.Geometry]:
    """Get the node and its geometry together from one path."""
    node = require_sop(path)
    return node, geometry_of(node)


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. State why this node exists, specifically, e.g. "
            "'Capture tube skin to 3 joints, 2 influences'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """Attach a comment and show it in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """Skip entries whose value is None. Vectors are set through the parmTuple."""
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"{_parm_hint(node, name)}"
            )
        tuple_parm.set(tuple(value))


def _parm_hint(node: hou.Node, name: str) -> str:
    """Candidates to attach to a wrong parameter name, so it can be fixed without another lookup."""
    names = sorted({p.name() for p in node.parms()} | {t.name() for t in node.parmTuples()})
    close = difflib.get_close_matches(name, names, n=5, cutoff=0.5)
    if close:
        return f"Similar names: {', '.join(close)}."
    return f"Some existing names: {', '.join(names[:12])}. See list_parms for all."


def build(
    source: hou.SopNode,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    extra_inputs: Sequence[hou.SopNode | None | tuple[hou.SopNode, int]] = (),
    source_output: int = 0,
    display: bool = False,
) -> hou.SopNode:
    """Create a node next to the input SOP and wire it up.

    Attaches a comment and shows it in the network view. The display/render flags move
    to the new node only when display=True - by default the currently visible node stays.

    For nodes with several outputs (fbxcharacterimport, rigmatchpose, etc.), pick which
    output to wire with `source_output` and the `(node, output number)` pairs in `extra_inputs`.
    """
    require_comment(comment)

    parent = source.parent()
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with node_type_info that the type is valid in that network. ({exc})"
        ) from exc

    node.setInput(0, source, source_output)
    for index, extra in enumerate(extra_inputs, start=1):
        if extra is None:
            continue
        if isinstance(extra, tuple):
            node.setInput(index, extra[0], extra[1])
        else:
            node.setInput(index, extra)

    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # Layout does not affect the result. A failure here must not fail the tool.
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return node


def same_parent_hint(first: hou.Node, second: hou.Node) -> None:
    """Check that two nodes are in the same network.

    Houdini cannot wire inputs across networks. Left alone, `setInput` fails silently
    and the node cooks without an input, giving a misleading error, so we stop it here.

    HOM returns a fresh wrapper object each time even for the same node, so compare
    by path rather than with `is` or `==`.
    """
    if first.parent().path() != second.parent().path():
        raise ValueError(
            f"{first.path()} and {second.path()} are in different networks "
            f"({first.parent().path()} vs {second.parent().path()}). "
            f"Houdini cannot wire inputs across networks. Move them into the same geo "
            f"node or pull one in with an object_merge, then call again."
        )


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """Bounding box in a JSON-serializable shape."""
    if not bbox.isValid():
        return {"min": [], "max": [], "size": [], "center": []}
    minvec, maxvec = bbox.minvec(), bbox.maxvec()
    size, center = bbox.sizevec(), bbox.center()
    return {
        "min": [minvec[0], minvec[1], minvec[2]],
        "max": [maxvec[0], maxvec[1], maxvec[2]],
        "size": [size[0], size[1], size[2]],
        "center": [center[0], center[1], center[2]],
    }


def node_brief(node: hou.SopNode) -> dict[str, Any]:
    """Minimal info pointing at a created node. Always includes the comment."""
    return {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "warnings": list(node.warnings()),
    }


# --------------------------------------------------------------------------
# Bulk attribute reads
# --------------------------------------------------------------------------


def point_floats(geo: hou.Geometry, name: str, size: int) -> numpy.ndarray:
    """Point float attribute as a (point count, size) numpy array.

    Takes the bytes whole through `*AsString` and drops them in with `numpy.frombuffer`.
    No Python point loop (README principle 3).
    """
    raw = geo.pointFloatAttribValuesAsString(name, hou.numericData.Float32)
    array = numpy.frombuffer(raw, dtype=numpy.float32)
    return array.reshape(-1, size) if size > 1 else array.reshape(-1)


def point_ints(geo: hou.Geometry, name: str) -> numpy.ndarray:
    """Point int attribute as a numpy array."""
    raw = geo.pointIntAttribValuesAsString(name, hou.numericData.Int32)
    return numpy.frombuffer(raw, dtype=numpy.int32)


# --------------------------------------------------------------------------
# Skeleton
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Skeleton:
    """A skeleton geometry read into numpy.

    The actual KineFX skeleton schema is this (measured):

        P             point position = world position of the joint
        name          joint name (string)
        transform     world rotation/scale matrix3 (9 floats)
        parent_idx    parent point number. Present only when rigdoctor has enabled it
        polyline prim  connects points in parent -> child order
    """

    names: list[str]
    parents: numpy.ndarray  # (n,) int32, -1 for the root
    positions: numpy.ndarray  # (n, 3) float32
    transforms: numpy.ndarray | None  # (n, 3, 3) float32
    parent_source: str

    @property
    def count(self) -> int:
        return len(self.names)

    def roots(self) -> list[int]:
        return [int(i) for i in numpy.flatnonzero(self.parents < 0)]

    def children(self) -> list[list[int]]:
        """Child list per parent. Built with one sweep over the parent array."""
        out: list[list[int]] = [[] for _ in range(self.count)]
        for child, parent in enumerate(self.parents.tolist()):
            if 0 <= parent < self.count:
                out[parent].append(child)
        return out

    def depths(self) -> numpy.ndarray:
        """Depth from the root. Joints caught in a cycle stay at -1."""
        depth = numpy.full(self.count, -1, dtype=numpy.int32)
        children = self.children()
        stack = [(root, 0) for root in self.roots()]
        while stack:
            index, level = stack.pop()
            if depth[index] >= 0:
                continue
            depth[index] = level
            stack.extend((child, level + 1) for child in children[index])
        return depth

    def index_of(self, name: str) -> int:
        """Find a joint index by name. If missing, suggest similar names."""
        try:
            return self.names.index(name)
        except ValueError:
            pass
        lowered = name.lower()
        close = [n for n in self.names if lowered in n.lower()][:8]
        hint = ", ".join(close) if close else ", ".join(self.names[:10])
        raise ValueError(
            f"No joint {name!r}. Check names with list_joints. "
            f"Similar names: {hint}"
        )

    def descendants(self, index: int, inclusive: bool = True) -> list[int]:
        """The joint itself and all its descendants. These are the points that must move together when posing."""
        children = self.children()
        out: list[int] = []
        stack = [index]
        seen = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            out.append(current)
            stack.extend(children[current])
        if not inclusive:
            out = [i for i in out if i != index]
        return sorted(out)

    def chain_to_root(self, index: int) -> list[str]:
        """Name path from the root to this joint. Stops there if there is a cycle."""
        path: list[int] = []
        seen: set[int] = set()
        current = index
        while 0 <= current < self.count and current not in seen:
            seen.add(current)
            path.append(current)
            current = int(self.parents[current])
        return [self.names[i] for i in reversed(path)]


def read_skeleton(geo: hou.Geometry, path: str = "") -> Skeleton:
    """Read a skeleton geometry into numpy arrays.

    Without a `name` point attribute it is not a skeleton. In that case, fail and say
    what to pass instead.
    """
    if geo.findPointAttrib(NAME_ATTRIB) is None:
        existing = ", ".join(a.name() for a in geo.pointAttribs()) or "(none)"
        raise ValueError(
            f"{path or 'This geometry'} is not a skeleton: it has no point attribute "
            f"{NAME_ATTRIB!r} holding joint names. Point attributes present: {existing}. "
            f"Build one with create_skeleton or pass a node downstream of kinefx::rigdoctor."
        )

    names = list(geo.pointStringAttribValues(NAME_ATTRIB))
    positions = point_floats(geo, "P", 3)

    if geo.findPointAttrib(PARENT_ATTRIB) is not None:
        parents = point_ints(geo, PARENT_ATTRIB).astype(numpy.int32)
        source = PARENT_ATTRIB
    else:
        parents = _derive_parents(geo)
        source = "polyline prims"

    transforms = None
    attrib = geo.findPointAttrib(TRANSFORM_ATTRIB)
    if attrib is not None and attrib.size() == 9:
        transforms = point_floats(geo, TRANSFORM_ATTRIB, 9).reshape(-1, 3, 3)

    return Skeleton(
        names=names,
        parents=parents,
        positions=positions,
        transforms=transforms,
        parent_source=source,
    )


def _derive_parents(geo: hou.Geometry) -> numpy.ndarray:
    """Derive parent point numbers from the polylines. Within a polyline, the point just before is the parent.

    This is the only place with a Python prim loop, because there is no bulk path: no
    geometry intrinsic gives the whole vertex-to-point mapping (measured), and
    attribwrangle is a subnet so it has no verb (`nodeVerb("attribwrangle")` is None).

    It is not a problem because **skeletons are small**. The bone count equals the
    joint count, at most a few hundred. The data that actually grows in this pack is
    the skin weights (100k points x influence count), and `read_capture` reads those
    entirely with numpy.

    Skeletons that already have `parent_idx` (those that went through
    kinefx::rigdoctor) never come down this path.
    """
    count = geo.pointCount()
    parents = numpy.full(count, -1, dtype=numpy.int32)
    if count == 0:
        return parents
    for prim in geo.prims():
        points = prim.points()
        for slot in range(1, len(points)):
            parents[points[slot].number()] = points[slot - 1].number()
    return parents


def skeleton_at(path: str) -> tuple[hou.SopNode, hou.Geometry, Skeleton]:
    """Get the node, geometry and skeleton together from one path."""
    node, geo = geometry_at(path)
    return node, geo, read_skeleton(geo, path)


# --------------------------------------------------------------------------
# Capture weights
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Capture:
    """`boneCapture` read into numpy.

    The layout was confirmed by measurement. `boneCapture` is a float point attribute
    with the **Index Pair** qualifier, and its size is `2 * max influence count`. The values are

        [joint index 0, weight 0, joint index 1, weight 1, ...]

    **interleaved** like that. The joint index of an unused slot is
    -1.

    The names the joint indices point to are in `pCaptPath` of the index-pair table
    attached to the attribute (`hou.Attrib.indexPairPropertyTables`). `pCaptData` of
    the same table is 20 floats, and the first 16 are the joint's **inverse bind world
    matrix** (row-major, translation in row 3). The last 4 are taper/cap values and
    are not used for skinning.
    """

    joints: list[str]
    bind_inverse: numpy.ndarray  # (m, 4, 4) float64
    indices: numpy.ndarray  # (n, k) int32, -1 for empty slots
    weights: numpy.ndarray  # (n, k) float32

    @property
    def point_count(self) -> int:
        return int(self.indices.shape[0])

    @property
    def max_influences(self) -> int:
        return int(self.indices.shape[1])

    def bind_positions(self) -> numpy.ndarray:
        """Bind-pose world position of each joint. Obtained by inverting the inverse bind matrix."""
        if not len(self.joints):
            return numpy.zeros((0, 3))
        out = numpy.zeros((len(self.joints), 3))
        for i, matrix in enumerate(self.bind_inverse):
            try:
                out[i] = numpy.linalg.inv(matrix)[3, :3]
            except numpy.linalg.LinAlgError:
                # A singular matrix gives no bind position. validate_rig catches it.
                out[i] = numpy.nan
        return out


def read_capture(geo: hou.Geometry, path: str = "") -> Capture:
    """Read the capture weights from a skin geometry into numpy."""
    attrib = geo.findPointAttrib(BONE_CAPTURE)
    if attrib is None:
        existing = ", ".join(a.name() for a in geo.pointAttribs()) or "(none)"
        # kinefx::capturepackedgeo matches joints by the skin's prim name. If name is on the
        # point, there are 0 matches and boneCapture is never created (reproduced 2026-10-07, no warning).
        raise ValueError(
            f"{path or 'This geometry'} has no skin weights ({BONE_CAPTURE}). "
            f"Point attributes present: {existing}. Bind it to a skeleton with "
            f"capture_skin first. If it comes from kinefx::capturepackedgeo, the packed "
            f"pieces need `name` as a prim attribute matching the joint names; a point "
            f"`name` (what copy_to_points leaves) matches nothing and no capture is written."
        )
    if attrib.size() % 2:
        raise ValueError(
            f"{BONE_CAPTURE} has size {attrib.size()}, which cannot be split into "
            f"index/weight pairs. The attribute is corrupt; recapture with capture_skin."
        )

    raw = point_floats(geo, BONE_CAPTURE, attrib.size())
    pairs = raw.reshape(geo.pointCount(), -1, 2)
    indices = pairs[:, :, 0].astype(numpy.int32)
    weights = numpy.ascontiguousarray(pairs[:, :, 1])

    joints: list[str] = []
    bind: list[numpy.ndarray] = []
    tables = attrib.indexPairPropertyTables()
    if tables:
        table = tables[0]
        for i in range(table.numIndices()):
            joints.append(table.stringPropertyValueAtIndex(CAPTURE_PATH_PROP, i))
            try:
                data = table.floatListPropertyValueAtIndex(CAPTURE_DATA_PROP, i)
            except hou.OperationFailed:
                data = ()
            if len(data) >= 16:
                bind.append(numpy.array(data[:16], dtype=numpy.float64).reshape(4, 4))
            else:
                bind.append(numpy.eye(4))

    bind_inverse = (
        numpy.stack(bind) if bind else numpy.zeros((0, 4, 4), dtype=numpy.float64)
    )
    return Capture(
        joints=joints, bind_inverse=bind_inverse, indices=indices, weights=weights
    )


def capture_at(path: str) -> tuple[hou.SopNode, hou.Geometry, Capture]:
    """Get the node, geometry and capture together from one path."""
    node, geo = geometry_at(path)
    return node, geo, read_capture(geo, path)


def effective_weights(capture: Capture) -> numpy.ndarray:
    """Weight array with empty slots (joint index -1) erased to 0."""
    return numpy.where(capture.indices >= 0, capture.weights, 0.0)


def sample_indices(count: int, limit: int) -> list[int]:
    """Thin out evenly when there are many items. Does not return the original as is."""
    if count <= limit:
        return list(range(count))
    return [int(i) for i in numpy.linspace(0, count - 1, limit).round().astype(int)]


def weight_summary(capture: Capture) -> dict[str, Any]:
    """Sum and influence-count distributions. Shared by capture_skin, weight_stats, fix_weights and import_character."""
    weights = effective_weights(capture)
    if not capture.point_count:
        return {"points": 0}

    totals = weights.sum(axis=1)
    influences = (weights > 0).sum(axis=1)
    off = numpy.abs(totals - 1.0) > WEIGHT_TOLERANCE
    counts = numpy.bincount(influences, minlength=capture.max_influences + 1)

    return {
        "points": capture.point_count,
        "sum": {
            "min": float(totals.min()),
            "max": float(totals.max()),
            "mean": float(totals.mean()),
            "not_one": int(off.sum()),
            "tolerance": WEIGHT_TOLERANCE,
        },
        "influences_per_point": {
            "min": int(influences.min()),
            "max": int(influences.max()),
            "mean": float(influences.mean()),
            "histogram": {str(i): int(c) for i, c in enumerate(counts) if c},
        },
        "unweighted_points": int((totals <= 0).sum()),
        "negative_weights": int((weights < 0).sum()),
    }


# --------------------------------------------------------------------------
# Clip info
# --------------------------------------------------------------------------

CLIPINFO_ATTRIB = "clipinfo"
"""The detail dictionary attribute where KineFX records the animation range.

Measured (22.0.368): `{'name': ..., 'range': Vector2(start sec, end sec), 'rate': 24.0,
'source_range': ..., 'source_rate': 30.0}`. range is **scene time in seconds**.
FBX character import's Animated Pose and MotionClip attach this.
"""


def clip_info(geo: hou.Geometry | None) -> dict[str, Any] | None:
    """Unpack clipinfo into scene frames. None if absent.

    The frame is `time * scene fps + 1` (Houdini's time-to-frame convention).
    """
    if geo is None or geo.findGlobalAttrib(CLIPINFO_ATTRIB) is None:
        return None
    raw = geo.attribValue(CLIPINFO_ATTRIB)
    if not isinstance(raw, dict):
        return None
    fps = hou.fps()
    out: dict[str, Any] = {
        "name": str(raw.get("name", "")),
        "rate": float(raw.get("rate", fps)),
    }
    span = raw.get("range")
    if span is not None and len(span) >= 2:
        start_time, end_time = float(span[0]), float(span[1])
        out["time_range"] = [start_time, end_time]
        out["frame_range"] = [
            round(start_time * fps + 1.0, 4),
            round(end_time * fps + 1.0, 4),
        ]
        out["animated"] = end_time > start_time
    source_rate = raw.get("source_rate")
    if source_rate is not None:
        out["source_rate"] = float(source_rate)
    return out


def orthonormal(matrices: numpy.ndarray) -> numpy.ndarray:
    """Strip scale from (n, 3, 3) rotation matrices. Normalizes each row's length to 1.

    A KineFX `transform` may have scale mixed into the rotation (FBX unit conversion, etc.).
    Only the pure rotation is used when measuring angles.
    """
    matrices = matrices.astype(numpy.float64)
    lengths = numpy.linalg.norm(matrices, axis=2, keepdims=True)
    lengths[lengths < 1e-12] = 1.0
    return matrices / lengths


def rotation_angles(first: numpy.ndarray, second: numpy.ndarray) -> numpy.ndarray:
    """Angle in degrees between two (n, 3, 3) rotation sets. Computed from the trace of R1 * R2^T."""
    delta = first @ numpy.transpose(second, (0, 2, 1))
    trace = numpy.clip((numpy.trace(delta, axis1=1, axis2=2) - 1.0) / 2.0, -1.0, 1.0)
    return numpy.degrees(numpy.arccos(trace))
