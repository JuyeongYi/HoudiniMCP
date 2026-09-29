"""Find and apply node parameter presets, both shipped with Houdini and user-saved.

실무자는 프리셋에서 출발한다. 프리셋을 모르면 모델은 수십 개 파라미터 값을
기억에서 재구성해야 한다. HOM 에는 프리셋 API 가 없어 HScript `oppresetls` /
`oppresetload` 를 감싼다(실측: `oppresetls /obj/geo1/polywire1` 이
"LSystem Settings" 를 준다. 빌트인 프리셋은 `$HFS/houdini/presets/<카테고리>/<타입>.idx`
에 있고, 사용자가 저장한 것도 같은 명령으로 나온다).

MaterialX 문서 프리셋(.mtlx)은 이것이 아니다 - houdini_mcp_mat 이 다룬다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import jsonable, require


def _quote(text: str) -> str:
    """HScript 인자로 쓸 수 있게 따옴표로 감싼다."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _presets(node: hou.Node) -> list[str]:
    out, err = hou.hscript(f"oppresetls {_quote(node.path())}")
    if err and err.strip():
        raise ValueError(f"Could not read presets of {node.path()}: {err.strip()}")
    return [line.strip() for line in out.splitlines() if line.strip()]


def _changed(node: hou.Node) -> dict[str, Any]:
    return {p.name(): jsonable(p.eval()) for p in node.parms() if not p.isAtDefault()}


@tool()
def list_node_presets(path: str) -> dict[str, Any]:
    """Names of the parameter presets belonging to a node type, shipped and user-saved.

    If presets exist, apply one with `apply_node_preset` and then adjust only what you need.
    An empty list means the type has no presets (most nodes).

    These are **parameter** presets of a node type. For the MaterialX (.mtlx) material
    documents in a directory use `list_material_presets` (mat package).

    Args:
        path: Node path. Presets belong to the type, so any node of that type works.
    """
    node = require(path)
    names = _presets(node)
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "count": len(names),
        "presets": names,
    }


@tool()
@undoable("Apply node preset")
def apply_node_preset(path: str, preset: str) -> dict[str, Any]:
    """Apply a parameter preset to a node and return the parameters it changed.

    A preset overwrites many parameters at once. Check `changed` in the result and re-set
    with set_parms any value you wanted to keep. One Undo reverts it.

    Args:
        path: Node path.
        preset: Preset name exactly as list_node_presets returned it, e.g. "LSystem Settings".
    """
    node = require(path)
    available = _presets(node)
    if preset not in available:
        raise ValueError(
            f"{node.type().name()} has no preset {preset!r}. Available: "
            f"{', '.join(available) or '(none)'}"
        )
    before = _changed(node)
    out, err = hou.hscript(f"oppresetload {_quote(node.path())} {_quote(preset)}")
    if err and err.strip():
        raise ValueError(f"Could not apply preset {preset!r}: {err.strip()}")
    after = _changed(node)
    changed = {
        name: {"was": before.get(name), "now": value}
        for name, value in after.items()
        if before.get(name) != value
    }
    reverted = [name for name in before if name not in after]
    return {
        "path": node.path(),
        "preset": preset,
        "changed": changed,
        "reverted_to_default": reverted,
        "changed_count": len(changed) + len(reverted),
    }
