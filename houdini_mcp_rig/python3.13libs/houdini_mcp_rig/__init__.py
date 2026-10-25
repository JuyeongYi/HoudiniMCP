"""Rigging tools: skeletons, skin weights, APEX rig graphs, character FBX, motion clips, retargeting, rig validation.

    skeleton   creates joints, reads the hierarchy, applies poses (kinefx::rigpose)
    skin       creates skin weights, analyzes them with numpy, fixes and deforms
    apexgraph  reads APEX rig graphs, turns them back into code, rewrites them as APEX script
    character  imports FBX characters (3-output check) and exports them through a ROP
    motion     bakes skeleton animation into a MotionClip and summarizes it
    retarget   builds the rigmatchpose -> mappoints -> fullbodyik chain and measures the result
    check      validate_rig - checks that the rig is correct

This pack differs from existing implementations in two ways.

1. **It validates.** None of the five existing MCP implementations surveyed checks
   whether the rig is correct. `validate_rig` checks hierarchy, names, joint
   orientation, weight sums and bind pose in one pass with numpy, and tells you
   what to do next for each finding. `retarget_report` measures the retarget
   result frame by frame.
2. **It uses APEX.** The other five all stop at placing KineFX SOP nodes.
   `apex_rig_script` decompiles a rig graph into APEX script code, and
   `apex_script_apply` recompiles the edited code and returns the errors.

**Boundary** - this pack owns KineFX animation (FBX character import, MotionClip,
retargeting, character FBX export), because the data is a SOP skeleton. CHOP
channels and their analysis (channel_stats etc.) belong to `houdini_mcp_chop`.

It does not import other tool packs (including `houdini_mcp_base`). The helpers
it needs live in `_common.py` and `_output.py`.

It does not import modules here. register_pack reads TOOL_MODULES and loads each
one in isolation, so the remaining tools still register if one module breaks.
"""

TOOL_MODULES = (
    "skeleton",
    "skin",
    "apexgraph",
    "character",
    "motion",
    "retarget",
    "check",
)
