"""Strand (guide / hair curve) statistics.

Returns the curve count, length distribution, points per curve, width attribute ranges, root
spread and outliers in one go. The per-strand length and NaN checks are done by VEX (the
attribvop verb), and Python only summarizes with numpy - 40,000 strands are not looped in Python.
"""

from __future__ import annotations

from typing import Any, Sequence

import numpy

from houdini_mcp import tool

from ._common import (
    bbox_of,
    check_attrib_name,
    distribution,
    geometry_at,
    histogram,
    point_floats,
    prim_floats,
    prim_ints,
    run_vex,
    sample_indices,
)

DEFAULT_WIDTH_ATTRIBS = ("width", "pscale", "thickness")
"""Attributes commonly used for width/thickness. Hair Gen uses width, guide tools use pscale."""

ZERO_LENGTH_RATIO = 1e-6
"""Strands shorter than this ratio of the root bbox diagonal are treated as length 0."""

# A prim VEX that runs once per strand. The length is measured directly as the sum of distances between points
# (the measuredperimeter intrinsic gives the perimeter if the polygon is closed).
_STRAND_VEX = """
string tn = primintrinsic(0, "typename", @primnum);
int closed = primintrinsic(0, "closed", @primnum);
int pts[] = primpoints(0, @primnum);
int n = len(pts);
i@__hair_sel = 1;
i@__hair_curve = (tn == "Poly" && !closed) || tn == "NURBCurve" || tn == "BezierCurve";
i@__hair_npts = n;
float length = 0;
int bad = 0;
vector prev = {0, 0, 0};
for (int i = 0; i < n; i++) {
    vector p = point(0, "P", pts[i]);
    if (isnan(p.x) || isnan(p.y) || isnan(p.z) || !isfinite(p.x) || !isfinite(p.y) || !isfinite(p.z))
        bad = 1;
    if (i > 0) length += distance(prev, p);
    prev = p;
}
f@__hair_len = length;
i@__hair_bad = bad;
v@__hair_root = n > 0 ? point(0, "P", pts[0]) : {0, 0, 0};
"""


def _width_report(geo, names: Sequence[str]) -> dict[str, Any]:
    """Range per width attribute. Found whether it is on points or prims."""
    report: dict[str, Any] = {}
    for name in names:
        check_attrib_name(name, "width attribute")
        for owner, find, read in (
            ("point", geo.findPointAttrib, point_floats),
            ("prim", geo.findPrimAttrib, prim_floats),
        ):
            attrib = find(name)
            if attrib is None:
                continue
            if attrib.dataType().name() != "Float" or attrib.size() != 1:
                report[name] = {
                    "owner": owner,
                    "skipped": f"not a float scalar ({attrib.dataType().name()}[{attrib.size()}])",
                }
                break
            values = read(geo, name)
            report[name] = {
                "owner": owner,
                "range": distribution(values),
                "non_finite": int((~numpy.isfinite(values)).sum()),
                "zero_or_negative": int((values <= 0).sum()),
            }
            break
    return report


@tool()
def strand_stats(
    path: str,
    output: int = 0,
    group: str | None = None,
    width_attribs: Sequence[str] = DEFAULT_WIDTH_ATTRIBS,
) -> dict[str, Any]:
    """Summarize guide/hair curves: count, length distribution, points per curve, width range, root spread, anomalies.

    Use it to check a groom chain midway or hair-card input. Zero-length strands, NaN
    coordinates and single-point strands are reported with their prim numbers. Non-curve
    prims (e.g. a head mesh) are counted separately. Computed in VEX; no node is created
    in the scene.

    Args:
        path: Path of the SOP that outputs the curves, e.g. /obj/groom/guide_groom.
        output: Which output to read. Groom nodes: 0=Guides, 1=Skin, 2=Skin VDB.
        group: Only inspect strands in this prim group. Default: all.
        width_attribs: Names of float attributes to treat as width/thickness (point or
            prim). Missing names are skipped. Always measured over the whole geometry,
            regardless of group.
    """
    _, geo = geometry_at(path, output)
    if geo.primCount() == 0:
        raise ValueError(
            f"Output {output} of {path} has no prims. Check that the node outputs curves; "
            f"for a groom node use output=0 (Guides)."
        )

    measured = run_vex(_STRAND_VEX, [geo], "prim", group)
    # If no prim is in the group VEX never runs, so not even the attribute gets created.
    if measured.findPrimAttrib("__hair_sel") is None or not (
        selected := prim_ints(measured, "__hair_sel") == 1
    ).any():
        groups = [g.name() for g in geo.primGroups()]
        raise ValueError(
            f"Prim group '{group}' has no prims. Existing prim groups: {groups or 'none'}. "
            f"Check the group name or leave group empty."
        )
    prim_numbers = numpy.nonzero(selected)[0]
    is_curve = prim_ints(measured, "__hair_curve")[selected] == 1
    npts = prim_ints(measured, "__hair_npts")[selected]
    lengths = prim_floats(measured, "__hair_len")[selected]
    bad = prim_ints(measured, "__hair_bad")[selected] == 1
    roots = prim_floats(measured, "__hair_root", 3)[selected]

    curve_numbers = prim_numbers[is_curve]
    curve_lengths = lengths[is_curve]
    curve_npts = npts[is_curve]
    curve_roots = roots[is_curve]
    curve_bad = bad[is_curve]

    root_box = bbox_of(curve_roots)
    scale = float(numpy.linalg.norm(root_box["size"])) if root_box else 0.0
    zero_eps = max(scale * ZERO_LENGTH_RATIO, 1e-9)

    anomalies = {
        "zero_length": sample_indices(
            (curve_lengths <= zero_eps) & ~curve_bad & (curve_npts >= 2), curve_numbers
        ),
        "non_finite": sample_indices(curve_bad, curve_numbers),
        "single_point": sample_indices(curve_npts < 2, curve_numbers),
    }
    clean = all(entry["count"] == 0 for entry in anomalies.values())

    result: dict[str, Any] = {
        "path": path,
        "output": output,
        "group": group,
        "prims": int(selected.sum()),
        "curves": int(is_curve.sum()),
        "non_curve_prims": int((~is_curve).sum()),
        "points": geo.pointCount(),
        "length": distribution(curve_lengths[~curve_bad]),
        "length_histogram": histogram(curve_lengths[~curve_bad]),
        "total_length": float(curve_lengths[~curve_bad].sum()),
        "points_per_curve": distribution(curve_npts.astype(numpy.float64)),
        "uniform_point_count": bool(curve_npts.size and (curve_npts == curve_npts[0]).all()),
        "root_bbox": root_box,
        "widths": _width_report(geo, width_attribs),
        "anomalies": anomalies,
        "clean": clean,
    }
    if result["curves"] == 0:
        result["hint"] = (
            "No curves: this output holds only meshes or points. For a groom node use "
            "output=0 (Guides); for Hair Gen use output 0 (Hair Curves)."
        )
    elif not clean:
        result["hint"] = (
            "Anomalies found. Check the prim numbers in samples and delete zero-length "
            "and single-point strands with Blast or Guide Process (delete)."
        )
    return result
