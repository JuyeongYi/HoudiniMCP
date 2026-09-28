"""노드 파라미터 프리셋 - 설치본·사용자 프리셋을 찾고 적용한다.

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
        raise ValueError(f"{node.path()} 의 프리셋을 읽지 못했습니다: {err.strip()}")
    return [line.strip() for line in out.splitlines() if line.strip()]


def _changed(node: hou.Node) -> dict[str, Any]:
    return {p.name(): jsonable(p.eval()) for p in node.parms() if not p.isAtDefault()}


@tool()
def list_node_presets(path: str) -> dict[str, Any]:
    """노드 타입에 딸린 파라미터 프리셋 이름들. 설치본 것과 사용자가 저장한 것 모두.

    프리셋이 있으면 `apply_node_preset` 으로 걸고, 그 위에서 필요한 것만 고친다.
    빈 목록이면 이 타입에는 프리셋이 없다(대부분의 노드가 그렇다).

    노드 타입의 **파라미터** 프리셋이다. 디렉토리의 MaterialX(.mtlx) 머티리얼 문서
    목록은 houdini_mcp_mat 의 `list_material_presets` 가 준다.

    Args:
        path: 노드 경로. 프리셋은 타입에 딸리므로 그 타입의 노드 아무거나.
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
    """노드에 파라미터 프리셋을 건다. 걸기 전후로 바뀐 파라미터를 돌려준다.

    프리셋은 파라미터 여럿을 한꺼번에 덮어쓴다. 결과의 `changed` 를 보고 지키고
    싶던 값이 덮였으면 set_parms 로 다시 건다. Undo 한 번으로 되돌릴 수 있다.

    Args:
        path: 노드 경로.
        preset: 프리셋 이름. list_node_presets 가 준 그대로. 예: "LSystem Settings"
    """
    node = require(path)
    available = _presets(node)
    if preset not in available:
        raise ValueError(
            f"{node.type().name()} 에 {preset!r} 프리셋이 없습니다. 있는 것: "
            f"{', '.join(available) or '(없음)'}"
        )
    before = _changed(node)
    out, err = hou.hscript(f"oppresetload {_quote(node.path())} {_quote(preset)}")
    if err and err.strip():
        raise ValueError(f"{preset!r} 프리셋을 걸지 못했습니다: {err.strip()}")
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
