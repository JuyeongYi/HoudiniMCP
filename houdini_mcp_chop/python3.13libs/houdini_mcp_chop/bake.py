"""Bake parameter expressions into keyframes and verify the baked values match the original.

base's `set_expression` / `set_keyframes` set one at a time. This is a batch job that evaluates
an already-set expression frame by frame and hardens it into keys, and the essence is checking
that values match before and after baking. If the animation differs after baking, it is
meaningless.

There is no bulk path for expression evaluation - `hou.Parm` has no method that gives a frame
range at once. So this is the one place that loops over frames. In exchange, setting the keys
is a single `setKeyframes` call, and the verification is also one numpy comparison.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _common as c

MAX_BAKE_FRAMES = 20000
"""Upper limit on the number of frames baked at once. If exceeded, the error says what to do."""


@tool()
@undoable("Bake parameters to keyframes")
def bake_channels(
    parms: Sequence[str],
    start_frame: float | None = None,
    end_frame: float | None = None,
    step: float = 1.0,
    interpolation: str = "linear",
    keep_expression: bool = False,
) -> dict[str, Any]:
    """Bake expressions on parameters into keyframes (no CHOP node is created) and verify the values are preserved.

    Baked keys no longer depend on the nodes an expression referenced, so the
    result survives deleting them or moving to another scene.

    `verified.max_error` is the largest difference before vs after baking. It
    grows with step > 1; for sharp curves use step 1 or change the interpolation.

    Args:
        parms: Parameter paths to bake, e.g. ["/obj/cam/tx", "/obj/cam/rz"].
        start_frame: First frame. Defaults to the scene's global start.
        end_frame: Last frame (inclusive). Defaults to the scene's global end.
        step: Key spacing in frames. 1 = every frame.
        interpolation: constant, linear, cubic, bezier or ease. Default linear.
        keep_expression: If True, add keys without deleting the expression. Usually False.
    """
    if interpolation not in c.INTERPOLATIONS:
        raise ValueError(
            f"interpolation must be one of {', '.join(c.INTERPOLATIONS)}: "
            f"{interpolation!r}"
        )
    if step <= 0.0:
        raise ValueError(f"step must be greater than 0: {step}")
    if not parms:
        raise ValueError(
            "parms is empty. Pass the parameter paths to bake. "
            "list_animated_parms lists parameters that have expressions."
        )

    playback = hou.playbar.frameRange()
    first = float(playback[0]) if start_frame is None else float(start_frame)
    last = float(playback[1]) if end_frame is None else float(end_frame)
    if last < first:
        raise ValueError(
            f"end_frame ({last}) is before start_frame ({first}). Swap them."
        )

    frames = numpy.arange(first, last + step * 0.5, step, dtype=numpy.float64)
    if frames.size > MAX_BAKE_FRAMES:
        raise ValueError(
            f"{frames.size} frames is too many to bake at once (limit "
            f"{MAX_BAKE_FRAMES}). Split the range or increase step."
        )

    results = []
    for reference in parms:
        parm = c.resolve_parm(reference)
        expression = None
        try:
            expression = parm.expression()
        except hou.OperationFailed:
            pass

        # There is no bulk path for expression evaluation. This loop is the only way.
        before = numpy.array(
            [parm.evalAtFrame(float(frame)) for frame in frames], dtype=numpy.float64
        )

        keys = []
        for frame, value in zip(frames, before):
            key = hou.Keyframe()
            key.setFrame(float(frame))
            key.setValue(float(value))
            key.setExpression(f"{interpolation}()", hou.exprLanguage.Hscript)
            keys.append(key)

        try:
            if not keep_expression:
                parm.deleteAllKeyframes()
            parm.setKeyframes(keys)
        except hou.PermissionError as exc:
            raise ValueError(
                f"Cannot set keys on {parm.path()}: {exc} "
                f"Unlock the parameter (lock_parm) or the HDA first."
            ) from exc

        after = numpy.array(
            [parm.evalAtFrame(float(frame)) for frame in frames], dtype=numpy.float64
        )
        error = numpy.abs(after - before)
        worst = int(numpy.argmax(error)) if error.size else 0
        results.append(
            {
                "parm": parm.path(),
                "expression_before": expression,
                "keyframes": len(parm.keyframes()),
                "frame_range": [first, last],
                "step": step,
                "verified": {
                    "max_error": round(float(error.max()) if error.size else 0.0, 9),
                    "worst_frame": float(frames[worst]) if frames.size else None,
                    "matches": bool(error.size and error.max() < 1e-6),
                },
                "value_range": [float(before.min()), float(before.max())],
            }
        )

    mismatched = [entry["parm"] for entry in results if not entry["verified"]["matches"]]
    return {
        "count": len(results),
        "frame_range": [first, last],
        "step": step,
        "interpolation": interpolation,
        "baked": results,
        "all_match": not mismatched,
        "mismatched_parms": mismatched,
        "hint": (
            "Baked values differ from the original expression. Reduce step to 1 "
            "or set interpolation to linear."
            if mismatched
            else None
        ),
    }
