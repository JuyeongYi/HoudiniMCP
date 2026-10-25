"""Read RBD constraint geometry: tells glue/hard/soft apart, with strength and per-piece counts.

This tool fixes `diagnose.rbd_piece_stats` having counted every constraint lumped together as 'glue' until now
(2026-09-28 audit RBD-01). It gives each constraint's **kind** (glue/hard/soft/
custom), the distribution of per-kind parameters such as strength, and the connection count per piece.

Measurement notes (Houdini 22.0.368, rbdconstraintproperties)
- The proper contract is as follows: pieces (output of assemble etc.) go into input 0, and the constraint
  geometry (output of connectadjacentpieces etc.) goes into input 1 ("Constraint Geometry").
  The result is read from **output 1** ("Constraint Geometry") - output 0 is just the pieces
  passed through.
- With default parameters alone (no UI painting), constraint prims come out on output 1 as is.
  The `constraint_name` prim string attribute is the proper contract - without it the Bullet
  RBD Solver DOP gives a cook error "Missing constraint_name primitive attribute on
  constraints". With constrainttype=glue (default) it carries `constraint_name="Glue"` and
  the prim attributes `strength`/`propagate_rate` - **strength is in the geometry,
  not only in parameters.** With hard it carries `constraint_name="Hard"` and
  `cfm`/`erp`, with soft `constraint_name="Soft"` and `stiffness`/`dampingratio`.
- The point name (piece connection) also remains as is on output 1 - it is not erased.
- The piece connection (point "name") can disappear after passing through another post-processing step (e.g.
  attribdelete that deletes name) - one missing does not make us discard the rest of the result.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import numpy

from houdini_mcp import tool

from ._common import (
    MAX_LIMIT,
    _geometry,
    _percentiles,
    _require_sop,
    constraint_counts_per_piece,
    constraint_param_distributions,
    constraint_strength_values,
    constraint_type_indices,
    constraint_type_values,
)


@tool()
def rbd_constraint_stats(path: str, output: int = 0, limit: int = 10) -> dict[str, Any]:
    """Summarize RBD constraint geometry by kind, strength, and per-piece connection count.

    The constraints argument of `rbd_piece_stats` only gives how many constraints each
    piece has. This tool goes further: how many constraints of **each kind**
    (glue/hard/soft/custom) there are, plus the distribution of the parameters for that
    kind (strength etc.). It never assumes every constraint is 'glue'; it counts the
    actual constraint_name attribute values.

    With RBD Constraint Properties (rbdconstraintproperties), wire pieces into input 0
    and the constraint geometry (e.g. connectadjacentpieces output) into input 1, then
    pass **output 1** ("Constraint Geometry") as this tool's path/output. Even with
    default parameters (no UI painting), that output carries constraint_name plus
    strength (glue), cfm/erp (hard), or stiffness/dampingratio (soft).

    It catches:
    - Soft/hard-only setups misread as 'glue': the count per constraint kind is shown as is.
    - Setups with no constraint-kind attribute: if constraint_name is missing, it says why.
      If prim "name" was used instead (fallback), it also warns that piece names may be
      mistaken for constraint kinds; this fallback is unverified.
    - Missing vs genuinely weak kind parameters: a glue constraint with no strength
      attribute (most glue from RBD Constraint Properties carries strength) is reported as
      likely not having gone through RBD Constraint Properties, not as normal.

    params_by_type gives each constraint_name value an inferred_type (glue/hard/soft/None).
    rbdconstraintproperties can rename constraints (e.g. "wall_hard"), so when the name is
    not glue/hard/soft, the kind is decided from the parameters present: strength -> glue,
    stiffness/dampingratio -> soft, cfm/erp -> hard. The top-level strength is measured
    over glue-classified prims only (strength_scope="glue"), so the default 0 that hard/soft
    prims get in merged geometry does not drag the distribution down.

    Per-piece counts (per_piece) need a point name. A stage may have constraint_name but no
    point name; then per_piece is None and hints says which stage to pass instead. Kind and
    strength results still stand.

    Args:
        path: SOP that outputs the constraints, e.g. rbdconstraintproperties (output 1),
            connectadjacentpieces, a wrangle that sets constraint_name,
            dopimport (Constraint Network data).
        output: Output number of the path node. 1 for RBD Constraint Properties.
        limit: Number of pieces in the per-piece connection list. Max 50.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    total = geo.intrinsicValue("primitivecount")
    if total == 0:
        raise ValueError(
            f"Output {output} of {path} has no constraint prims. Pass connectadjacentpieces "
            f"or the constraint output of RBD Constraint Properties."
        )

    result: dict[str, Any] = {"path": node.path(), "output": output, "constraints": int(total)}

    hints: list[str] = []
    type_found = constraint_type_values(geo)
    if type_found is None:
        result["type_attribute"] = None
        result["type_attribute_is_fallback"] = None
        result["by_type"] = {}
        result["params_by_type"] = {}
        hints.append(
            "No constraint-kind attribute (constraint_name or name). The Bullet RBD "
            "Solver raises a cook error without constraint_name; check that the geometry "
            "went through output 1 (Constraint Geometry) of RBD Constraint Properties."
        )
    else:
        attrib_name, values, is_fallback = type_found
        by_type: dict[str, int] = {}
        for value in values:
            key = value if value else "(empty string)"
            by_type[key] = by_type.get(key, 0) + 1
        result["type_attribute"] = attrib_name
        result["type_attribute_is_fallback"] = is_fallback
        result["by_type"] = dict(sorted(by_type.items(), key=lambda item: -item[1]))
        result["params_by_type"] = constraint_param_distributions(geo, attrib_name, values)
        if is_fallback:
            hints.append(
                f"constraint_name is missing, so prim {attrib_name!r} was used as the "
                f"constraint kind instead; this fallback is unverified. If you passed piece "
                f"geometry as is, piece names may show up as bogus constraint kinds."
            )
        if len(by_type) == 1:
            only = next(iter(by_type))
            hints.append(f"All constraints share the single value {attrib_name}={only!r}. Check this if you planned to mix kinds.")
        for type_name, entry in result["params_by_type"].items():
            inferred = entry.get("inferred_type")
            if inferred is None:
                hints.append(
                    f"constraint_name={type_name!r} carries no glue/hard/soft parameters, "
                    f"so its kind could not be decided (custom). The parameter distribution is left empty."
                )
            elif inferred == "glue" and not entry.get("strength"):
                hints.append(
                    f"Glue constraint ({type_name!r}) has no strength attribute in the geometry; "
                    "output 1 of RBD Constraint Properties normally carries strength. "
                    "This geometry may not have gone through that node."
                )

    # The top-level strength is measured from glue prims only. In geometry that merges glue and hard/soft,
    # hard/soft prims also get strength with a default of 0, so the distribution is pulled
    # down like weak glue. Only when the kind is unknown (no constraint_name) is it measured over all prims.
    strength_found = constraint_strength_values(geo)
    result["strength_scope"] = None
    if strength_found is None:
        result["strength_attribute"] = None
        result["strength"] = None
    else:
        attrib_name, values = strength_found
        result["strength_attribute"] = attrib_name
        glue_names = [
            name for name, entry in result["params_by_type"].items()
            if entry.get("inferred_type") == "glue"
        ]
        if type_found is not None and not type_found[2] and len(values) == total:
            indices = constraint_type_indices(type_found[1])
            picked = [indices[name] for name in glue_names]
            glue_idx = numpy.concatenate(picked) if picked else numpy.zeros(0, dtype=numpy.int64)
            result["strength"] = _percentiles(values[glue_idx])
            result["strength_scope"] = "glue"
        else:
            result["strength"] = _percentiles(values)
            result["strength_scope"] = "all"

    # The piece connection (point "name") sometimes survives only at geometry stages other than
    # constraint_name - for example it is gone after post-processing that deletes point name
    # (attribdelete). One missing does not make us discard the rest of the result.
    try:
        per_piece = constraint_counts_per_piece(geo)
    except ValueError as exc:
        result["per_piece"] = None
        hints.append(
            f"Could not read per-piece connection counts: {exc} Call this tool again on a stage "
            f"that still has the point name, like the output of connectadjacentpieces."
        )
    else:
        counts = numpy.array(list(per_piece.values()), dtype=float) if per_piece else numpy.zeros(0)
        order = sorted(per_piece.items(), key=lambda item: item[1])
        result["per_piece"] = {
            "distribution": _percentiles(counts),
            "fewest": [{"name": name, "constraints": count} for name, count in order[:limit]],
        }

    if not hints:
        hints.append("No notable problems in the constraint setup.")
    result["hints"] = hints
    return result
