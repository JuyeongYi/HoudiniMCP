"""Houdini 프로세스 안에서 MCP 서버를 띄운다.

Houdini 의 stdin/stdout 은 이미 Houdini 가 쓰고 있으므로 stdio 트랜스포트는
쓸 수 없다. streamable-http 로 로컬 포트를 연다.

서버는 별도 스레드의 asyncio 루프에서 돈다. 따라서 툴 함수는 워커 스레드에서
호출되고, `hou` 를 만지는 툴은 adapter 가 메인 스레드로 넘긴다.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import threading
from typing import Any

from .adapter import ToolSync
from .observe import ToolCallObserver
from .logs import ENABLED as LOGGING_ENABLED, get_logger, quiet_third_party
from .registry import get_registry

_log = get_logger("server")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 22926
"""int("HOU", 36) - 알파벳을 36진수로 읽은 값이다.

기억하기 쉽고, 흔히 쓰이는 대역(8000/9000번대)을 피해 충돌 가능성이 낮다.
"""
DEFAULT_PATH = "/mcp"

SERVER_NAME = "houdini-mcp"
SERVER_VERSION = "0.1.0"

INSTRUCTIONS = """SideFX Houdini 세션 안에서 도는 툴 모음이다. 툴은 사용자가 보고 있는 그 씬을 직접 바꾼다.

발견 — 이름을 추측하지 말고 조회한다.
- 노드 타입: list_node_types(category, pattern) -> node_type_info(type) 로 파라미터 이름·메뉴 토큰을 먼저 본다.
  만든 뒤에는 parm_info / list_parms 로 확인한다. 어트리뷰트는 list_attributes, VEX 함수는 vex_function_info.
- 어떤 팩과 툴이 로드됐는지, 로드에 실패한 모듈이 있는지는 list_packs, 툴 하나의 전체 설명과 인자는
  describe_tool. 기대한 툴이 없으면 그 팩이 설치되지 않았거나 로드에 실패한 것이다.

씬 변경 규칙.
- 씬을 바꾸는 툴은 호출 하나가 Undo 하나다(Undo 히스토리에 "MCP: " 로 보인다). 사용자는 Ctrl+Z 한 번으로 되돌릴 수 있다.
  단, 디스크에 쓴 파일과 씬 저장은 Undo 로 되돌아가지 않는다.
- 노드를 만들 때는 comment 로 왜 있는지 적고, 이름은 역할이 드러나게 짓는다(box1, geo2 금지).
- Houdini 로 들어가는 문자열(노드 이름, comment, 파라미터 문자열 값)은 영어로 쓴다.

실행 시간.
- 툴은 Houdini 메인 스레드에서 돌고, 응답을 120초까지 기다린다. 그보다 오래 걸릴 쿡·렌더·시뮬레이션은
  씬을 저장한 뒤 백그라운드로 돌리고(run_rop(background=True)), job_status 로 진행을 본다.
- ROP 은 frame_range 를 주고 1~2 프레임으로 먼저 시험한다. 긴 범위를 포그라운드로 돌리지 않는다.

출력.
- 캐시·렌더·익스포트처럼 파일을 남기는 일은 ROP 을 쓰는 전용 툴(run_rop 과 각 팩의 export/cache 툴)로 한다.
- run_python 같은 스크립트 실행 툴은 전용 툴로 안 되는 일에만 쓰는 최후 수단이다. 캐시·렌더·익스포트에 쓰지 않는다.
"""
"""서버 instructions. 플러그인(스킬)이 없는 클라이언트도 받는 유일한 공통 안내다."""

INSTRUCTION_TOOLS = (
    "list_node_types", "node_type_info", "parm_info", "list_parms", "list_attributes",
    "vex_function_info", "list_packs", "describe_tool", "run_rop", "job_status",
    "run_python",
)
"""INSTRUCTIONS 가 이름으로 부르는 툴. 다른 팩(base 등)의 것이라 이름이 바뀌면 여기도 고친다.
tests/core/test_tool_docs.py 가 이 이름들이 실제로 등록되는지 본다.
"""


def _new_standard_loop() -> asyncio.AbstractEventLoop:
    """표준 asyncio 이벤트 루프를 만든다.

    Houdini 는 asyncio 를 자체 구현(haio)으로 대체하고 HoudiniEventLoopPolicy 를
    설치한다. 그 정책은

        - new_event_loop() 가 스레드와 무관하게 항상 같은 루프를 돌려주고
        - set_event_loop() 를 무시하며
        - 그 루프는 메인 스레드에서만 동작한다(check_thread)

    따라서 asyncio.new_event_loop() 를 쓰면 백그라운드 스레드에서
    "Current thread is not the main thread" 로 죽는다. 정책을 거치지 않고 표준
    루프 클래스를 직접 인스턴스화해야 한다.

    전역 정책은 건드리지 않는다. Houdini 자신이 그 정책에 의존하고 있다.
    """
    if sys.platform == "win32":
        return asyncio.ProactorEventLoop()
    return asyncio.SelectorEventLoop()


_DISCONNECT_ERRORS = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)


def _quiet_disconnects(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    """클라이언트가 연결을 강제로 끊어 생긴 정리 단계 예외만 debug 로 내린다.

    Windows 의 ProactorEventLoop 는 상대가 RST 로 끊은 소켓을 정리할 때
    `_call_connection_lost` 에서 `shutdown()` 을 다시 부르다 WinError 10054 를 낸다.
    CPython 의 오래된 알려진 문제이고 서버 동작에는 영향이 없는데, 기본 핸들러가
    트레이스백을 stderr 로 찍어 Houdini 콘솔을 어지럽힌다. 사내 프록시·보안 장비가
    로컬 연결을 끊는 환경(NO_PROXY 에 127.0.0.1 이 빠진 경우 등)에서 자주 보인다.
    나머지 예외는 기본 핸들러에 그대로 넘긴다.
    """
    if isinstance(context.get("exception"), _DISCONNECT_ERRORS):
        _log.debug("클라이언트가 연결을 끊었습니다: %s", context.get("message", ""))
        return
    loop.default_exception_handler(context)


AUTO_ENABLE_ENV = "AUTO_ENABLE_HOUDINI_MCP"
"""Houdini 가 뜰 때 서버를 자동으로 띄울지. 0/false/no/off 면 띄우지 않고 쉘프로 켠다."""


def auto_enable() -> bool:
    """AUTO_ENABLE_HOUDINI_MCP 판정. 변수가 없으면 켠다(예전 동작)."""
    raw = os.environ.get(AUTO_ENABLE_ENV, "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def port_in_use(host: str, port: int, timeout: float = 1.0) -> bool:
    """누군가 이미 그 포트에서 듣고 있는지."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _warn(message: str) -> None:
    """로그와 Houdini 상태바 양쪽에 경고를 남긴다.

    Houdini 는 stdout 을 자체 콘솔 창에 띄워주므로 로그만으로도 보이지만, 그 창을
    계속 보고 있지는 않으므로 상태바에도 남긴다.
    """
    _log.warning(message)
    try:
        import hou

        if hou.isUIAvailable():
            hou.ui.setStatusMessage(
                f"Houdini MCP: {message}", severity=hou.severityType.Warning
            )
    except Exception:  # noqa: BLE001 - 경고를 못 띄운다고 기동을 막을 이유는 없다
        pass


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        _log.warning("%s=%r 를 정수로 읽지 못해 %d 를 씁니다.", name, raw, default)
        return default


class HoudiniMCPServer:
    """MCP 서버 하나의 수명주기를 관리한다."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        path: str | None = None,
    ) -> None:
        self.host = host or os.environ.get("HOUDINI_MCP_HOST", DEFAULT_HOST)
        self.port = port if port is not None else _env_int("HOUDINI_MCP_PORT", DEFAULT_PORT)
        self.path = path or os.environ.get("HOUDINI_MCP_PATH", DEFAULT_PATH)

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sync: ToolSync | None = None
        self._server: Any = None
        self._uvicorn: Any = None

        self.last_error: BaseException | None = None
        """서버 스레드가 죽은 원인. 로그를 뒤지지 않고 코드로 확인하려고 남긴다."""

        self.last_traceback: str = ""

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}{self.path}"

    def start(self) -> None:
        if self.is_running:
            _log.info("이미 실행 중입니다: %s", self.url)
            return

        # 포트를 이미 누가 쓰고 있으면 이 인스턴스는 서버를 띄우지 않는다(first-wins).
        # 보통 다른 Houdini 인스턴스가 먼저 떠 있는 경우다. 이 인스턴스는 MCP 로
        # 제어되지 않으며, 클라이언트의 요청은 먼저 뜬 쪽으로 간다.
        if port_in_use(self.host, self.port):
            _warn(
                f"포트 {self.host}:{self.port} 를 이미 다른 프로세스가 쓰고 있어 "
                f"이 Houdini 인스턴스에서는 MCP 서버를 실행하지 않습니다. "
                f"먼저 실행된 Houdini 가 MCP 요청을 처리합니다. "
                f"이 인스턴스를 따로 붙이려면 HOUDINI_MCP_PORT 를 다르게 주고 "
                f"다시 시작하세요."
            )
            return

        # import 는 여기서 한다. SDK 가 없을 때 모듈 import 자체가 실패하면
        # 안내 메시지를 낼 기회조차 없어진다.
        from mcp.server.mcpserver import MCPServer

        self._server = MCPServer(
            name=SERVER_NAME,
            version=SERVER_VERSION,
            instructions=INSTRUCTIONS,
        )

        # 로깅이 켜져 있으면 스키마 검증에서 거부된 호출도 통계에 잡히게 한다(observe.py).
        # middleware 는 SDK 가 provisional 로 표시한 API 라, 없으면 그 관측만 포기하고 계속 간다.
        if LOGGING_ENABLED:
            try:
                self._server.middleware.append(ToolCallObserver(get_registry()))
            except Exception:  # noqa: BLE001 - SDK 마이너 버전이 시그니처를 바꿀 수 있다
                _log.warning("MCPServer.middleware 를 쓸 수 없어 거부된 툴 호출은 기록하지 않습니다.")

        self._sync = ToolSync(self._server, get_registry())
        self._sync.start()

        self._thread = threading.Thread(
            target=self._serve, name="houdini-mcp-server", daemon=True
        )
        self._thread.start()

        count = len(get_registry())
        _log.info("서버 시작: %s (툴 %d개)", self.url, count)

    def _serve(self) -> None:
        loop = _new_standard_loop()
        loop.set_exception_handler(_quiet_disconnects)
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve_forever())
        except BaseException as exc:  # noqa: BLE001 - 조용히 죽으면 진단이 어렵다
            import traceback

            self.last_error = exc
            self.last_traceback = traceback.format_exc()
            _log.error("서버 스레드가 예외로 종료했습니다:%s%s", os.linesep, self.last_traceback)
        finally:
            self._loop = None
            loop.close()

    async def _serve_forever(self) -> None:
        """uvicorn 을 직접 띄운다.

        MCPServer.run_streamable_http_async() 를 쓰지 않는 이유는 그것이
        uvicorn.Config 에 log_config 를 넘기지 않아서다. 그러면 uvicorn 이 자기
        기본 로깅을 설치해 Houdini 콘솔 창에 로그를 쏟는다. log_config=None 으로
        그 설정 자체를 건너뛰고, 로그는 우리 파일 핸들러로 받는다.
        """
        import uvicorn

        app = self._server.streamable_http_app(
            streamable_http_path=self.path, host=self.host
        )
        config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_config=None,   # uvicorn 이 로깅을 건드리지 않게 한다
            access_log=False,
        )
        server = uvicorn.Server(config)
        self._uvicorn = server
        # 시그널 핸들러는 메인 스레드에서만 걸 수 있다. 여기는 워커 스레드다.
        server.install_signal_handlers = lambda: None

        quiet_third_party()
        await server.serve()

    def stop(self, timeout: float = 5.0) -> bool:
        """서버를 멈추고 포트가 풀릴 때까지 기다린다. 제때 멈췄으면 True.

        uvicorn 에 종료를 알려(should_exit) 열린 연결을 정리하게 한다. 태스크를 바로
        취소하면 포트가 한동안 남아 쉘프에서 끄고 바로 켤 때 "포트 사용 중" 이 된다.
        제한 시간 안에 안 끝나면 남은 태스크를 취소한다.
        """
        if self._sync is not None:
            self._sync.stop()
            self._sync = None

        loop, thread, uv = self._loop, self._thread, self._uvicorn
        if loop is not None and uv is not None:
            loop.call_soon_threadsafe(setattr, uv, "should_exit", True)
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive() and loop is not None:
                for task in asyncio.all_tasks(loop):
                    loop.call_soon_threadsafe(task.cancel)
                thread.join(timeout)
        stopped = thread is None or not thread.is_alive()

        self._thread = None
        self._uvicorn = None
        _log.info("서버를 멈췄습니다." if stopped else "서버 스레드가 제때 끝나지 않았습니다.")
        return stopped


_SERVER: HoudiniMCPServer | None = None


def get_server() -> HoudiniMCPServer:
    global _SERVER
    if _SERVER is None:
        _SERVER = HoudiniMCPServer()
    return _SERVER


def start() -> HoudiniMCPServer:
    """서버를 띄운다. uiready.py 에서 부른다."""
    server = get_server()
    server.start()
    return server


def stop() -> bool:
    """서버를 멈춘다. 떠 있지 않았거나 제때 멈췄으면 True."""
    if _SERVER is not None:
        return _SERVER.stop()
    return True
