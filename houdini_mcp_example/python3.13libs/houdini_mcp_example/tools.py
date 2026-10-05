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
6. Houdini UI 를 띄우는 툴은 모달 창을 쓰지 않는다. `hou.ui.displayMessage` 처럼 사용자가 닫을
   때까지 기다리는 창은 메인 스레드를 막아, 그동안 오는 툴 호출이 전부 시간 초과된다.

실패는 예외를 던지면 된다. 메시지는 모델에게 그대로 가므로 무엇을 고치면 되는지까지
적는다. 어느 팩에서 났는지와 함께 자동으로 로그에 남는다.

팩과 툴 목록을 돌려주는 툴은 여기 두지 않는다 - 코어의 get_entries / describe_tool 이
준다. 팩은 엔트리로 등록되고 load_package 때 툴이 올라간다(houdini_mcp.pack).
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool

DialogKind = Literal["info", "warning"]

DIALOG_TITLE = "Houdini MCP"
"""Houdini 에 뜨는 문자열이라 영어로 둔다."""


@tool()
def hello_houdini(message: str = "Hello, Houdini!", kind: DialogKind = "info") -> dict[str, Any]:
    """Show a small dialog in Houdini (example tool of the example pack).

    Shows the shape of a tool: the docstring is what the model reads, typed arguments
    become the input schema, and a fixed choice set written as Literal goes out as an enum.
    The dialog is non-modal: the call returns at once and the window stays until the user
    closes it. A modal dialog (hou.ui.displayMessage) would block Houdini's main thread, so
    every later tool call would time out until someone clicks OK. Needs a GUI session. The
    text appears in Houdini, so write it in English.

    Args:
        message: Text shown in the dialog, in English.
        kind: Dialog icon: info or warning.
    """
    import hou

    if not message or not message.strip():
        raise ValueError('message is empty. Pass the text to show, e.g. "Hello, Houdini!".')
    if kind not in ("info", "warning"):
        raise ValueError(f"kind must be info or warning: {kind!r}")
    if not hou.isUIAvailable():
        raise ValueError(
            "hello_houdini needs a GUI Houdini session; this one has no UI (hython or batch). "
            "Run it against the MCP server started in the Houdini GUI."
        )
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:  # PySide6 이전 Houdini 는 PySide2 를 싣는다
        from PySide2 import QtCore, QtWidgets

    icons = {
        "info": QtWidgets.QMessageBox.Icon.Information,
        "warning": QtWidgets.QMessageBox.Icon.Warning,
    }
    # 메인 창을 부모로 둔다 - 파이썬 쪽 참조가 사라져도 Qt 가 창을 쥐고 있고, 닫으면 지워진다.
    dialog = QtWidgets.QMessageBox(hou.qt.mainWindow())
    dialog.setWindowTitle(DIALOG_TITLE)
    dialog.setIcon(icons[kind])
    dialog.setText(message.strip())
    dialog.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Ok)
    dialog.setWindowModality(QtCore.Qt.WindowModality.NonModal)
    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()
    return {"shown": True, "title": DIALOG_TITLE, "message": message.strip(), "kind": kind}
