"""houdini_mcp_dop_rbd regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test
launches this file in a hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/sop.

What is checked here.

  - that pieces (volume, mass, thinness, neighbor distance) and constraints (kind, strength,
    connection count per piece) are read from real geometry.
  - that rbd_piece_stats uses the real constraint_name value instead of lumping the constraint
    kind into 'glue' (2026-09-28 audit RBD-01).
  - that the SOP-level "RBD Bullet Solver" (rbdbulletsolver) is rejected, as decided.
  - that rbd_sim_report reads movement and constraint changes frame by frame.

**Every registered tool is called, none left out.** A tool that is not called is
reported as `uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "DOPRBDTEST_JSON:"
"""The test reads only the one line with this prefix, because Houdini's own output is mixed in."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_dop_rbd", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # the test needs to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}

    geo = hou.node("/obj").createNode("geo", node_name="rbd_regression")

    box = geo.createNode("box", node_name="source_box")
    box.parmTuple("size").set((2, 2, 2))

    scatter = geo.createNode("scatter", node_name="fracture_points")
    scatter.setInput(0, box)
    scatter.parm("npts").set(6)

    frac = geo.createNode("voronoifracture", node_name="fracture_pieces")
    frac.setInput(0, box)
    frac.setInput(1, scatter)

    assemble = geo.createNode("assemble", node_name="assemble_pieces")
    assemble.setInput(0, frac)
    assemble.setDisplayFlag(True)
    assemble.cook(force=True)

    # A 'fake sim' where pieces slowly fall as frames pass - verifies rbd_sim_report's per-frame
    # movement detection without a real dopnet.
    fall = geo.createNode("attribwrangle", node_name="fake_fall_sim")
    fall.setInput(0, assemble)
    fall.parm("class").set(2)  # Run Over: Points
    fall.parm("snippet").set('@P.y -= 0.05 * max(@Frame - 1, 0);')
    fall.setDisplayFlag(True)

    connect = geo.createNode("connectadjacentpieces", node_name="piece_constraints")
    connect.setInput(0, assemble)

    # Really use RBD Constraint Properties - pieces go into input 0, the constraint geometry
    # (connectadjacentpieces output) goes into input 1, and **output 1** ("Constraint
    # Geometry") is read. Even with default parameters alone (no UI painting), constraint_name
    # ="Glue" and strength are really carried on that output (measured, Houdini 22.0.368) -
    # the earlier version's claims "it is not filled by parameters alone" and "point name is erased" were
    # an error measured with input 1 left empty (corrected in review, 2026-09-29).
    props = geo.createNode("rbdconstraintproperties", node_name="glue_constraint_properties")
    props.setInput(0, assemble)
    props.setInput(1, connect)
    props.cook(force=True)
    CONSTRAINT_OUTPUT = 1  # Constraint Geometry

    # A stage with no piece connection (point name) - verifies that rbd_constraint_stats gets past
    # the case where constraint_name exists but point name does not, without dying.
    props_no_names = geo.createNode("attribdelete", node_name="strip_piece_names")
    props_no_names.setInput(0, props, CONSTRAINT_OUTPUT)
    props_no_names.parm("ptdel").set("name")
    props_no_names.cook(force=True)

    # A 'fake sim' where constraints break as frames pass - verifies the broken-count path.
    breaking = geo.createNode("attribwrangle", node_name="fake_breaking_constraints")
    breaking.setInput(0, props, CONSTRAINT_OUTPUT)
    breaking.parm("class").set(1)  # Run Over: Primitives
    breaking.parm("snippet").set(
        'int drop = min(@numprim - 1, int(@Frame - 1));\n'
        'if (@primnum < drop) removeprim(0, @primnum, 1);'
    )
    breaking.cook(force=True)

    # Geometry merging a renamed hard constraint ("wall_hard") with glue -
    # rbdconstraintproperties can rename with hard_constraintname (measured).
    # Even if the name is not glue/hard/soft, it must be inferred as hard from cfm/erp, and the top-level
    # strength must be measured from glue prims alone, without the default 0 that appears on hard prims.
    props_hard = geo.createNode("rbdconstraintproperties", node_name="renamed_hard_properties")
    props_hard.setInput(0, assemble)
    props_hard.setInput(1, connect)
    props_hard.parm("constrainttype").set("hard")
    props_hard.parm("hard_constraintname").set("wall_hard")
    merged_constraints = geo.createNode("merge", node_name="merge_glue_and_hard")
    merged_constraints.setInput(0, props, CONSTRAINT_OUTPUT)
    merged_constraints.setInput(1, props_hard, CONSTRAINT_OUTPUT)
    merged_constraints.cook(force=True)

    # --- rbd_piece_stats ----------------------------------------------------
    # The output of connectadjacentpieces has point name (piece connection) but
    # no constraint_name (constraint kind) - this is the stage the constraints argument of
    # rbd_piece_stats originally targets. To measure down to the kind, give a stage after
    # RBD Constraint Properties, as rbd_constraint_stats does below.
    piece_stats = run(
        "rbd_piece_stats",
        path=assemble.path(),
        constraints=connect.path(),
        constraints_output=0,
        density=1000.0,
        sliver_volume=0.01,
        output=0,
        limit=5,
    )
    out["piece_stats"] = {
        "pieces": piece_stats["pieces"],
        "constraints_types": piece_stats["constraints"].get("types"),
        "unconstrained_count": piece_stats["constraints"]["unconstrained_count"],
        "hints": piece_stats["hints"],
    }

    # --- rbd_constraint_stats ------------------------------------------------
    constraint_stats = run(
        "rbd_constraint_stats", path=props.path(), output=CONSTRAINT_OUTPUT, limit=5,
    )
    out["constraint_stats"] = {
        "constraints": constraint_stats["constraints"],
        "type_attribute": constraint_stats["type_attribute"],
        "by_type": constraint_stats["by_type"],
        "strength_attribute": constraint_stats["strength_attribute"],
        "params_by_type": constraint_stats["params_by_type"],
        "per_piece_distribution": (
            constraint_stats["per_piece"]["distribution"]
            if constraint_stats["per_piece"] is not None else None
        ),
        "per_piece_is_none": constraint_stats["per_piece"] is None,
    }

    # Even on constraint geometry with no point name it must not die and must return the rest (kind)
    # - only per_piece becomes None.
    constraint_stats_no_names = run(
        "rbd_constraint_stats", path=props_no_names.path(), output=0, limit=5,
    )
    out["constraint_stats_no_names"] = {
        "per_piece": constraint_stats_no_names["per_piece"],
        "by_type": constraint_stats_no_names["by_type"],
        "hints": constraint_stats_no_names["hints"],
    }

    # --- rbd_sim_report --------------------------------------------------
    sim_report = run(
        "rbd_sim_report",
        path=fall.path(),
        start=1,
        end=6,
        constraints_output=None,
        moved_threshold=0.05,
        output=0,
        limit=5,
    )
    out["sim_report"] = {
        "frame_count": len(sim_report["frames"]),
        "last_max_disp": sim_report["frames"][-1]["max_disp_m"],
        "warnings": sim_report["warnings"],
    }

    # Read pieces and constraints from different SOPs - dopnet and dopimport have only one output,
    # so in a real workflow the constraints are fetched separately with DOP Import (Geometry Data Path=
    # ConstraintGeometry). Here the breaking fake constraints stand in for
    # that place.
    sim_report_break = run(
        "rbd_sim_report",
        path=fall.path(),
        start=1,
        end=6,
        constraints=breaking.path(),
        constraints_output=0,
        moved_threshold=1e9,  # do not look at movement, only at constraint breaks.
        output=0,
        limit=5,
    )
    out["sim_report_break"] = {
        "constraints_by_frame": [row["constraints"] for row in sim_report_break["frames"]],
        "broken_last": sim_report_break["frames"][-1]["broken"],
        "constraints_path": sim_report_break["constraints_path"],
        "expected_constraints_path": breaking.path(),
    }

    merged_stats = run(
        "rbd_constraint_stats", path=merged_constraints.path(), output=0, limit=5,
    )
    out["constraint_stats_merged"] = {
        "by_type": merged_stats["by_type"],
        "inferred": {
            name: entry["inferred_type"] for name, entry in merged_stats["params_by_type"].items()
        },
        "hard_params": sorted(merged_stats["params_by_type"].get("wall_hard", {})),
        "strength_scope": merged_stats["strength_scope"],
        "strength": merged_stats["strength"],
        "glue_strength": merged_stats["params_by_type"].get("Glue", {}).get("strength"),
    }

    # --- The SOP-level RBD Bullet Solver is rejected (settled decision) ---------------------
    try:
        rejected_solver = geo.createNode("rbdbulletsolver", node_name="unsupported_sop_solver")
        call["rbd_piece_stats"](path=rejected_solver.path())
        out["sop_solver_rejected_message"] = ""
    except Exception as exc:
        out["sop_solver_rejected_message"] = str(exc)

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
