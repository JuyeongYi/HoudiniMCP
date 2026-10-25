"""Diagnose RBD pieces before a sim and read the simulation frame by frame to see why it collapses.

The target is **only the RBD Bullet Solver DOP inside a dopnet** (a settled decision). The SOP-level
"RBD Bullet Solver" SOP (rbdbulletsolver) hides a whole DOP inside it, so the user
cannot see the dopnet directly and houdini_mcp_dop's test_simulation cannot catch it either, so it is
not supported - `_common._require_sop` rejects that type. Create a dopnet, put a
Bullet RBD Solver DOP inside it, then give the tools here the dopnet's output SOP or a dopimport SOP.
Any SOP that outputs pieces works regardless of shape - packed prims,
polygons grouped by name, points with a name (see _common._pieces).

    rbd_piece_stats      look at the pieces before the sim - real volume and mass, thin fragments,
                         pieces with no constraint, distance between neighboring pieces
    rbd_sim_report       read the sim frame by frame - pieces that moved, broken constraints,
                         things that moved before being hit. The context-independent general-purpose per-frame
                         attribute statistics are done by base's geometry_over_time -
                         this is an RBD-specific reader. It catches early collapse before
                         impact with quiet_until, warns separately about first-step constraint collapse,
                         and knows the three piece representations (packed/polygons/points) and the
                         pivot-based pose correction of the point output directly. This pack is fully independent, so it does not
                         import base.
    (for constraint kind and strength, see constraints.rbd_constraint_stats)

Why it was made (2026-09-13, castle destruction scene): the castle collapsed before it was hit by the
projectile. The cause was misdiagnosed three times - overlap, floor contact, concave pieces - and was actually
thin fragments with almost 0 volume and pieces with no glue attached. Looking at the piece volume distribution and
the constraint count first would have finished it in one go. The bbox size makes a thin plate look big, so it is not
used for judgement.

Measurement notes (Houdini 22.0.368)
- The intrinsic measuredvolume of a PackedFragment is 0 and there is no getEmbeddedGeometry
  either. Unpacking with the unpack verb (0.02 s for 1,062 pieces) and summing the polygons' measuredvolume
  by name is accurate (equal to the tetrahedron sum to the fourth decimal place).
- The piece name is a point attribute on the assemble output, and a prim attribute on the solver output.
- geometryAtFrame(frame, output) does not change the user's current frame.
- For an output that makes one point per piece (DOP Import's Import Style = Create Points to
  Represent Objects, i.e. the same as the Bullet solver's Simulation Points), P (= pivot) is the
  bbox center at the start frame and moves to the center of mass on the first step. A piece standing still looked like it jumped 2 m (v was
  0.005). So the point output takes the next frame as the reference pose.
- The dopnet SOP and the dopimport/dopimportrecords SOP have only one output (measured,
  outputLabels == ('Output 1',)). So the constraint count is read not from another port of the same node
  as the pieces but from a **SOP that fetches the constraints separately** (the constraints of rbd_sim_report).
  A SOP-level solver fetches the Constraint Network geometry inside with DOP Import (Import Style=Fetch,
  Geometry Data Path=ConstraintGeometry) - placing the same setup
  next to the dopnet is enough.
- Even if the pieces barely move, glue can break in bulk on the first step (castle scene: at strength
  200000 the movement was 0.01 m yet 62% broke). The break count and the movement must be looked at separately.
- When taking polygon pieces, the solver ignored the projectile's density attribute (point and prim).
  The solver's Density parameter is respected.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import time
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool

from ._common import (
    MAX_LIMIT,
    Pieces,
    _geometry,
    _matches,
    _names,
    _patterns,
    _percentiles,
    _pieces,
    _port,
    _require_sop,
    _sig,
    constraint_counts_per_piece,
    constraint_type_values,
)

NEIGHBOUR_CHUNK = 512
"""Number of pieces compared at once when counting neighbor distances. So memory does not blow up even with many pieces."""

THIN_RATIO = 0.1
"""If shortest side / longest side is smaller than this, it is treated as a thin plate."""

START_BREAK_WARN = 0.2
"""If more than this many constraints break between the first two samples, it is treated as breaking right at the start."""


# --------------------------------------------------------------------------
# rbd_piece_stats
# --------------------------------------------------------------------------


def _instanced_volumes(geo: hou.Geometry, names: list[str]) -> dict[str, float] | None:
    """PackedGeometry (copytopoints instances etc.) is embedded geometry volume x transform determinant.

    Unpacking 6,141 blocks gives 160,000 polygons, but instances have only a few
    shapes, so each is measured just once by geometryid. A PackedFragment does not give
    embedded geometry (measured), so None is returned and it is handed over to unpack.
    """
    cache: dict[Any, float] = {}
    volumes: dict[str, float] = {}
    for prim, name in zip(geo.prims(), names):
        getter = getattr(prim, "getEmbeddedGeometry", None)
        if getter is None:
            return None
        key = prim.intrinsicValue("geometryid")
        if key not in cache:
            embedded = getter()
            if embedded is None:
                return None
            cache[key] = abs(sum(p.intrinsicValue("measuredvolume") for p in embedded.prims()))
        m = numpy.asarray(prim.intrinsicValue("packedfulltransform"), dtype=numpy.float64).reshape(4, 4)
        volumes[name] = volumes.get(name, 0.0) + cache[key] * abs(float(numpy.linalg.det(m[:3, :3])))
    return volumes


def _volumes(geo: hou.Geometry, kind: str) -> dict[str, float]:
    unpacked = geo
    if kind == "packed":
        try:
            instanced = _instanced_volumes(geo, _names(geo))
        except hou.Error:
            instanced = None
        if instanced is not None:
            return instanced
        unpacked = hou.Geometry()
        verb = hou.sopNodeTypeCategory().nodeVerb("unpack")
        # By default no attributes are passed (transfer_attributes ""). Then the piece
        # names vanish and every volume looks like 0 (measured).
        verb.setParms({"transfer_attributes": "name"})
        verb.execute(unpacked, [geo])
    if unpacked.findPrimAttrib("name") is None:
        return {}
    names = unpacked.primStringAttribValues("name")
    volumes: dict[str, float] = {}
    for prim in unpacked.prims():
        key = names[prim.number()]
        volumes[key] = volumes.get(key, 0.0) + prim.intrinsicValue("measuredvolume")
    return {key: abs(value) for key, value in volumes.items()}


def _nearest_distances(centers: numpy.ndarray) -> numpy.ndarray:
    nearest = numpy.full(len(centers), numpy.inf)
    for start in range(0, len(centers), NEIGHBOUR_CHUNK):
        block = centers[start : start + NEIGHBOUR_CHUNK]
        dist = numpy.linalg.norm(block[:, None, :] - centers[None, :, :], axis=-1)
        rows = numpy.arange(len(block))
        dist[rows, rows + start] = numpy.inf
        nearest[start : start + len(block)] = dist.min(axis=1)
    return nearest


@tool()
def rbd_piece_stats(
    path: str,
    constraints: str | None = None,
    constraints_output: int = 0,
    density: float = 1000.0,
    sliver_volume: float = 0.05,
    output: int = 0,
    limit: int = 10,
) -> dict[str, Any]:
    """Check RBD pieces before the sim and find pieces that would fall apart at the start.

    Per piece it measures the **real volume** (not bbox: thin plates have large bboxes),
    estimated mass, thinness, and how many constraints attach, and gives the distance
    between neighbouring piece centers. The constraints argument here is enough for plain
    constraint counts; for the distribution by constraint **kind** (glue/hard/soft) or
    strength, use rbd_constraint_stats.

    It catches:
    - Thin slivers: pieces with volume below sliver_volume. Attached to a heavy neighbour,
      their constraints snap on the start impact and they fall.
    - Pieces with no constraints at all: they just sit stacked and then collapse. Happens
      when the constraint search radius is smaller than the p99 neighbour distance.
    - Pieces with no name, or mixing packed and regular prims: they will not split into
      rigid bodies.

    Pieces may be packed prims or polygons grouped by name.

    Args:
        path: SOP that outputs the pieces, e.g. rbdmaterialfracture, voronoifracture, assemble
        constraints: SOP that outputs the constraint geometry. If given, constraints per
            piece are counted, e.g. connectadjacentpieces
        constraints_output: Output number of the constraints node. 1 for RBD Constraint Properties.
        density: Density used to estimate mass (kg/m^3). A per-piece density attribute wins.
        sliver_volume: Pieces below this volume count as slivers (m^3).
        output: Output number of the path node.
        limit: Number of pieces in the lists. Max 50.
    """
    if density <= 0:
        raise ValueError(f"density must be greater than 0: {density}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    pieces = _pieces(geo, path)
    if pieces.extents is None:
        raise ValueError(
            f"Output {output} of {path} has only one point per piece, so volume cannot be measured. "
            f"Pass an output that carries the piece shapes (usually output 0, Geometry)."
        )

    names = pieces.names
    extents = pieces.extents
    volumes_by_name = _volumes(geo, pieces.kind)
    volumes = numpy.array([volumes_by_name.get(n, 0.0) for n in names])
    if pieces.kind == "packed" and geo.findPointAttrib("density") is not None:
        densities = numpy.asarray(geo.pointFloatAttribValues("density"), dtype=numpy.float64)
    else:
        densities = numpy.full(len(names), float(density))
    masses = volumes * densities

    thinness = extents.min(axis=1) / numpy.maximum(extents.max(axis=1), 1e-9)
    nearest = _nearest_distances(pieces.centers)

    slivers = numpy.where(volumes < sliver_volume)[0]
    thin = numpy.where(thinness < THIN_RATIO)[0]
    order = numpy.argsort(volumes)

    result: dict[str, Any] = {
        "path": node.path(),
        "pieces": len(names),
        "volume_m3": _percentiles(volumes),
        "mass_kg": _percentiles(masses),
        "mass_ratio_max_to_p50": round(float(masses.max() / max(numpy.median(masses), 1e-9)), 1),
        "nearest_neighbour_m": _percentiles(nearest),
        "slivers": {"threshold_m3": sliver_volume, "count": int(slivers.size)},
        "thin": {"ratio_below": THIN_RATIO, "count": int(thin.size)},
        "smallest": [
            {"name": names[i], "volume_m3": _sig(volumes[i]),
             "extent_m": [round(float(v), 2) for v in extents[i]]}
            for i in order[:limit]
        ],
    }

    hints: list[str] = []
    if constraints:
        cnode = _require_sop(constraints)
        cgeo = _geometry(cnode, constraints_output)
        # Actually read the constraint kind - do not assume everything is 'glue' (2026-09-28
        # audit RBD-01). The per-kind detailed distribution is rbd_constraint_stats' job.
        type_found = constraint_type_values(cgeo)
        type_label = "constraints"
        types: list[str] | None = None
        if type_found is not None:
            _, type_values, _ = type_found
            types = sorted(set(type_values))
            if len(types) == 1:
                type_label = repr(types[0])
        try:
            counts = constraint_counts_per_piece(cgeo)
        except ValueError as exc:
            result["constraints"] = {
                "path": cnode.path(), "types": types,
                "error": (
                    f"Could not read per-piece connection counts: {exc} Pass a stage that still "
                    f"has the point name, like the output of connectadjacentpieces, as constraints."
                ),
            }
        else:
            per_piece = numpy.array([counts.get(n, 0) for n in names])
            unconstrained = [names[i] for i in numpy.where(per_piece == 0)[0]]
            result["constraints"] = {
                "path": cnode.path(),
                "types": types,
                "per_piece": _percentiles(per_piece.astype(float)),
                "unconstrained_count": len(unconstrained),
                "unconstrained": unconstrained[:limit],
            }
            if unconstrained:
                hints.append(
                    f"{len(unconstrained)} pieces have no {type_label} at all; they will sit stacked "
                    f"and then collapse. Set the constraint search radius above the p99 neighbour "
                    f"distance ({result['nearest_neighbour_m']['p99']}m). See the distribution by kind "
                    f"with rbd_constraint_stats('{cnode.path()}', output={constraints_output})."
                )
    if slivers.size:
        hints.append(
            f"{slivers.size} thin slivers are below {sliver_volume}m^3. Their constraints tend to "
            f"snap on the start impact and they fall. Select by volume and delete them, or merge them into neighbours."
        )
    if not hints:
        hints.append("No notable problems in the piece setup.")
    result["hints"] = hints
    return result


# --------------------------------------------------------------------------
# rbd_sim_report
# --------------------------------------------------------------------------


def _sample_frames(frames: Sequence[float] | None, start: float, end: float) -> list[float]:
    if frames:
        picked = sorted({float(f) for f in frames})
    else:
        if end < start:
            raise ValueError(f"end ({end}) is before start ({start}).")
        count = min(12, int(end - start) + 1)
        picked = sorted({float(round(v)) for v in numpy.linspace(start, end, count)})
    if len(picked) > MAX_LIMIT:
        raise ValueError(f"{len(picked)} frames requested. Pick {MAX_LIMIT} or fewer.")
    return picked


def _constraint_source(
    node: hou.SopNode, constraints: str | None, requested: int | None, output: int
) -> tuple[hou.SopNode, int] | None:
    """(node, port) to read the constraint count from. None if absent.

    If constraints is given, it is that SOP's requested port (0 if omitted) - the route used in
    dopnet-based workflows (dopnet and dopimport have only one output, so the constraints cannot
    be taken from the same node as the pieces). If absent, look among path node's own other outputs -
    for SOPs with several outputs (e.g. subnet).
    """
    if constraints:
        cnode = _require_sop(constraints)
        port = 0 if requested is None else requested
        _port(cnode, port)
        return cnode, port
    if requested is not None:
        _port(node, requested)
        return node, requested
    for index, label in enumerate(node.outputLabels()):
        if index != output and "constraint" in label.lower():
            return node, index
    return None


def _groups(geo: hou.Geometry, attrib: str) -> dict[str, str]:
    """Piece name -> group value (string attribute). Read from the prim if it has one, otherwise from the point."""
    try:
        if geo.findPrimAttrib(attrib) is not None and geo.findPrimAttrib("name") is not None:
            return dict(zip(geo.primStringAttribValues("name"), geo.primStringAttribValues(attrib)))
        if geo.findPrimAttrib(attrib) is not None and geo.countPrimType(hou.primType.PackedPrim):
            return dict(zip(_names(geo), geo.primStringAttribValues(attrib)))
        if geo.findPointAttrib(attrib) is not None and geo.findPointAttrib("name") is not None:
            return dict(zip(geo.pointStringAttribValues("name"), geo.pointStringAttribValues(attrib)))
    except hou.OperationFailed as exc:
        raise ValueError(f"The group_by attribute {attrib!r} must be a string: {exc}") from exc
    raise ValueError(
        f"Output 0 has no per-piece string attribute {attrib!r}. Add s@{attrib} where the "
        f"pieces are made, or leave group_by empty."
    )


def _lowest(pieces: Pieces) -> float | None:
    """Lowest y of a piece's floor. For a point output, the center is used."""
    if not len(pieces.centers):
        return None
    ys = pieces.centers[:, 1]
    if pieces.extents is not None:
        ys = ys - pieces.extents[:, 1] / 2
    return round(float(ys.min()), 3)


@tool()
def rbd_sim_report(
    path: str,
    frames: list[float] | None = None,
    start: float = 1,
    end: float = 24,
    exclude: str = "",
    quiet_until: float | None = None,
    constraints: str | None = None,
    constraints_output: int | None = None,
    moved_threshold: float = 0.1,
    output: int = 0,
    group_by: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """Read an RBD simulation frame by frame: what moves and what breaks, and when.

    Takes the result of a Bullet RBD Solver DOP inside a dopnet, read back as a SOP (for the
    dopnet's own progress/divergence check use test_simulation (dop package)). Pieces may be
    packed prims, polygons grouped by name, or points with a name. The position of polygon
    pieces is the bbox center. The first sampled frame is the rest pose; per-piece
    displacement is measured against it, and with constraints given, broken constraints are
    counted. The user's current frame is not changed.

    For generic per-frame attribute statistics use geometry_over_time in base; use this tool
    for RBD-specific judgments (early collapse via quiet_until, first-step constraint
    collapse, pivot rest-pose correction for point outputs).

    dopnet and dopimport SOPs have a single output, so constraints must be fetched
    separately. Put one more DOP Import SOP next to the dopnet with Import Style=Fetch
    Geometry, Object Mask=the RBD object, Geometry Data Path=ConstraintGeometry (the data
    name on the Constraint Network DOP); it outputs the remaining constraint prims per frame.
    Pass that path as constraints.

    Ways to hunt the cause of a collapse:
    - Give quiet_until the impact frame; pieces that moved before it are listed with name
      and direction, turning "collapses before anything hits it" into numbers.
    - If constraints break heavily between the first two samples, it is reported as a
      start-impact problem. Then use rbd_piece_stats for slivers and unconstrained pieces
      and rbd_constraint_stats for the distribution by constraint kind.

    Args:
        path: SOP that outputs the simulated pieces, e.g. dopimport, or a SOP-level dopnet node
        frames: Frames to look at. Omit to split start..end into about 12.
        start: Start frame when frames is omitted.
        end: End frame when frames is omitted.
        exclude: Space-separated piece-name patterns to leave out of the statistics,
            e.g. "projectile". Excluded pieces still show their positions.
        quiet_until: Pieces must stay still up to this frame (usually just before impact).
        constraints: SOP that outputs the constraint geometry per frame, e.g. a dopimport with
            Geometry Data Path=ConstraintGeometry. If omitted, looks for another output of the
            path node whose label contains Constraint; if none, constraints are not counted.
        constraints_output: Output number to read constraints from. With constraints given,
            the port of that node (default 0); otherwise a port of the path node.
        moved_threshold: Pieces displaced more than this count as moved (m).
        output: Output number to read pieces from. dopimport/dopnet have only 0. One point per
            piece is fastest: set DOP Import to Import Style=Create Points to Represent
            Objects and pass that as path.
        group_by: Name of a per-piece string attribute. If given, moved counts are split by
            its value each frame (read from output 0), e.g. "part" to tell whether only the
            roof falls or the walls get pushed too.
        limit: Number of pieces in the lists. Max 50.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    picked = _sample_frames(frames, start, end)
    csource = _constraint_source(node, constraints, constraints_output, output)
    skip = _patterns(exclude)

    rest: dict[str, numpy.ndarray] = {}
    rest_frame_used = picked[0]
    tracked_names: list[str] = []
    excluded_names: list[str] = []
    rows: list[dict[str, Any]] = []
    first_constraints: int | None = None
    quiet_movers: list[dict[str, Any]] = []
    last_disp: dict[str, numpy.ndarray] = {}
    groups = _groups(_geometry(node, 0, picked[0]), group_by) if group_by else {}

    for frame in picked:
        began = time.perf_counter()
        geo = _geometry(node, output, frame)
        elapsed = time.perf_counter() - began
        pieces = _pieces(geo, path)
        names = pieces.names
        pos = pieces.centers
        index = {name: i for i, name in enumerate(names)}

        if not rest:
            rest_pos = pos
            rest_frame_used = frame
            if pieces.kind == "points":
                # The P of a per-piece point output (DOP Import Points style) is the pivot. It is the bbox center at the start frame and
                # moves to the center of mass from the first step, so even a piece standing still looks like it jumped several m
                # (measured: v is 0.005 yet P moved 2 m). Take the next frame as the reference pose.
                rest_frame_used = frame + 1
                rest_pieces = _pieces(_geometry(node, output, rest_frame_used), path)
                rest_index = {name: i for i, name in enumerate(rest_pieces.names)}
                rest_pos = numpy.array([
                    rest_pieces.centers[rest_index[n]] if n in rest_index else pos[i]
                    for n, i in index.items()
                ])
            for name, i in index.items():
                rest[name] = rest_pos[i].copy()
            tracked_names = [n for n in names if not _matches(n, skip)]
            excluded_names = [n for n in names if _matches(n, skip)]
            disp_source = rest_pos
        else:
            disp_source = pos

        present = [n for n in tracked_names if n in index]
        disp_vec = numpy.array([disp_source[index[n]] - rest[n] for n in present]) if present else numpy.zeros((0, 3))
        disp = numpy.linalg.norm(disp_vec, axis=1) if present else numpy.zeros(0)

        row: dict[str, Any] = {
            "frame": frame,
            "cook_s": round(elapsed, 2),
            "bodies": len(names),
            "moved": int((disp > moved_threshold).sum()),
            "moved_1m": int((disp > 1.0).sum()),
            "max_disp_m": round(float(disp.max()), 3) if disp.size else 0.0,
            "lowest_y": _lowest(pieces),
        }
        if groups:
            by_group: dict[str, dict[str, Any]] = {}
            sums: dict[str, numpy.ndarray] = {}
            for k, n in enumerate(present):
                key = groups.get(n, "?")
                entry = by_group.setdefault(key, {"count": 0, "moved": 0, "moved_1m": 0, "max_disp_m": 0.0})
                entry["count"] += 1
                entry["moved"] += int(disp[k] > moved_threshold)
                entry["moved_1m"] += int(disp[k] > 1.0)
                entry["max_disp_m"] = max(entry["max_disp_m"], round(float(disp[k]), 3))
                sums[key] = sums.get(key, numpy.zeros(3)) + disp_vec[k]
            for key, entry in by_group.items():
                # If the mean movement is large and even, it was pushed as a whole rather than broken (brick castle measured:
                # the whole main building was pushed 1.2 m along +x, and looking only at moved_1m made it look like a collapse).
                entry["mean_disp"] = [round(float(v), 2) for v in sums[key] / entry["count"]]
            row["by_group"] = by_group
        if csource is not None:
            count = _geometry(csource[0], csource[1], frame).intrinsicValue("primitivecount")
            if first_constraints is None:
                first_constraints = count
            row["constraints"] = count
            row["broken"] = first_constraints - count
        if excluded_names:
            row["excluded_positions"] = {
                n: [round(float(v), 2) for v in pos[index[n]]] for n in excluded_names if n in index
            }
        rows.append(row)

        last_disp = {n: disp_vec[k] for k, n in enumerate(present)}
        if quiet_until is not None and frame <= quiet_until:
            order = numpy.argsort(-disp)
            quiet_movers = [
                {"name": present[k], "disp_m": round(float(disp[k]), 3),
                 "direction": [round(float(v), 2) for v in disp_vec[k]],
                 "rest": [round(float(v), 2) for v in rest[present[k]]],
                 **({"group": groups.get(present[k], "?")} if groups else {})}
                for k in order[:limit] if disp[k] > moved_threshold
            ]

    result: dict[str, Any] = {
        "path": node.path(),
        "rest_frame": rest_frame_used,
        "constraints_path": csource[0].path() if csource else None,
        "constraint_output": csource[1] if csource else None,
        "frames": rows,
    }

    warnings: list[str] = []
    if csource is not None and len(rows) > 1 and first_constraints:
        lost = first_constraints - rows[1]["constraints"]
        if lost / first_constraints > START_BREAK_WARN:
            span = (
                f"Between frames {rows[0]['frame']:g} and {rows[1]['frame']:g}, {lost} of "
                f"{first_constraints} constraints ({lost / first_constraints:.0%}) broke. "
            )
            if rows[1]["moved"]:
                warnings.append(
                    span + f"{rows[1]['moved']} pieces also moved. If nothing has hit yet, this is a "
                    f"start impact; check slivers and unconstrained pieces with rbd_piece_stats."
                )
            else:
                # Castle scene measured: at strength 3e6, 32% broke yet the movement was 0.036 m. The break stays even if
                # the pieces are deleted, so blaming fragments would fix the wrong place.
                warnings.append(
                    span + f"However, no piece moved more than {moved_threshold}m, so the shape is intact. "
                    f"This looks like first-step contact impact between touching pieces. If destruction "
                    f"after the impact is weak, fewer remaining constraints may be the cause; watch the broken trend too."
                )
    if quiet_until is not None:
        result["moved_before_quiet_until"] = quiet_movers
        if quiet_movers:
            warnings.append(
                f"{len(quiet_movers)} or more pieces that should stay still until frame {quiet_until:g} "
                f"moved more than {moved_threshold}m. Names and directions are in moved_before_quiet_until."
            )
    order = sorted(last_disp.items(), key=lambda item: -float(numpy.linalg.norm(item[1])))
    result["top_movers_last_frame"] = [
        {"name": n, "disp_m": round(float(numpy.linalg.norm(v)), 3),
         "direction": [round(float(x), 2) for x in v]}
        for n, v in order[:limit]
    ]
    result["warnings"] = warnings or ["No notable problems."]
    return result
