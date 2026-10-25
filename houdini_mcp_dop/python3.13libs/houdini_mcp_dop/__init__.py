"""Solver-agnostic DOP tools: build a dopnet simulation, run it, and inspect what happened. Works on dopnet DOPs only; SOP-level solvers (Pyro/Vellum/FLIP/RBD Bullet Solver SOP) are not supported.

Simulation is handled only through dopnet-based DOPs. Solver-specific work (Pyro shape control, FLIP whitewater
and meshing, RBD fracture) belongs to the sub-packs; this is the solver-agnostic common layer.

    setup    create a dopnet, bring in objects, add forces, look up the recipe table
    sources  connect DOP-level sources (Volume / POP / Vellum Source)
    objects  inspect sim objects, relationships and solver setup
    fields   volume field list and statistics - voxels are not handed over whole
    run      advance frames, low-resolution trial runs, reset, memory
    cache    bake .sim with a Dynamics ROP, read it back, status
    check    find what is missing before running

Helpers without tools: `_common` (node resolution and assembly, dopnet structure), `_recipes` (per-object-type
solver / source / readback tables), `_state` (reading cooked results, frame reports), `_paths` and `_rop`
(path and ROP execution - copied from base. Packs do not import each other).

This pack's setup tools are not black-box macros. For every node they make, they return
its role, the parameters set, and what to do next.

It does not import modules here. register_pack reads TOOL_MODULES and loads each
one in isolation, so the remaining tools still register if one module breaks.
"""

TOOL_MODULES = (
    "setup",
    "sources",
    "objects",
    "fields",
    "run",
    "cache",
    "check",
)
