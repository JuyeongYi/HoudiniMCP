"""Bake the simulation to .sim files through a Dynamics ROP, read it back, and check cache status.

A DOP cache differs from a SOP cache. It holds not one frame of geometry but the **entire
sim state** (objects, fields, constraints, solver internal state). So a sim
can be resumed from a single file.

Disk output goes through a ROP per the repository rule: the Dynamics ROP (`dop`) in `/out`.
Foreground and background use the **same ROP** and differ only in how they run. The ROP stays
in the scene, so a person can rerun the same bake later with one button.

Measured (Houdini 22.0.368):

- The Output DOP's `execute` ignores its own f1/f2 and bakes the playbar range (giving 1-5
  baked 240 frames). It is not used.
- The Dynamics ROP respects its own f1/f2 and writes **one file per frame** (3-7 -> 5 with
  substep=2). `$SF` is the sim frame, so it is numbered 5, 7, 9 ..., and the
  directory is scanned rather than computing and guessing file names.
- The per-frame report of a foreground bake is collected in `addRenderEventCallback`'s PostFrame.
  The scene's postframe script parameter is not touched.
- Reading back puts a File DOP (`file`) in read mode at the end of the chain. The File DOP's `mode` is
  an integer menu that does not accept tokens (`set('read')` gives TypeError), so it is set by index.
"""

from __future__ import annotations

import time
from pathlib import PurePosixPath
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths, _rop
from ._common import create_in, described, require_comment, require_dopnet, set_menu
from ._state import frame_record, summarize

CACHE_NODE = "sim_cache"
"""Name of the File DOP used for reading back. load_sim_cache finds and creates it by this name."""


def _rop_name(net: hou.Node) -> str:
    return f"{net.name()}_sim_rop"


def _written(pattern: str) -> list[dict[str, Any]]:
    """Find the files matching the pattern on disk. Does not compute and guess the $SF numbers."""
    return [{"path": f.as_posix(), "bytes": f.stat().st_size} for f in _paths.resolve_files(pattern)]


def _mode_token(node: hou.DopNode) -> str:
    """File DOP's mode as a human-readable token. It is an ordered menu, so eval is an integer."""
    parm = node.parm("mode")
    items = parm.parmTemplate().menuItems()
    index = int(parm.eval())
    return items[index] if 0 <= index < len(items) else str(index)


def _sim_rops(net: hou.Node) -> list[hou.RopNode]:
    """Dynamics ROPs that bake this dopnet (across all of /out)."""
    found = []
    rop_type = hou.nodeType(hou.ropNodeTypeCategory(), "dop")
    for node in rop_type.instances() if rop_type else ():
        target = hou.node(node.parm("doppath").evalAsString()) if node.parm("doppath") else None
        if target is not None and target.path() == net.path():
            found.append(node)
    return found


def _bake_foreground(driver: hou.RopNode, net: hou.Node, deep: bool, speed_limit: float) -> dict[str, Any]:
    """Bake the ROP in the foreground and record the sim state at every PostFrame."""
    records: list[dict[str, Any]] = []
    began = {"t": time.perf_counter()}

    def on_event(node: hou.RopNode, event: Any, when: float) -> None:
        if event == hou.ropRenderEventType.PreFrame:
            began["t"] = time.perf_counter()
        elif event == hou.ropRenderEventType.PostFrame:
            elapsed = time.perf_counter() - began["t"]
            frame = int(round(hou.timeToFrame(when)))
            records.append(frame_record(net, frame, elapsed, list(net.errors()), deep, speed_limit))

    original = hou.frame()
    driver.addRenderEventCallback(on_event)
    try:
        _rop.render_foreground(driver)
    finally:
        driver.removeRenderEventCallback(on_event)
        hou.setFrame(original)
    return summarize(records)


@tool()
@undoable("Write simulation cache")
def write_sim_cache(
    dopnet: str,
    directory: str,
    start: int,
    end: int,
    comment: str,
    filename: str | None = None,
    compress: bool = True,
    deep_fields: bool = False,
    speed_limit: float = 1.0e5,
    background: bool = False,
) -> dict[str, Any]:
    """Bake the simulation to .sim files for a frame range through a Dynamics ROP in /out.

    The ROP is created (or reused) as `<dopnet name>_sim_rop` and stays in the scene. The
    sim is initialized before baking (initsim), so stale results in memory never mix in.

    - Foreground (background=False): runs the ROP and returns per-frame cook time, memory
      and divergence signs in the same shape as `test_simulation`, so you never learn
      after 20 minutes that it blew up at frame 3. The main thread has a time limit (120 s by default), so
      try a short range first for long jobs.
    - Background (background=True): bakes the same ROP in a separate hython process and
      returns immediately. **The user's .hip is not saved**: a snapshot copy of the current
      session is written for that process, and unsaved changes stay in this session. A
      scene that was never saved is refused (no path to snapshot). Follow progress with
      `job_status(job)`. There is no per-frame report.

    To hook the baked cache back into the sim, use `load_sim_cache`.

    Args:
        dopnet: DOP network path.
        directory: Directory for the .sim files. Variables such as $HIP are kept verbatim
            on the ROP so they still resolve if the scene moves. The ROP creates it if missing.
        start: Start frame.
        end: End frame. First try 1-2 frames, close to start.
        comment: Required. Comment for the ROP, in English (stored in the scene),
            e.g. "Bake tower collapse, frames 1-120".
        filename: File-name pattern. Omit for "<dopnet name>.$SF.sim". It must contain
            $SF (simulation frame) or $F for the frame number.
        compress: Compress the .sim files. Off makes them bigger but reads slightly faster.
        deep_fields: Include field histograms in the foreground report.
        speed_limit: In the foreground report, point/rigid-body speeds above this value
            are flagged as divergence.
        background: True bakes in a separate process and does not wait for completion.
    """
    net = require_dopnet(dopnet)
    require_comment(comment)
    if end < start:
        raise ValueError(f"end ({end}) is before start ({start}). A simulation can only be baked forward.")
    _paths.require_resolved(directory)

    pattern = _paths.to_parm(filename or f"{net.name()}.$SF.sim")
    if not _paths.FRAME_TOKENS.search(pattern):
        raise ValueError(
            f"filename has no frame-number token: {pattern!r}. "
            f"Include $SF, like '{net.name()}.$SF.sim'; otherwise a single file is overwritten."
        )
    full_pattern = str(PurePosixPath(_paths.to_parm(directory)) / pattern)

    driver, made = _rop.ensure_rop("/out", "dop", _rop_name(net), comment.strip())
    driver.parm("doppath").set(net.path())
    _rop.set_output(driver, "dopoutput", full_pattern)
    driver.parm("initsim").set(1)  # initialize the sim before baking, so earlier caches do not mix in.
    if driver.parm("compresssims") is not None:
        driver.parm("compresssims").set(1 if compress else 0)
    if driver.parm("alfprogress") is not None:
        driver.parm("alfprogress").set(1)  # so ALF_PROGRESS is printed in the background log.
    window = _rop.set_range(driver, float(start), float(end), 1.0)
    created = [described(driver, "Dynamics ROP that bakes the simulation to .sim files")] if made else []

    base: dict[str, Any] = {
        "dopnet": net.path(),
        "rop": driver.path(),
        "created": created,
        "directory": _paths.describe(directory),
        "pattern": full_pattern,
        "range": [start, end],
        "frames": window,
    }

    if background:
        job = _rop.launch(
            driver, f"{net.path()} sim cache", "sim",
            (float(start), float(end), 1.0), [full_pattern],
        )
        return {
            **base,
            "job": job,
            "next_steps": [
                f"Follow progress with job_status('{job['job']}')",
                f"When done, count files with sim_cache_status('{net.path()}') and hook up "
                f"the readback with load_sim_cache('{net.path()}', ...)",
            ],
        }

    report = _bake_foreground(driver, net, deep_fields, speed_limit)
    written = _written(full_pattern)
    total_bytes = sum(entry["bytes"] for entry in written)
    expected = end - start + 1
    result: dict[str, Any] = {
        **base,
        "frames_baked": len(report["frames"]),
        "files_written": len(written),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 3),
        "files": written[:5] + ([{"more": len(written) - 5}] if len(written) > 5 else []),
        "summary": report["summary"],
        "first_error_frame": report["first_error_frame"],
        "first_errors": report["first_errors"],
    }
    if len(written) < expected:
        result["warning"] = (
            f"Baked {expected} frames but only {len(written)} files match this pattern. "
            f"Check first_error_frame and disk space."
        )
    result["next_steps"] = [
        f"Hook the baked cache back into the sim with load_sim_cache('{net.path()}', '<comment>')",
        f"See which files are on disk with sim_cache_status('{net.path()}')",
    ]
    return result


@tool()
@undoable("Load simulation cache")
def load_sim_cache(
    dopnet: str,
    comment: str,
    pattern: str | None = None,
    enable: bool = True,
) -> dict[str, Any]:
    """Make the sim read a baked .sim cache (enable=True) or turn the readback off (enable=False).

    Places a File DOP (`sim_cache`) at the end of the chain in read mode, reusing it if
    present. Scrubbing the playbar then reads files instead of re-solving. Turning it off
    sets mode to none so the sim solves again. The File DOP's mode menu does not accept
    tokens, so this tool sets it by index; setting 'read' with set_parms fails.

    Args:
        dopnet: DOP network path.
        comment: Required. Comment for the File DOP, in English, e.g. "Read baked tower collapse".
        pattern: File pattern to read. Omit to use the dopoutput text of this dopnet's
            Dynamics ROP (the one write_sim_cache made), e.g. $HIP/sim/tower.$SF.sim.
        enable: False turns reading off (mode=none) and makes the sim solve again.
    """
    net = require_dopnet(dopnet)
    require_comment(comment)
    node = net.node(CACHE_NODE)
    created: list[dict[str, Any]] = []

    if not enable:
        if node is None:
            raise ValueError(f"{net.path()} has no {CACHE_NODE} File DOP, so there is nothing to turn off.")
        set_menu(node, "mode", "none")
        node.setComment(comment.strip())
        net.parm("resimulate").pressButton()
        return {"dopnet": net.path(), "cache_node": node.path(), "mode": "none", "created": created}

    if pattern is None:
        rops = _sim_rops(net)
        if not rops:
            raise ValueError(
                f"No Dynamics ROP bakes {net.path()}, so the pattern is unknown. Bake with "
                f"write_sim_cache first, or pass a .sim file pattern as pattern."
            )
        pattern = rops[0].parm("dopoutput").unexpandedString()
    files = _written(pattern)
    if not files:
        raise ValueError(
            f"No .sim files match {pattern}. If a background bake is running, check job_status "
            f"for completion; otherwise verify the path with sim_cache_status."
        )

    if node is None:
        output = net.displayNode()
        upstream = output.inputs() if output is not None else ()
        tail = upstream[0] if upstream and upstream[0] is not None else None
        if tail is None:
            raise ValueError(f"The output of {net.path()} has no input. Build the sim chain first.")
        node = create_in(net, "file", CACHE_NODE, comment)
        node.setFirstInput(tail)
        output.setInput(0, node)
        created.append(described(node, "Reads the baked .sim files instead of solving"))
        net.layoutChildren()
    else:
        node.setComment(comment.strip())
    node.parm("file").set(_paths.to_parm(pattern))
    set_menu(node, "mode", "read")
    net.parm("resimulate").pressButton()
    return {
        "dopnet": net.path(),
        "cache_node": node.path(),
        "mode": _mode_token(node),
        "pattern": _paths.to_parm(pattern),
        "files_on_disk": len(files),
        "created": created,
        "next_steps": [
            f"Check it reads from the cache with step_simulation('{net.path()}', 3) - cook times should be short",
            f"To solve again, call load_sim_cache('{net.path()}', '<comment>', enable=False)",
        ],
    }


@tool()
def sim_cache_status(dopnet: str, start: int | None = None, end: int | None = None) -> dict[str, Any]:
    """Cache status of this simulation: memory cache, Dynamics ROP output, and File DOP .sim files.

    - **Memory cache**: the dopnet's cacheenabled / cachemaxsize / cachetodisk and the
      bytes in use. At the limit, the earliest frames are dropped first.
    - **Disk cache**: takes the patterns of the /out Dynamics ROP that bakes this dopnet
      and of File DOPs inside it, replaces frame variables with wildcards, and scans the
      directory. `$SF` is the simulation frame, so file names are not computed.

    Args:
        dopnet: DOP network path.
        start: First frame to check. Omit for the playbar start.
        end: Last frame to check. Omit for the playbar end.
    """
    net = require_dopnet(dopnet)
    playbar = [int(v) for v in hou.playbar.frameRange()]
    first = playbar[0] if start is None else start
    last = playbar[1] if end is None else end
    if last < first:
        raise ValueError(f"end ({last}) is before start ({first}).")

    memory: dict[str, Any] = {
        "enabled": bool(net.evalParm("cacheenabled")),
        "max_size_mb": int(net.evalParm("cachemaxsize")),
        "to_disk": bool(net.evalParm("cachetodisk")),
        "compressed": bool(net.evalParm("compresssims")),
        "cache_substeps": bool(net.evalParm("cachesubsteps")),
        "used_bytes": int(net.simulation().memoryUsage()),
    }
    memory["used_mb"] = round(memory["used_bytes"] / (1024 * 1024), 3)
    memory["fraction_of_limit"] = (
        round(memory["used_mb"] / memory["max_size_mb"], 4) if memory["max_size_mb"] else None
    )

    expected = last - first + 1
    disk = []
    sources: list[tuple[hou.Node, str, str | None]] = [
        (rop, rop.parm("dopoutput").unexpandedString(), None) for rop in _sim_rops(net)
    ]
    sources += [
        (node, node.parm("file").unexpandedString(), _mode_token(node))
        for node in net.children()
        if isinstance(node, hou.DopNode) and node.type().name() == "file"
    ]
    for node, pattern, mode in sources:
        files = _written(pattern)
        total = sum(entry["bytes"] for entry in files)
        entry: dict[str, Any] = {
            "node": node.path(),
            "type": node.type().name(),
            "comment": node.comment(),
            "pattern": pattern,
            "files_on_disk": len(files),
            "expected_for_range": expected,
            "total_bytes": total,
            "total_mb": round(total / (1024 * 1024), 3),
            "sample": [f["path"] for f in files[:3]],
        }
        if mode is not None:
            entry["mode"] = mode
        if isinstance(node, hou.RopNode) and node.parm("f1") is not None:
            entry["rop_range"] = [node.evalParm("f1"), node.evalParm("f2")]
        if len(files) != expected:
            entry["note"] = (
                f"The checked range ({first}-{last}) is {expected} frames but there are {len(files)} files. "
                f"Either another range was baked, a bake is still running (job_status), or the File DOP wrote per substep."
            )
        disk.append(entry)

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "checked_range": [first, last],
        "memory_cache": memory,
        "disk_caches": disk,
    }
    if not disk:
        result["hint"] = f"{net.path()} has no disk cache. Bake one with write_sim_cache."
    return result
