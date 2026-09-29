"""Read render settings from the stage (render_settings, list_renderers).

노드 파라미터가 아니라 **스테이지에 찍힌 UsdRender 프림**을 읽는다. Karma 는
USD 렌더 델리게이트라, 실제로 렌더에 쓰이는 것은 `karmarendersettings` 의
파라미터가 아니라 그것이 만들어 낸 RenderSettings 프림이다. 파라미터 이름은
버전이 올라가면 바뀌지만 USD 스키마는 안 바뀐다.

설정을 **바꾸는** 툴은 `configure` 모듈의 `set_render_settings` 다. 그것도 쓴 뒤
이 모듈의 읽기 경로로 결과를 다시 확인한다.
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
"""델리게이트 목록은 한 세션 안에서 바뀌지 않는다. husk 기동이 2초쯤 걸린다."""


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
            # 로케일 기본 코덱(한국어 Windows 는 cp949)으로 읽으면 디코딩에서 깨진다.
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
    # husk 는 목록을 stderr 로 낸다(실측 확인). 둘 다 훑는다.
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
