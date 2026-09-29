"""쉘프 "Houdini MCP" 의 버튼이 부르는 함수들. houdini_mcp/toolbar/houdini_mcp.shelf 참고.

AUTO_ENABLE_HOUDINI_MCP=0 으로 자동 시작을 끈 사람이 필요할 때만 서버를 켜고 끄는 창구다.
결과는 상태바와 대화상자로 알린다 - 쉘프 버튼을 누른 사람은 로그 파일을 보고 있지 않다.
Houdini UI 에 뜨는 문구라 영어로 쓴다(CLAUDE.md).

MCP 툴이 아니다(코어는 툴을 갖지 않는다). 레지스트리가 아니라 사람이 부른다.
"""

from __future__ import annotations

import hou

INSTALL_CMD = '"$HFS/bin/hython" -m pip install -r requirements.txt'
TITLE = "Houdini MCP"


def _notify(message: str, severity: hou.severityType = hou.severityType.Message) -> None:
    hou.ui.setStatusMessage(f"{TITLE}: {message}", severity=severity)


def _server_module():
    """서버 모듈. SDK 가 없거나 버전이 안 맞으면 설치 안내를 띄우고 None."""
    try:
        from houdini_mcp import server
    except ImportError as exc:
        hou.ui.displayMessage(
            "Cannot start the MCP server: install the MCP SDK (mcp 2.2 or later) "
            "into Houdini's Python.",
            details=f"{INSTALL_CMD}\n\n{exc}",
            severity=hou.severityType.Error,
            title=TITLE,
        )
        return None
    return server


def start() -> None:
    """서버를 켠다. 이미 켜져 있으면 주소만 알린다."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if instance.is_running:
        _notify(f"already running - {instance.url}")
        return
    try:
        instance.start()
    except Exception as exc:  # noqa: BLE001 - 버튼이 예외로 끝나면 사람은 원인을 못 본다
        hou.ui.displayMessage(
            "Failed to start the MCP server.",
            details=repr(exc),
            severity=hou.severityType.Error,
            title=TITLE,
        )
        return
    if instance.is_running:
        _notify(f"server started - {instance.url}")
    else:
        # 포트를 다른 Houdini 가 쓰고 있으면 start() 가 경고만 남기고 돌아온다.
        _notify(
            f"server not started - port {instance.port} is used by another process. "
            f"Restart Houdini with a different HOUDINI_MCP_PORT.",
            hou.severityType.Warning,
        )


def stop() -> None:
    """서버를 끈다."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if not instance.is_running:
        _notify("server is not running.")
        return
    if instance.stop():
        _notify("server stopped.")
    else:
        _notify("server thread did not stop in time; restart Houdini.", hou.severityType.Warning)


def toggle() -> None:
    """꺼져 있으면 켜고, 켜져 있으면 주소를 보여 주고 끌지 묻는다."""
    server = _server_module()
    if server is None:
        return
    instance = server.get_server()
    if not instance.is_running:
        start()
        return
    choice = hou.ui.displayMessage(
        f"The MCP server is running.\n{instance.url}",
        buttons=("Stop", "Close"),
        default_choice=1,
        close_choice=1,
        title=TITLE,
    )
    if choice == 0:
        stop()
