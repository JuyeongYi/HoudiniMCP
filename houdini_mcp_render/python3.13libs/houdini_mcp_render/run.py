"""Start renders in the background with a USD Render ROP (start_render).

**`start_render`** - creates or reuses a USD Render ROP (`usdrender_rop`, Karma) in the scene,
sets the range and output, and renders that ROP in a separate hython process. Houdini does not
stop. It does not export the stage with Python and launch husk directly - results going out to disk
are made with a ROP (CLAUDE.md). The ROP stays in the scene, so a person can rerun the same render with one
button, and since the LOP is recooked per frame, animation such as SOP Import
also renders correctly per frame.

Before starting, it runs the same check as `validate_render` (pre-validation) to prevent launching an expensive render
without camera, lights or output path (it can be turned off with `skip_validation=True`).
A check render cuts the Karma sample count with `samples_percent` to run fast, and `target` can take not
only a LOP but also the path of an existing `.usd`/`.usda`/`.usdc`/`.usdz` file directly (that
file is rendered as is via the ROP's Render Existing File - it is not brought up as a LOP).

Progress is watched by base's `job_status`. Right after launching, the job file (the background job
convention of `_common.md`) is written filled in up to pid, pack and kind, and `ALF_PROGRESS n%`
printed by husk via `alfprogress` is read as the progress. **Cancelling is done by base's `cancel_job(job)`** -
render's own `cancel_render` was removed after the audit (D6). render only takes care of leaving the fields
the job file needs.

If you want to run a short check render to the end on the spot (blocking, when progress does not
need to be seen), use base's `run_rop`. `start_render` is always background. The ROP's
`executebackground` button is not used (see the measurements in the `_rop` module).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop_util
from ._common import lop_stage
from ._usdrender import expected_product_outputs, render_checks
from .check import _resolve_lop

RENDER_ROP_TYPES = ("usdrender_rop", "usdrender")
"""USD Render ROPs inside a LOP network and USD Render ROPs in /out."""

USD_SUFFIXES = (".usd", ".usda", ".usdc", ".usdz")


def _safe_name(text: str) -> str:
    """Make it usable as a node name. Only alphanumerics and underscores are safe for Houdini node names."""
    name = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "usd"
    return name if not name[0].isdigit() else f"n_{name}"


def _open_usd(usd_file: Path):
    """Open a .usd file read-only for checking. None if it cannot be opened."""
    from pxr import Usd

    try:
        return Usd.Stage.Open(usd_file.as_posix())
    except Exception:  # noqa: BLE001 - only the check cannot be done; husk judges the render
        return None


def _plan_target(target: str) -> tuple[str, Any]:
    """Sort out what target is. Do not change the scene yet (so that no trace is left if the check fails).

    One of ("usd_file", Path) / ("rop", RopNode) / ("lop", LopNode).
    """
    node = hou.node(target)
    if node is None:
        usd_file = paths.to_path(target)
        if not usd_file.is_file():
            raise ValueError(
                f"Neither a node nor a file: {target}. Pass a LOP node path (/stage/...), "
                f"a USD Render ROP path, or the path of an existing .usd file."
            )
        if usd_file.suffix.lower() not in USD_SUFFIXES:
            raise ValueError(
                f"Not a USD file: {usd_file.as_posix()} (extension {usd_file.suffix!r}). "
                f"Only {'/'.join(USD_SUFFIXES)} can be rendered."
            )
        if hou.node("/stage") is None:
            raise ValueError("There is no /stage network. A LOP network is needed to hold the USD Render ROP.")
        return "usd_file", usd_file
    if isinstance(node, hou.RopNode):
        if node.type().name() not in RENDER_ROP_TYPES:
            raise ValueError(
                f"{target} is a {node.type().name()}. start_render only runs USD Render "
                f"ROPs ({', '.join(RENDER_ROP_TYPES)}). For other ROPs use base "
                f"run_rop(path, background=True)."
            )
        return "rop", node
    if isinstance(node, hou.LopNode):
        return "lop", node
    raise ValueError(
        f"{target} is a {node.type().category().name()} node ({node.type().name()}). "
        f"Pass a LOP node, a USD Render ROP, or a .usd file path."
    )


def _validation_stage(kind: str, subject: Any):
    """Stage to check before rendering. If the ROP is set to render a file, open that file."""
    if kind == "usd_file":
        return _open_usd(subject)
    if kind == "rop":
        existing = subject.parm("dorenderexisting")
        if existing is not None and existing.eval():
            return _open_usd(paths.to_path(subject.evalParm("renderexisting")))
        try:
            return lop_stage(_resolve_lop(subject.path()))
        except ValueError:
            return None
    return lop_stage(subject)


def _make_rop(kind: str, subject: Any, comment: str, rop_name: str | None) -> hou.RopNode:
    """After passing the check, create or reuse the ROP and set the target."""
    if kind == "rop":
        subject.setComment(comment)
        subject.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return subject
    if kind == "usd_file":
        # Hand the file to husk as is via the ROP's Render Existing File. Why it is not brought up
        # as a LOP (measured): the reference LOP moves the content under /<file name> and loses the RenderSettings
        # path and the default settings metadata, and with the sublayer LOP the HoudiniLayerInfo(Placeholder)
        # in the file written by Houdini makes the ROP drop the content when saving, so husk fails
        # with "No cameras found". Render Existing File has neither problem.
        rop = rop_util.ensure_rop(
            hou.node("/stage"), "usdrender_rop",
            rop_name or f"render_usd_{_safe_name(subject.stem)}", comment,
        )
        rop.parm("dorenderexisting").set(1)
        rop.parm("renderexisting").set(paths.to_parm(subject.as_posix()))
        return rop
    rop = rop_util.ensure_rop(
        subject.parent(), "usdrender_rop", rop_name or f"render_{subject.name()}", comment
    )
    rop.parm("loppath").set(subject.path())
    existing = rop.parm("dorenderexisting")
    if existing is not None:
        existing.set(0)  # if it is a ROP previously used for rendering a .usd file, return it to the LOP side.
    return rop


def _menu_tokens(parm: hou.Parm) -> list[str]:
    try:
        return [token for token in parm.menuItems() if token and token != "_separator_"]
    except hou.OperationFailed:
        return []


def _apply_overrides(
    rop: hou.RopNode,
    output: str | None,
    resolution: list[int] | None,
    renderer: str | None,
    settings_prim: str | None,
    samples_percent: float | None,
) -> dict[str, Any]:
    """Overrides set on the ROP. Returns what was set."""
    applied: dict[str, Any] = {}
    if renderer:
        parm = rop.parm("renderer")
        tokens = _menu_tokens(parm) if parm is not None else []
        if renderer not in tokens:
            raise ValueError(
                f"Not a render delegate this ROP accepts: {renderer!r}. Accepted values: "
                f"{', '.join(tokens) or 'none'}. Check the installed delegates with "
                f"list_renderers."
            )
        parm.set(renderer)
        applied["renderer"] = renderer
    if output:
        paths.require_resolved(output)
        rop.parm("outputimage").set(paths.to_parm(output))
        mkpath = rop.parm("mkpath")
        if mkpath is not None:
            mkpath.set(1)
        applied["outputimage"] = paths.to_parm(output)
    if resolution:
        if len(resolution) != 2 or min(int(v) for v in resolution) <= 0:
            raise ValueError(
                f"resolution must be two positive numbers as [width, height]: {resolution}"
            )
        rop.parm("override_res").set("specific")
        rop.parm("res_user1").set(int(resolution[0]))
        rop.parm("res_user2").set(int(resolution[1]))
        applied["resolution"] = [int(resolution[0]), int(resolution[1])]
    if settings_prim:
        rop.parm("rendersettings").set(settings_prim)
        applied["rendersettings"] = settings_prim
    if samples_percent is not None:
        if not 0 < samples_percent <= 100:
            raise ValueError(
                f"samples_percent must be greater than 0 and at most 100: {samples_percent}. "
                f"To change the absolute sample count use set_render_settings(samples=...)."
            )
        rop.parm("karma_percentofsamples").set(float(samples_percent))
        applied["karma_percentofsamples"] = float(samples_percent)
    return applied


@tool()
@undoable("Start render")
def start_render(
    target: str,
    comment: str,
    frame_range: list[float] | None = None,
    output: str | None = None,
    resolution: list[int] | None = None,
    renderer: str | None = None,
    settings_prim: str | None = None,
    samples_percent: float | None = None,
    rop_name: str | None = None,
    skip_validation: bool = False,
) -> dict[str, Any]:
    """Put a USD Render ROP (Karma) in the scene and render it in a separate hython; Houdini does not block.

    The ROP is chosen by target:

    - LOP node: creates or reuses a `render_<LOP name>` USD Render ROP in the same
      network and points its `loppath` at that LOP.
    - USD Render ROP: that ROP is used as is.
    - .usd file: puts a `render_usd_<file name>` USD Render ROP in /stage and
      renders the file through the ROP's Render Existing File.

    Runs the same check as `validate_render` first, and does not start the render
    if there is no camera or the output path is not writable (turn off with
    `skip_validation=True`). The scene must have been saved at least once. The
    user's .hip is not overwritten; the current state is saved as a copy and that
    is rendered.

    Call base `job_status(job)` with the returned `job` to see progress
    (ALF_PROGRESS), the log tail and whether the expected outputs exist. When it
    finishes, always verify the result pixels with `image_info` /
    `image_sequence_report`. To stop, use base `cancel_job(job)` (render only
    records pid, pack and kind in the job file). To run a short check render to
    completion in blocking mode, use base `run_rop`.

    Args:
        target: LOP node path (/stage/karma_settings), USD Render ROP path
            (/stage/render_beauty), or the path of a .usd/.usda/.usdc/.usdz file
            to render.
        comment: English comment for the ROP, saying what this render is for.
            e.g. "Beauty check render of the castle, 16 spp".
        frame_range: [start], [start, end] or [start, end, step]. If omitted, only
            the current frame is rendered. Any `$FSTART`/`$FEND` expressions on the
            ROP are cleared and this value is set. Try 1-2 frames before a long
            sequence.
        output: Output image path override (`outputimage` on the ROP). Set as
            written ($HIP, $F4 allowed). If omitted, the RenderProduct path of
            RenderSettings is used.
        resolution: [width, height] override (Override Resolution on the ROP).
        renderer: Hydra delegate token, e.g. BRAY_HdKarma, BRAY_HdKarmaXPU. Values
            not in the ROP's menu are rejected. Check with `list_renderers`.
        settings_prim: RenderSettings prim path to use. Defaults to the stage default.
        samples_percent: Reduce the Karma sample count to this percentage, in
            (0, 100]. For check renders.
        rop_name: Name for a newly created ROP, showing its role
            (render_castle_beauty). Defaults to render_<LOP name> or
            render_usd_<file name>.
        skip_validation: Skip the pre-render check.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Write one line in English saying why this render ROP exists."
        )
    rop_util.require_saved_scene()
    kind, subject = _plan_target(target)
    stage = _validation_stage(kind, subject)

    validation: dict[str, Any] | None = None
    if stage is not None and not skip_validation:
        validation = render_checks(stage, settings_prim)
        errors = list(validation["errors"])
        if output:
            # If there is an overridden output, a RenderProduct path problem does not block the render.
            errors = [e for e in errors if "output path" not in e.lower() and "productName" not in e]
        if errors:
            raise ValueError(
                "The render cannot be started:\n- " + "\n- ".join(errors)
                + "\nFix these and call again, or pass skip_validation=True to try anyway."
            )

    rop = _make_rop(kind, subject, comment.strip(), rop_name)
    applied = _apply_overrides(rop, output, resolution, renderer, settings_prim, samples_percent)
    start, end, step = rop_util.set_range(rop, frame_range)
    frames = rop_util.frames_of(start, end, step)
    expected = rop_util.rop_outputs(rop, frames)
    if not expected and stage is not None:
        expected = expected_product_outputs(stage, settings_prim, frames)

    job = rop_util.launch(rop, start, end, step, expected)
    result: dict[str, Any] = {
        "job": job["job"],
        "rop": rop.path(),
        "rop_type": rop.type().name(),
        "comment": rop.comment(),
        "source": kind,
        "loppath": rop.evalParm("loppath") if kind != "usd_file" else None,
        "usd_file": subject.as_posix() if kind == "usd_file" else None,
        "frame_range": [start, end, step],
        "overrides": applied,
        "expected_outputs": expected,
        "pid": job["pid"],
        "log": job["log"],
        "next": (
            f"See progress and log with job_status('{job['job']}'). When it finishes, "
            f"verify the result pixels with image_info."
        ),
    }
    if not expected:
        result["note"] = (
            "The output path is not known in advance (could not read productName of the "
            "RenderProduct). Pass the path with the output argument to track expected outputs."
        )
    if validation and validation["warnings"]:
        result["warnings"] = validation["warnings"]
    return result
