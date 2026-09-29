"""Minimal example showing how to write a tool pack.

새 팩을 만들 때 이 팩을 복사해서 시작하면 된다. 필요한 파일은 넷뿐이다.

    packages/houdini_mcp_<도메인>.json                     패키지 정의
    houdini_mcp_<도메인>/python3.13libs/pythonrc.py        등록 진입점
    houdini_mcp_<도메인>/python3.13libs/houdini_mcp_<도메인>/__init__.py
    houdini_mcp_<도메인>/python3.13libs/houdini_mcp_<도메인>/<모듈>.py   <- 이 파일

툴을 만드는 규칙:

1. `@tool()` 을 붙인다. 이름은 함수 이름이다. docstring 은 모델에게 그대로 간다.
   첫 문단은 한 줄 요약(README 표에 쓰인다), 그 뒤 본문은 언제 쓰고 무엇을 주의할지,
   `Args:` 절은 인자마다 설명 - 이것이 MCP 입력 스키마의 인자 description 이 된다.
   Args 절은 툴 description 에서는 빠진다(같은 글이 두 번 가지 않게).
2. 타입 힌트를 단다. MCP 입력 스키마가 시그니처에서 만들어진다. 값이 정해진 집합이면
   `typing.Literal[...]` 로 적는다 - 스키마에 enum 으로 나가 모델이 고를 수 있다.
3. 씬을 바꾸는 툴은 `@undoable("English label")` 을 `@tool()` 아래에 붙인다.
   노드를 만드는 툴은 `comment` 를 기본값 없는 인자로 받는다.
4. `hou` 를 건드리는 툴은 affinity 를 건드리지 않는다. 기본값 "main" 이면
   서버가 알아서 Houdini 메인 스레드로 넘겨 준다.
5. 다른 툴 팩을 import 하지 않는다. 필요한 헬퍼는 팩 안에 복사해 둔다.

실패는 예외를 던지면 된다. 메시지는 모델에게 그대로 가므로 무엇을 고치면 되는지까지
적는다. 어느 팩에서 났는지와 함께 자동으로 로그에 남는다.

팩과 툴 목록을 돌려주는 툴은 여기 두지 않는다 - 코어의 get_entries / describe_tool 이
준다. 팩은 엔트리로 등록되고 load_package 때 툴이 올라간다(houdini_mcp.pack).
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool, undoable

NoteColor = Literal["yellow", "blue", "green", "red"]

_COLORS: dict[str, tuple[float, float, float]] = {
    "yellow": (1.0, 0.969, 0.522),
    "blue": (0.6, 0.8, 1.0),
    "green": (0.6, 0.9, 0.6),
    "red": (1.0, 0.6, 0.6),
}


@tool()
@undoable("Add sticky note")
def add_sticky_note(parent: str, text: str, color: NoteColor = "yellow") -> dict[str, Any]:
    """Add a sticky note to a network (example tool of the example pack).

    Shows the shape of a scene-changing tool: `@undoable` makes one call one undo step,
    and a fixed choice set as Literal goes out as an enum in the schema. The note text
    is stored in the scene, so write it in English.

    Args:
        parent: Path of the network to put the note in, e.g. /obj/geo1.
        text: Note text (English).
        color: Note color: yellow, blue, green or red.
    """
    import hou

    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No node at {parent}. Check the network path (e.g. /obj).")
    if color not in _COLORS:
        raise ValueError(f"color must be one of {', '.join(_COLORS)}: {color!r}")
    note = network.createStickyNote()
    note.setText(text)
    note.setColor(hou.Color(_COLORS[color]))
    return {"parent": network.path(), "note": note.name(), "text": text, "color": color}
