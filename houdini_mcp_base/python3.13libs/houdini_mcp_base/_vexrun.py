"""Run a VEX snippet without creating a node in the scene (no tools) - shared by volumes and measure.

Put the snippet into the verb of an Attribute VOP (`hou.SopVerb`) and run it on a copy of the geometry. No
node is created, so the scene and the Undo history stay as they were. VEX does the computation and Python only
feeds inputs and takes out results.

Measured (Houdini 22.0.368):
  - bindclass is 0 detail / 1 prim / 2 point / 3 vertex.
  - Giving bindgroup a group name or number range runs only on those elements. The new attribute on the other elements
    stays at the default (0) - measure separates them out with a marker attribute so they do not mix into stats.
  - One line of `length(@P)` on 1M points takes about 0.1 s.
  - A compile error comes as hou.OperationFailed, and the message contains `Error: <internal>: ... (line,col)`
    as a position relative to the snippet.
"""

from __future__ import annotations

from typing import Sequence

import hou

BIND_CLASS = {"detail": 0, "prim": 1, "point": 2, "vertex": 3}


class VexRunError(ValueError):
    """The snippet did not compile or failed while running. The message is only the VEX error lines."""


def run_snippet(
    inputs: Sequence[hou.Geometry], snippet: str, run_over: str = "point", group: str = ""
) -> hou.Geometry:
    """Geometry result of running the snippet on a copy of inputs[0]. inputs[1:] are inputs 1-3."""
    verb = hou.sopNodeTypeCategory().nodeVerbs()["attribvop"]
    # The verb is a single global, so values from the previous call remain. Set all the parameters used every time.
    verb.setParms({
        "vexsrc": 3,
        "bindclass": BIND_CLASS[run_over],
        "vexsnippet": snippet,
        "bindgroup": group or "",
    })
    out = hou.Geometry()
    try:
        verb.execute(out, list(inputs))
    except hou.Error as exc:
        raise VexRunError(vex_errors(str(exc))) from exc
    return out


def vex_errors(text: str) -> str:
    """Pick only the VEX Error/Warning lines from a verb error message. The position (line,col) is relative to the snippet."""
    found = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("Error:", "Warning:")):
            kind, _, rest = line.partition(":")
            found.append(f"{kind}: {rest.strip().replace('<internal>: ', '')}")
    return "\n".join(found) or text.strip()[:600]
