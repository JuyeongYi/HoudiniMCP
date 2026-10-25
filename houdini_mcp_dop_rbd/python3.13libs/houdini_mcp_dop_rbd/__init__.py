"""RBD specialist tools: inspect fracture pieces before a sim and read RBD simulations frame by frame. Targets Bullet RBD Solver DOPs inside a dopnet only.

    diagnose      rbd_piece_stats (check pieces before the sim), rbd_sim_report (read the sim frame by frame)
    constraints   rbd_constraint_stats (constraint kinds, strength, connection count per piece)

houdini_mcp_dop holds what is solver-agnostic, and what only makes sense for RBD goes
here (the pack separation rule in the project CLAUDE.md). The target is only the Bullet RBD Solver
DOP inside a dopnet (a settled decision) - the SOP-level "RBD Bullet Solver" SOP hides a whole DOP
inside it so dopnet diagnosis cannot see it, so it is not accepted (`_common._require_sop` rejects it).

This pack does not import other tool packs (including houdini_mcp_base - a settled decision).
The helpers it needs live in this pack's `_common.py`. Code duplication is allowed, but MCP tool
duplication is not.

It does not import modules here. register_pack reads TOOL_MODULES and loads each
one in isolation, so the remaining tools still register if one module breaks.
"""

TOOL_MODULES = ("diagnose", "constraints")
