"""Actually run the simulation and report what happened, frame by frame.

This is the core of this pack. None of the five existing implementations runs the sim.
If you stop after building, you do not know whether it blows up, how many seconds it takes, or how much memory it eats.
A sim blowing up is normal, and **knowing that it blew up is everything.**

Frames are advanced with `hou.setFrame` + `dopnet.cook()`.
`hou.DopSimulation.setTime` raises `hou.PermissionError` on a sim owned by a dopnet
(measured). A sim depends on the previous frame, so frames are not skipped.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    require_dopnet,
    solver_nodes,
)
from ._state import (
    frame_state,
    memory_of,
    run_frames,
)

# Parameters touched by the low-resolution trial run. Set only on nodes that have them.
_RESOLUTION_PARMS = ("divsize", "particlesep", "voxelsize")


def _scale_parm(parm: hou.Parm, factor: float, changed: list[dict[str, Any]]) -> None:
    """Scale one parameter by factor. Skipped if it is locked (inside a locked HDA) or 0."""
    if parm.isLocked():
        return
    original = parm.eval()
    if not isinstance(original, (int, float)) or not original:
        return
    try:
        parm.set(original * factor)
    except (hou.PermissionError, hou.OperationFailed):
        return
    changed.append({"parm": parm.path(), "original": original, "test_value": original * factor})


def _lower_resolution(
    dopnet: hou.Node, factor: float, extra_parms: list[str] | None
) -> list[dict[str, Any]]:
    """Lower volume and particle resolution. Also returns the original values so it can be undone.

    divsize is the length of one voxel edge, so **raising** it lowers the resolution. The voxel count
    drops by the cube, so factor 2 is roughly one eighth. It also looks into subnets inside the dopnet.
    SOP-side sources (flipsource's particlesep etc.) come in through extra_parms - for FLIP,
    the particlesep of the object and of the source must match.
    """
    changed: list[dict[str, Any]] = []
    for node in dopnet.allSubChildren():
        if not isinstance(node, hou.DopNode):
            continue
        for parm_name in _RESOLUTION_PARMS:
            parm = node.parm(parm_name)
            if parm is not None:
                _scale_parm(parm, factor, changed)
    for path in extra_parms or ():
        _scale_parm(hou.parm(path), factor, changed)
    return changed


def _restore(changed: list[dict[str, Any]]) -> None:
    for entry in changed:
        parm = hou.parm(entry["parm"])
        if parm is not None:
            parm.set(entry["original"])


def _reset(dopnet: hou.Node) -> int:
    """Throw away the sim cache and go back to the start. Returns the bytes discarded."""
    before = int(dopnet.simulation().memoryUsage())
    dopnet.parm("resimulate").pressButton()
    return before - int(dopnet.simulation().memoryUsage())


@tool(writes=True)
def step_simulation(
    dopnet: str,
    frames: int = 1,
    deep_fields: bool = False,
    speed_limit: float = 1.0e5,
) -> dict[str, Any]:
    """Advance N frames from the current frame and return per-frame state.

    **Continues the simulation**: the state solved so far (memory/disk cache) is kept and
    extended. It solves at the original parameters and resolution, so results persist
    for later calls (the cache stays). Only the **current-frame pointer** is restored
    afterwards; the sim itself stays solved up to the frame just reached.

    Per frame it records cook time, memory, per-object element counts and world
    positions, field min/max/mean, and divergence signs.

    Parameters are not changed, so it runs at the user's resolution. Heavy sims take a
    long time; try a low-resolution trial with `test_simulation` first. Unlike this tool,
    `test_simulation` **resets the sim and restores parameters when it finishes**, so
    trial results never stay in the cache.

    Args:
        dopnet: DOP network path.
        frames: Number of frames to advance. 1 means just the next frame.
        deep_fields: Read fields down to voxels for histogram and NaN counts.
            Slow on large fields. Default: cheap min/max/mean only.
        speed_limit: Point speeds above this value are flagged as divergence.
    """
    net = require_dopnet(dopnet)
    if frames < 1:
        raise ValueError(f"frames must be at least 1: {frames}. To rewind, use reset_simulation.")

    start = int(hou.frame()) + 1
    end = start + frames - 1
    report = run_frames(net, start, end, deep=deep_fields, speed_limit=speed_limit)

    return {
        "dopnet": net.path(),
        "range": [start, end],
        "returned_to_frame": hou.frame(),
        **report,
    }


@tool(writes=True)
def test_simulation(
    dopnet: str,
    start: int = 1,
    end: int = 10,
    resolution_factor: float = 2.0,
    substeps: int | None = None,
    deep_fields: bool = False,
    speed_limit: float = 1.0e5,
    extra_parms: list[str] | None = None,
) -> dict[str, Any]:
    """Run N frames at low resolution and return a per-frame report.

    Use it to check that the setup works before an expensive run; far better than
    finding out after 200 full-resolution frames that a source was never attached.

    It does four things.

    1. Scales the resolution parms inside the dopnet (subnets included: divsize,
       particlesep, voxelsize) and extra_parms by `resolution_factor`. Voxel count drops
       roughly with the cube (factor 2 = one eighth). The change and its restore are
       not recorded in Undo.
    2. Discards the sim cache and runs `start` to `end` sequentially.
    3. Records per frame cook time, memory, element counts, field statistics and
       divergence signs.
    4. When done, **restores the parameters and resets the sim again**, so the
       low-resolution result never stays in the cache. The frame is restored too.

    The opposite of `step_simulation`, which **continues** at the original resolution and
    keeps the cache. Use this tool to verify setup, and `step_simulation` to build up real
    results.

    What to read in the report: `summary.first_divergence_frame` (first blow-up),
    `first_error_frame` (first frame with an error), `summary.element_trend` (is the
    element count growing - i.e. are sources taking effect), `summary.memory_bytes`.

    Args:
        dopnet: DOP network path.
        start: Start frame.
        end: End frame. The closer to start, the faster it finishes.
        resolution_factor: Factor to enlarge voxel/particle spacing by. 1 runs at the
            original resolution.
        substeps: Substeps to use during the trial. Omit to leave unchanged.
        deep_fields: Read fields down to voxels. Usually affordable at low resolution.
        speed_limit: Point speeds above this value are flagged as divergence.
        extra_parms: Additional parameter paths to scale, for things outside the dopnet
            such as SOP-source resolution, e.g. ["/obj/flip_src/flipsource1/particlesep"].
    """
    net = require_dopnet(dopnet)
    if end < start:
        raise ValueError(
            f"end ({end}) is before start ({start}). A simulation can only run forward."
        )
    if resolution_factor <= 0:
        raise ValueError(
            f"resolution_factor must be positive: {resolution_factor}. "
            "Pass 2.0 to halve the resolution."
        )

    missing = [path for path in extra_parms or () if hou.parm(path) is None]
    if missing:
        raise ValueError(
            f"extra_parms contains nonexistent parameters: {', '.join(missing)}. "
            "Give node path/parameter name, like '/obj/flip_src/flipsource1/particlesep'."
        )
    changed: list[dict[str, Any]] = []
    substep_parm = net.parm("substep")
    original_substeps = substep_parm.eval()

    # The parameter changes and restore of the trial run are not something the user did. Do not stack them in Undo.
    with hou.undos.disabler():
        try:
            if resolution_factor != 1.0:
                changed = _lower_resolution(net, resolution_factor, extra_parms)
            if substeps is not None:
                substep_parm.set(substeps)
            _reset(net)
            report = run_frames(net, start, end, deep=deep_fields, speed_limit=speed_limit)
        finally:
            _restore(changed)
            if substeps is not None:
                substep_parm.set(original_substeps)
            # Do not leave the low-resolution result in the cache. When the user cooks next,
            # it is solved again at the original resolution.
            freed = _reset(net)

    summary = report["summary"]
    verdict = _verdict(report)
    if resolution_factor != 1.0 and not changed:
        verdict += (
            " No resolution parameter was found to lower, so it ran at full resolution"
            " (for rigid bodies and Vellum the resolution lives in the geometry - pass it via extra_parms)."
        )

    return {
        "dopnet": net.path(),
        "range": [start, end],
        "test_settings": {
            "resolution_factor": resolution_factor,
            "lowered_parms": changed,
            "substeps": substeps if substeps is not None else original_substeps,
        },
        "verdict": verdict,
        "cache_freed_bytes": freed,
        "returned_to_frame": hou.frame(),
        **report,
        "next_steps": _next_steps(net, report, summary),
    }


def _verdict(report: dict[str, Any]) -> str:
    """One-line summary of the report. The place the model reads first."""
    if report["first_error_frame"] is not None:
        return f"Error at frame {report['first_error_frame']}."
    diverged = report["summary"].get("first_divergence_frame")
    if diverged is not None:
        return f"Divergence signs at frame {diverged}."
    if not report["frames"]:
        return "No frames were run."
    return "Finished without errors."


def _next_steps(net: hou.Node, report: dict[str, Any], summary: dict[str, Any]) -> list[str]:
    steps: list[str] = []
    if report["first_error_frame"] is not None:
        steps.append(
            f"Error: {'; '.join(report['first_errors'])[:300]} - "
            f"narrow down the cause with validate_simulation('{net.path()}')"
        )
    if summary.get("first_divergence_frame") is not None:
        steps.append(
            "Diverged. Raise the dopnet's substep, reduce source strength, "
            "or check the solver's CFL parameters"
        )
    # Find objects where nothing happened. If it neither moved, nor changed element count,
    # nor had fields filled, no source or force is attached.
    trend = summary.get("element_trend", {})
    fields = summary.get("field_trend", {})
    idle = []
    for name, slot in trend.items():
        if slot.get("passive") or slot.get("moved"):
            # It is normal for a static collider to stay still.
            continue
        points = slot.get("points")
        if points and points["start"] != points["end"]:
            continue
        if any(key.startswith(f"{name}.") for key in fields):
            continue
        idle.append(name)
    if idle:
        steps.append(
            f"Nothing happened on {', '.join(idle)}: no movement, no change in element "
            "count, no field filling. Check that a source or force is connected"
        )
    if not steps:
        steps.append(
            "The setup works. Rerun with resolution_factor=1 to measure the real-resolution "
            "cost, or bake the full range with write_sim_cache"
        )
    return steps


@tool()
@undoable("Reset simulation")
def reset_simulation(dopnet: str, cook_first_frame: bool = True) -> dict[str, Any]:
    """Discard the simulation cache and return to the initial state; reports the memory freed.

    Reset after changing the setup. DOP keeps earlier frames in the cache, so without a
    reset you keep seeing old results that ignore the changed parameters.

    Args:
        dopnet: DOP network path.
        cook_first_frame: Cook the start frame once after resetting, so the initial state
            can be checked right away.
    """
    net = require_dopnet(dopnet)
    before = int(net.simulation().memoryUsage())
    original_frame = hou.frame()

    net.parm("resimulate").pressButton()
    after_reset = int(net.simulation().memoryUsage())

    state = None
    if cook_first_frame:
        start_frame = int(net.evalParm("startframe"))
        try:
            hou.setFrame(start_frame)
            net.cook()
            state = frame_state(net)
        finally:
            hou.setFrame(original_frame)

    return {
        "dopnet": net.path(),
        "memory_bytes": {
            "before": before,
            "after": after_reset,
            "freed": before - after_reset,
        },
        "initial_state": state,
        "errors": list(net.errors()),
        "next_steps": [
            f"Advance again with step_simulation('{net.path()}', 5)",
        ],
    }


@tool()
def sim_memory(dopnet: str, top: int = 15) -> dict[str, Any]:
    """Break simulation memory down by object and by subdata.

    `hou.DopSimulation.memoryUsage()` only gives a total; to see what consumes it, this
    reads each object's Basic-record memusage. In pyro, one field often takes half of
    everything.

    Args:
        dopnet: DOP network path.
        top: How many of the largest subdata entries to show.
    """
    net = require_dopnet(dopnet)
    sim = net.simulation()

    objects = []
    heaviest: list[dict[str, Any]] = []
    for obj in sim.objects():
        own = memory_of(obj)
        children = []
        for key, data in obj.subData().items():
            size = memory_of(data)
            if not size:
                continue
            children.append({"name": key, "data_type": data.dataType(), "bytes": size})
            heaviest.append(
                {"object": obj.name(), "name": key, "data_type": data.dataType(), "bytes": size}
            )
        children.sort(key=lambda entry: entry["bytes"], reverse=True)
        objects.append(
            {
                "name": obj.name(),
                "bytes": own,
                "sub_data_bytes": sum(entry["bytes"] for entry in children),
                "sub_data": children[:top],
            }
        )

    heaviest.sort(key=lambda entry: entry["bytes"], reverse=True)
    objects.sort(key=lambda entry: entry["sub_data_bytes"], reverse=True)

    total = int(sim.memoryUsage())
    return {
        "dopnet": net.path(),
        "frame": hou.frame(),
        "total_bytes": total,
        "total_mb": round(total / (1024 * 1024), 3),
        "cache_max_mb": int(net.evalParm("cachemaxsize")),
        "objects": objects,
        "heaviest": heaviest[:top],
        "solvers": [node.path() for node in solver_nodes(net)],
        "next_steps": [
            "If memory hits the limit, raise the dopnet's cachemaxsize or "
            "turn on cachetodisk",
            f"Clear the cache with reset_simulation('{net.path()}')",
        ],
    }
