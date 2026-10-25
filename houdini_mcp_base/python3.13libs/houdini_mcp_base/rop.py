"""Run ROPs to bake caches, renders and exports: one generic run tool plus helpers shared by packs.

Handing frames to a ROP instead of cooking and saving them in a Python loop gets you two things.
Houdini does the frame progression and path expansion, and a background run avoids the
main-thread 120 s limit (`MainThreadTimeout`). The leftover ROP stays in the scene, so the
user can rerun the same job from the button.

Measured (Houdini 22.0.368):

- `executebackground` temporarily saves the hip and starts a separate process.
  **For an unsaved scene a modal dialog appears and blocks the main thread.** So
  the save state is checked before pressing it.
- `f1`/`f2`/`f3` carry `$FSTART`/`$FEND` expressions by default. Setting a value
  without clearing the expression is ignored.
- `execute` is a button. Press it; do not set a value.
- **Pressing the `executebackground` button does nothing** (measured in 22.0.368:
  no temporary hip, no process, no error). So for background runs we start
  `$HFS/bin/hython` ourselves. Running the same scene with `hbatch` bakes
  correctly, so it is not a licensing problem.
- Set the **raw** text on output path parameters. Putting the expanded form breaks
  the scene when it is moved.
- The background process reads the **scene on disk**. To avoid overwriting the
  user's scene file, take a snapshot with `hou.hipFile.saveAsBackup()`, move it to
  the job directory, and have the background side restore `$HIP` with
  `hou.hipFile.setName(original path)` (measured: saveAsBackup does not touch the
  current name or the "unsaved" marker, and after setName `$HIP` resolves to the
  original directory).
- Work started in the background leaves a job file (`<tempdir>/houdini_mcp_jobs/<job>.json`).
  `job_status` reads it and reports progress, whether it finished, and the log tail.
  The convention is a contract shared across packs, so other packs use the same shape.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import paths

FRAME_PARMS = ("f1", "f2", "f3")
"""Frame range parameters of a ROP. The defaults are expressions, so clear them before writing."""


def require_saved_scene(action: str) -> str:
    """Check the scene state before a background run. Blocks a scene that was never saved.

    `executebackground` saves the current scene to a temporary file and starts from
    it, so unsaved changes go along too. But for a scene that was never saved, a modal
    dialog asking where to save appears and freezes the main thread (measured).
    """
    path = hou.hipFile.path()
    if hou.hipFile.isNewFile() or not path:
        raise ValueError(
            f"The scene has never been saved, so it cannot run in the background ({action}). "
            f"A save dialog would appear and freeze Houdini. Save it once with "
            f"save_scene and call again."
        )
    return path


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """Reuse a ROP with the same name if there is one, otherwise create it.

    Keeps `geometry1`, `geometry2` from piling up every time the same target is baked twice.
    """
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No such network: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not a {node_type}, "
                f"so it cannot be reused. Pass a different name."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    rop.moveToGoodPosition()
    return rop


def set_output(rop: hou.RopNode, parm_name: str, file_path: str) -> str:
    """Set the output path as raw text. The ROP's mkpath creates the directory."""
    parm = rop.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{rop.path()} has no {parm_name} parameter. Check the ROP type."
        )
    paths.require_resolved(file_path)
    raw = paths.to_parm(file_path)
    parm.set(raw)
    mkpath = rop.parm("mkpath")
    if mkpath is not None:
        mkpath.set(1)
    return raw


def set_range(rop: hou.RopNode, start: float | None, end: float | None, step: float = 1.0) -> dict[str, Any]:
    """Set the frame range. Without start, bake only the current frame.

    First clear the default expressions (`$FSTART`/`$FEND`) of `f1`/`f2`/`f3`. If they
    are not cleared, the expression wins even when a value is set.
    """
    trange = rop.parm("trange")
    if start is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    if end is None:
        end = start
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # clear the default expression ($FSTART etc.); otherwise the value is ignored.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


def press(rop: hou.RopNode, background: bool, action: str) -> dict[str, Any]:
    """Run the ROP. In background mode, start a hython process and return immediately."""
    if background:
        return launch(rop, action)
    try:
        rop.render(verbose=False)
    except hou.OperationFailed as exc:
        raise ValueError(f"Running {rop.path()} failed: {exc}") from exc
    return {"started": True, "background": False, "completed": True}


SPAWN_SCRIPT = """import json
import sys

import hou

config = json.loads(open(sys.argv[1], encoding="utf-8").read())
hou.hipFile.load(config["snapshot"], suppress_save_prompt=True, ignore_load_warnings=True)
# The snapshot is in the job directory. Restore the original name so $HIP resolves to the user's directory.
hou.hipFile.setName(config["scene"])
node = hou.node(config["rop"])
if node is None:
    raise SystemExit("no such node: " + config["rop"])
if config.get("button"):
    node.parm(config["button"]).pressButton()
else:
    kwargs = {"verbose": True, "ignore_inputs": bool(config.get("ignore_inputs"))}
    if config.get("frames"):
        kwargs["frame_range"] = tuple(config["frames"])
    node.render(**kwargs)
print("done", config["rop"])
"""
"""Script the background process runs. hython takes a file rather than `-c`, which avoids
quoting problems. The only argument is one JSON config file."""

JOB_DIR_NAME = "houdini_mcp_jobs"
"""Directory name where job files are collected. A convention shared across packs (under `tempfile.gettempdir()`)."""

PROGRESS_REGEX = r"\((\d+) of (\d+)\)"
"""Regex that extracts progress from the "(3 of 24)" printed by `node.render(verbose=True)`."""

RUNNING: dict[str, subprocess.Popen] = {}
"""Processes started in this session. job_status reads their exit code (those of other sessions are seen by pid only)."""


JOB_DIR_ENV = "HOUDINI_MCP_JOB_DIR"


def job_dir() -> Path:
    """Job file directory. HOUDINI_MCP_JOB_DIR if set, otherwise under `tempfile.gettempdir()`.

Every pack computes it with the same rule (packs do not import each other, so this function is copied per pack).
The value is set in the package JSON - use it on machines where the temp folder is cleaned
periodically, or when you want job records kept under the project.
"""
    raw = os.environ.get(JOB_DIR_ENV, "").strip()
    directory = Path(raw) if raw else Path(tempfile.gettempdir()) / JOB_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def write_job(record: dict[str, Any]) -> Path:
    """Write a job file. Exactly the convention job_status reads."""
    target = job_dir() / f"{record['job']}.json"
    target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def snapshot_scene(work: Path) -> tuple[str, Path]:
    """Snapshot the current scene without touching the user's file. Returns (original path, snapshot).

    saveAsBackup writes to `$HIP/backup/<name>_bakN.hip`. Move it to the job directory,
    and if this call created the backup directory anew, remove the empty directory too
    (measured in the GUI: otherwise an empty `$HIP/backup` is left behind).
    """
    scene = hou.hipFile.path()
    backup_dir = Path(hou.text.expandString("$HIP")) / "backup"
    existed = backup_dir.exists()
    backup = Path(hou.hipFile.saveAsBackup())
    snapshot = work / f"snapshot{backup.suffix or '.hip'}"
    shutil.move(str(backup), str(snapshot))
    if not existed and backup.parent == backup_dir:
        try:
            backup.parent.rmdir()
        except OSError:
            pass  # keep it if it is not empty.
    return scene, snapshot


def launch(
    rop: hou.Node,
    action: str,
    frames: tuple[float, float, float] | None = None,
    *,
    ignore_inputs: bool = False,
    button: str | None = None,
    pack: str = "houdini_mcp_base",
    kind: str = "rop",
    expected: list[str] | None = None,
) -> dict[str, Any]:
    """Snapshot the current scene and start a process that bakes the ROP with hython.

    The user's scene file is not overwritten (the snapshot goes in the job directory). It
    does not wait for completion. It leaves a job file, so use `job_status(job)` to see progress and result.
    If button is given, press that button instead of render() (execute of a File Cache SOP).
    """
    require_saved_scene(action)
    hython = paths.require_hfs_bin("hython")
    job_id = f"{pack}-{uuid.uuid4().hex[:8]}"
    work = Path(tempfile.mkdtemp(prefix="hmcp_rop_"))
    scene, snapshot = snapshot_scene(work)
    script = work / "run_rop.py"
    script.write_text(SPAWN_SCRIPT, encoding="utf-8")
    config = work / "job_config.json"
    config.write_text(json.dumps({
        "snapshot": snapshot.as_posix(),
        "scene": scene,
        "rop": rop.path(),
        "frames": list(frames) if frames is not None else None,
        "ignore_inputs": ignore_inputs,
        "button": button,
    }), encoding="utf-8")
    log = work / "rop.log"
    command = [str(hython), str(script), str(config)]
    handle = log.open("w", encoding="utf-8")
    try:
        process = subprocess.Popen(
            command,
            stdout=handle,
            stderr=subprocess.STDOUT,
            cwd=str(work),
            # Keep a console window from appearing on Windows. The flag does not exist on other platforms.
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            # On POSIX start a new session (process group leader) so cancel_job can cut off
            # the children with killpg. On Windows taskkill /T cuts the tree.
            start_new_session=sys.platform != "win32",
        )
    except OSError as exc:
        raise ValueError(f"Could not start {hython}: {exc}") from exc
    finally:
        # The child inherited the handle, so close it here. Otherwise it leaks for the whole session.
        handle.close()
    RUNNING[job_id] = process
    record = {
        "job": job_id,
        "pack": pack,
        "kind": kind,
        "node": rop.path(),
        "pid": process.pid,
        "log": log.as_posix(),
        "expected_outputs": expected or [],
        "frame_range": list(frames) if frames is not None else None,
        "started": datetime.now().isoformat(timespec="seconds"),
        "started_epoch": time.time(),
        "progress_regex": PROGRESS_REGEX,
        "scene": scene,
        "snapshot": snapshot.as_posix(),
    }
    write_job(record)
    return {
        "started": True,
        "background": True,
        "job": job_id,
        "pid": process.pid,
        "scene": scene,
        "log": log.as_posix(),
        "note": (
            "Baking in a separate hython process; this call does not wait for it. "
            "The user's scene file is not overwritten - a snapshot was handed over. "
            f"Check progress, completion and output files with job_status(job={job_id!r})."
        ),
    }


OUTPUT_PARMS = (
    "picture",
    "outputimage",
    "vm_picture",
    "sopoutput",
    "dopoutput",
    "copoutput",
    "lopoutput",
    "chopoutput",
    "filename",
    "sopoutput1",
    "vm_uvoutputpicture1",
)
"""The output path parameter name differs per ROP type (measured: karma/opengl=picture,
Mantra=vm_picture, usdrender=outputimage(+lopoutput), geometry/filmboxfbx=sopoutput,
alembic=filename, dop=dopoutput, comp=copoutput, usd=lopoutput, channel=chopoutput,
baketexture=vm_uvoutputpicture1). To overwrite the output use the first one present; to
find the result use the first one that **has a value** - the lopoutput of usdrender is an internal temporary USD.

This is why there is no separate tool per type. The way to press is the same; only these names differ.
The "output path" decision in the deps module also uses this list.
"""

MAX_LISTED_OUTPUTS = 20


def output_parm(rop: hou.RopNode) -> hou.Parm | None:
    """Parameter whose output path to overwrite. The first one present."""
    for name in OUTPUT_PARMS:
        parm = rop.parm(name)
        if parm is not None:
            return parm
    return None


def _written_parm(rop: hou.RopNode) -> hou.Parm | None:
    """Parameter the actual result goes to. The first one with a non-empty value."""
    for name in OUTPUT_PARMS:
        parm = rop.parm(name)
        if parm is None:
            continue
        try:
            if parm.evalAsString().strip():
                return parm
        except hou.OperationFailed:
            continue
    return output_parm(rop)


def expected_outputs(rop: hou.RopNode, start: float, end: float, step: float) -> list[str]:
    """Try expanding the output path per frame. The same path is collected only once."""
    parm = _written_parm(rop)
    if parm is None:
        return []
    seen: list[str] = []
    frame = start
    while frame <= end and len(seen) < MAX_LISTED_OUTPUTS:
        try:
            value = parm.evalAtFrame(frame)
        except hou.OperationFailed:
            break
        if value not in seen:
            seen.append(value)
        frame += step
    return seen


MAX_INSPECTED = 4
"""Number of output files to open and inspect. Reading a whole sequence makes the response heavy."""

IMAGE_EXTENSIONS = frozenset({".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pic", ".rat", ".hdr", ".tga"})
GEOMETRY_SUFFIXES = (".bgeo.sc", ".bgeo.gz", ".bgeo", ".geo", ".obj", ".ply", ".abc")


def _frame_window(node: hou.RopNode, frame_range: list[float] | None) -> tuple[dict[str, Any], float, float, float]:
    """Frame range to run. A full range with an expression ($FSTART/$FEND) and no explicit range is refused."""
    if frame_range:
        if len(frame_range) not in (1, 2, 3):
            raise ValueError(f"frame_range must be [start], [start, end] or [start, end, step]: {frame_range}")
        start = float(frame_range[0])
        end = float(frame_range[1]) if len(frame_range) > 1 else start
        step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
        return set_range(node, start, end, step), start, end, step

    trange = node.parm("trange")
    ranged = trange is not None and trange.eval() != 0
    if not ranged:
        frame = hou.frame()
        return {"mode": "current_frame", "start": frame, "end": frame, "step": 1.0}, frame, frame, 1.0

    driven = []
    for name in ("f1", "f2"):
        parm = node.parm(name)
        if parm is None:
            continue
        try:
            driven.append(f"{name}={parm.expression()}")
        except hou.OperationFailed:
            continue
    if driven:
        raise ValueError(
            f"The frame range of {node.path()} follows the whole scene range via expressions ({', '.join(driven)}). "
            f"Running a long range in the foreground freezes Houdini for a long time. Pass frame_range - "
            f"test 1-2 frames first (e.g. frame_range=[1, 2]), then run the full range "
            f"with background=True."
        )
    start, end = node.evalParm("f1"), node.evalParm("f2")
    step = node.evalParm("f3") if node.parm("f3") is not None else 1.0
    return {"mode": "range", "start": start, "end": end, "step": step}, start, end, step or 1.0


def _is_geometry(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(suffix) for suffix in GEOMETRY_SUFFIXES)


def _inspect_image(path: Path) -> dict[str, Any]:
    import OpenImageIO as oiio

    buf = oiio.ImageBuf(str(path))
    if buf.has_error:
        return {"unreadable": buf.geterror()[:300]}
    spec = buf.spec()
    stats = oiio.ImageBufAlgo.computePixelStats(buf)
    channels = list(spec.channelnames)
    return {
        "resolution": [spec.width, spec.height],
        "channels": channels[:16],
        "channel_count": len(channels),
        "format": str(spec.format),
        "min": [round(float(v), 6) for v in stats.min[:4]],
        "max": [round(float(v), 6) for v in stats.max[:4]],
        "mean": [round(float(v), 6) for v in stats.avg[:4]],
        "nan": int(sum(stats.nancount)),
        "inf": int(sum(stats.infcount)),
        "blank": all(float(v) == 0.0 for v in stats.max[: min(3, len(channels))]),
    }


def _inspect_geometry(path: Path) -> dict[str, Any]:
    geo = hou.Geometry()
    try:
        geo.loadFromFile(str(path))
    except hou.OperationFailed as exc:
        return {"unreadable": str(exc)[:300]}
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "point_attribs": [a.name() for a in geo.pointAttribs()][:30],
    }


def inspect_files(outputs: list[str], inspect: bool) -> list[dict[str, Any]]:
    """Check whether the output files exist and, if wanted, open them and summarize the content (re-read for verification)."""
    report: list[dict[str, Any]] = []
    inspected = 0
    for raw in outputs:
        target = Path(raw)
        entry: dict[str, Any] = {"file": target.as_posix(), "exists": target.is_file()}
        if not entry["exists"]:
            entry["note"] = "No file was created at this path."
            report.append(entry)
            continue
        entry["bytes"] = target.stat().st_size
        if inspect and inspected < MAX_INSPECTED:
            try:
                if target.suffix.lower() in IMAGE_EXTENSIONS:
                    entry["image"] = _inspect_image(target)
                    inspected += 1
                elif _is_geometry(target):
                    entry["geometry"] = _inspect_geometry(target)
                    inspected += 1
            except Exception as exc:  # noqa: BLE001 - even if the summary fails, still report that the file exists
                entry["inspect_failed"] = str(exc)[:200]
        report.append(entry)
    return report


@tool()
@undoable("Run ROP")
def run_rop(
    path: str,
    frame_range: list[float] | None = None,
    background: bool = False,
    output: str | None = None,
    inspect_outputs: bool = True,
    ignore_inputs: bool = False,
) -> dict[str, Any]:
    """Run any ROP and open the resulting files to verify them: caches, renders, exports.

    There is no per-ROP-type tool: pressing works the same and only the output parameter
    name differs (`sopoutput`, `picture`, `vm_picture`, `outputimage` ...), which this tool
    picks. Creating the node and setting its parameters is done with `create_node` /
    `set_parms`. Anything written to disk goes through this tool (or write_cache), not run_python.

    **Frame range**: a ROP's f1/f2 carry $FSTART/$FEND expressions by default. If no
    frame_range is given and the ROP is in an expression-driven full-range mode, the call is
    refused and asks for a range - test 1-2 frames first, then run the full range in the background.

    **Background**: with `background=True` a scene snapshot is handed to a hython process and
    the call returns at once (long sequences in the foreground hit the main-thread time
    limit, 120 s by default). The user's scene file is not overwritten. A scene that has never been saved is
    refused (save it first with save_scene). Follow progress and results with
    `job_status(job)`, cancel with `cancel_job(job)`. The ROP's own `Render in Background`
    button is not used - it does nothing (verified in 22.0.368).

    **Karma renders** (usdrender ROP, rendering a .usd file directly): use `start_render`
    (render package) - it adds pre-validation (validate_render), quick test renders via
    samples_percent and husk progress. This tool is the generic runner for any type.

    After a foreground run it checks that output files exist and, for the first 4, reports
    image resolution/channels/pixel statistics or geometry point/prim counts. A black image
    shows up as `blank`.

    Args:
        path: ROP node path. Example: /out/wall_geo_rop, /stage/usdrender_rop1
        frame_range: [start, end] or [start, end, step]. Omit to use the range set on the ROP.
            It is left on the ROP's f1/f2 parameters so a person can re-run the same range.
        background: True bakes in a separate process and does not wait for completion.
        output: Overrides the output path. Set verbatim ($HIP, $F4 and similar variables allowed).
        inspect_outputs: After the run, open the output files and summarise their contents.
        ignore_inputs: True runs only this ROP and skips ROPs wired to its inputs.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}. Find ROPs with find_nodes(pattern='**', root='/out').")
    if not isinstance(node, hou.RopNode):
        raise ValueError(
            f"{path} is a {node.type().name()}, not a ROP. "
            f"Pass an output node in /out or /stage. To bake a SOP to disk use write_cache."
        )
    if output:
        parm = output_parm(node)
        if parm is None:
            raise ValueError(
                f"No output path parameter found on {path} (none of {', '.join(OUTPUT_PARMS)}). "
                f"Find its name with list_parms(path={path!r}, search='output') and set it with set_parms."
            )
        set_output(node, parm.name(), output)

    window, start, end, step = _frame_window(node, frame_range)
    expected = expected_outputs(node, start, end, step or 1.0)
    result: dict[str, Any] = {
        "rop": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "frames": window,
    }

    if background:
        frames = (start, end, step) if window["mode"] == "range" else None
        result["job"] = launch(
            node, f"run {path}", frames, ignore_inputs=ignore_inputs, expected=expected
        )
        result["expected_outputs"] = expected
        return result

    kwargs: dict[str, Any] = {"verbose": False, "ignore_inputs": ignore_inputs}
    if window["mode"] == "range":
        kwargs["frame_range"] = (start, end, step)
    started = time.time()
    try:
        node.render(**kwargs)
    except hou.OperationFailed as exc:
        result["render_failed"] = str(exc).splitlines()[0][:400]
    result["seconds"] = round(time.time() - started, 2)
    errors = [e.strip()[:600] for e in node.errors() if e.strip()][:5]
    warnings = [w.strip()[:600] for w in node.warnings() if w.strip()][:5]
    if errors:
        result["errors"] = errors
    if warnings:
        result["warnings"] = warnings
    result["outputs"] = inspect_files(expected, inspect_outputs)
    if not expected:
        result["next"] = (
            "No output parameter found. Check this ROP's output path parameter "
            "with list_parms(search='output')."
        )
    elif not any(entry["exists"] for entry in result["outputs"]):
        result["warning"] = "No output file was created. Check errors and node_errors on the input nodes."
    return result
