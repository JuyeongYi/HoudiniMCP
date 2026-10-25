"""CHOP channel analysis, filtering, transfer (CHOP <-> parameters) and channel/audio files. Channels come back as analysis results (stats, spikes, loops), not raw sample lists. KineFX animation is in the rig package.

KineFX animation (FBX character import, MotionClip, retargeting, character FBX export) is
not this pack's job - `houdini_mcp_rig` handles it together with skeletons, MotionClips and
APEX graphs. This pack only covers channel analysis, filters, transfer (CHOP<->parameter)
and files (including audio). Setting, reading and clearing keys on a single parameter lives
in the anim module of `houdini_mcp_base`. Creating CHOP networks and nodes is not this
pack's job either - `create_node` in `houdini_mcp_base` creates nodes in any context
(`create_node(node_type="chopnet")`; for CHOP nodes `report=True` also returns a channel
summary).

    build      Apply a filter after a CHOP (before/after statistics comparison)
    data       Channel list, statistics (including loop and spike verdicts), samples - numpy bulk path
    transfer   CHOP <-> parameter (bake to keys, pull parameters, export flag)
    files      Houdini channel file I/O (.clip/.bclip, .chan/.bchan, .wav/.aiff audio analysis)
    bake       Bake a parameter's expression into keyframes and verify the values match

Samples are not read one by one. `hou.Track.allSamples()` returns the whole range at once
and numpy compresses it. Measured: a 360x difference on 240 samples.

This pack does not import other tool packs (including `houdini_mcp_base`). The path and
ROP helpers it uses are copied into `_paths.py`/`_common.py` (decision 1 - packs are fully
independent). Only the registry and `undoable` of `houdini_mcp` are imported.

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

TOOL_MODULES = (
    "build",
    "data",
    "transfer",
    "files",
    "bake",
)
