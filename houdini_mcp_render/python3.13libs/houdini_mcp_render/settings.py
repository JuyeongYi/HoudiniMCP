"""Read render settings from the stage (render_settings, list_renderers).

Reads **the UsdRender prims stamped on the stage**, not node parameters. Karma is
a USD render delegate, so what the render actually uses is not the parameters of `karmarendersettings`
but the RenderSettings prim they produce. Parameter names change as
the version goes up, but the USD schema does not.

The tool that **changes** settings is `set_render_settings` in the `configure` module. Even that re-checks the result
through this module's read path after writing.
"""

from __future__ import annotations

import subprocess
from typing import Any

from houdini_mcp import tool

from . import _paths as paths
from ._common import clip, lop_stage, require_lop
from ._usdrender import (
    describe_settings,
    find_settings_prims,
    resolve_settings,
    stage_frame_range,
)

_RENDERERS_CACHE: dict[str, Any] | None = None
"""The delegate list does not change within a session. Launching husk takes about 2 seconds."""


@tool()
def render_settings(path: str, settings_prim: str | None = None) -> dict[str, Any]:
    """Read the render settings of a LOP node's stage through the UsdRender schema.

    Returns resolution, camera, output path and the AOV list in one call. These
    are the values the render will actually use, not node parameters, so check
    here when a parameter you set does not seem to take effect.

    Delegate-specific settings (`karma:global:samplesperpixel` etc.) are outside
    the schema, so `renderer_settings` contains only those that actually have a
    value authored.

    Args:
        path: LOP node path, e.g. /stage/karma_settings.
        settings_prim: RenderSettings prim path to read. Defaults to the stage default.
    """
    node = require_lop(path)
    stage = lop_stage(node)
    settings = resolve_settings(stage, settings_prim)
    return {
        "node": node.path(),
        "comment": node.comment(),
        "settings_prims": find_settings_prims(stage),
        "frame_range": stage_frame_range(stage),
        **describe_settings(stage, settings),
    }


@tool()
def list_renderers() -> dict[str, Any]:
    """List the Hydra render delegates this installation can use for final renders with husk.

    Asks `husk --list-renderers` directly; names are not guessed. The values
    accepted by the `renderer` argument of `start_render` are the ones marked
    supported here (e.g. BRAY_HdKarma). Delegates marked unsupported cannot
    produce a final render with husk; **viewport-only delegates** (e.g. Storm)
    may be listed but `start_render` rejects them. To see or change which
    delegate the viewport uses, use base `set_viewport_renderer(name=None)`
    (omit name to query), not this tool. The result is cached for the session.
    """
    global _RENDERERS_CACHE
    if _RENDERERS_CACHE is not None:
        return _RENDERERS_CACHE

    husk = paths.require_hfs_bin("husk")
    try:
        proc = subprocess.run(
            [str(husk), "--list-renderers"],
            capture_output=True,
            text=True,
            # Reading with the locale default codec (cp949 on Korean Windows) breaks decoding.
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "husk --list-renderers did not finish within 120 seconds. "
            "Check that the license server is responding."
        ) from exc

    renderers = []
    # husk prints the list to stderr (confirmed by measurement). Walk both.
    for line in (proc.stdout + "\n" + proc.stderr).splitlines():
        stripped = line.strip()
        if not stripped.startswith("- "):
            continue
        body = stripped[2:]
        unsupported = body.endswith("- unsupported")
        if unsupported:
            body = body[: -len("- unsupported")].strip()
        name, _, label = body.partition(" (")
        renderers.append({
            "name": name.strip(),
            "label": label.rstrip(")").strip() or None,
            "supported": not unsupported,
        })

    if not renderers:
        raise RuntimeError(
            f"Could not read the delegate list. husk output: "
            f"{clip(proc.stdout + proc.stderr)}"
        )

    _RENDERERS_CACHE = {
        "husk": str(husk),
        "count": len(renderers),
        "renderers": renderers,
        "supported": [r["name"] for r in renderers if r["supported"]],
    }
    return _RENDERERS_CACHE
