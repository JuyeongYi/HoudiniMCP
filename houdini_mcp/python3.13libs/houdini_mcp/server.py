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
import weakref
from typing import Any

from .adapter import ToolSync
from .envflag import env_flag, invalid_messages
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

INSTRUCTIONS = """Tools that run inside a live SideFX Houdini session. They change the very scene the user is looking at.

Packages - load only what the task needs.
- The always-loaded base package covers scene/node inspection, node creation and wiring, parameters,
  errors, geometry statistics, the viewport, ROPs and scripting. Domain tools (sop, dop, lop, mat,
  render, rig, chop, hda, io, cop, top, vex, groom ...) live in packages that are not loaded yet.
- get_entries lists every package with its tools, even unloaded ones. Pick the package whose tools fit
  the task and call load_package(key). Only a few can be loaded at once; unload_package frees a slot.
- describe_tool shows a tool's full description and argument schema.

Discovery - look names up instead of guessing.
- Node types: list_node_types(category, query) -> node_type_info(type) for parameter names and menu
  tokens before creating a node. After creating, parm_info / list_parms. Attributes: list_attributes.
  VEX functions: vex_function_info (vex package).

Changing the scene.
- Each scene-changing call is one undo step (shown as "MCP: " in the undo history); the user can undo
  it with a single Ctrl+Z. Files written to disk and scene saves are not undone.
- Give every new node a comment saying why it exists, and a name that shows its role (not box1, geo2).
- Strings that go into Houdini (node names, comments, string parameter values) are written in English.
- Creating a SOP does not move the display flag unless you pass display=True.
- Three or more connected nodes: build them with one create_network call (atomic, dry_run to
  validate first). Several nodes' parameters or several wires: set_parms(batch=...) and
  connect_nodes(connections=...). Took a wrong step: undo takes back your last tool call exactly.
- Measuring something no tool reports (distances, motion between frames, counts of a condition):
  measure_geometry runs VEX on a copy of the geometry and returns statistics; prefer it to
  run_python loops.

Run time.
- Tools run on Houdini's main thread and are waited on for up to {timeout} seconds. Cooks, renders and
  simulations that take longer: save the scene, run them in the background (run_rop(background=True))
  and follow them with job_status.
- Give ROPs a frame_range and try one or two frames first. Never run a long range in the foreground.

Output.
- Caches, renders and exports go through the dedicated ROP-based tools (run_rop and each package's
  export/cache tools).
- run_python is a last resort for what no tool covers. Never use it for caching, rendering or export.

When a tool lets you down.
- If a tool fails in a way its message does not explain, returns something wrong, its description
  misled you, or you had to work around a missing tool (run_python, manual steps), call report_issue
  once for that problem, then carry on. Not for problems in the user's scene.
"""
"""서버 instructions 의 틀. 플러그인(스킬)이 없는 클라이언트도 받는 유일한 공통 안내다.

`{timeout}` 은 build_instructions 가 실제 메인 스레드 한도로 채운다. tests/core/test_tool_docs.py
가 이 상수를 AST 로 읽으므로 문자열 리터럴로 둔다.
"""

EXTRA_INSTRUCTIONS_ENV = "HOUDINI_MCP_EXTRA_INSTRUCTIONS"
EXTRA_INSTRUCTIONS_LIMIT = 8000
"""추가 지침 파일에서 싣는 최대 글자 수. 매 연결마다 모델 컨텍스트에 들어가므로 상한을 둔다."""


def build_instructions() -> str:
    """서버가 클라이언트에 보낼 instructions.

    - `{timeout}` 을 HOUDINI_MCP_MAIN_THREAD_TIMEOUT 의 실제 값으로 채운다.
    - 읽기 전용 세션이면 그 사실을 첫머리에 알린다.
    - HOUDINI_MCP_EXTRA_INSTRUCTIONS 가 가리키는 파일(UTF-8)을 뒤에 붙인다. 스튜디오·프로젝트
      규칙(이름 규칙, 캐시 경로 등)을 포크 없이 넣는 자리다. 파일이 없으면 경고만 남긴다.
    """
    from . import policy
    from .mainthread import DEFAULT_TIMEOUT

    timeout = int(DEFAULT_TIMEOUT) if float(DEFAULT_TIMEOUT).is_integer() else DEFAULT_TIMEOUT
    text = INSTRUCTIONS.replace("{timeout}", str(timeout))
    if policy.read_only():
        text = (
            "This session is READ-ONLY: tools that change the scene or write files are not "
            "available. Inspect, measure and capture only.\n\n" + text
        )
    raw = os.environ.get(EXTRA_INSTRUCTIONS_ENV, "").strip()
    if raw:
        from pathlib import Path

        path = Path(raw)
        try:
            extra = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            _warn(f"{EXTRA_INSTRUCTIONS_ENV}: could not read {path} ({exc}).")
            extra = ""
        if len(extra) > EXTRA_INSTRUCTIONS_LIMIT:
            _log.warning(
                "%s 파일이 %d 자를 넘어 앞부분만 싣습니다: %s", EXTRA_INSTRUCTIONS_ENV,
                EXTRA_INSTRUCTIONS_LIMIT, path,
            )
            extra = extra[:EXTRA_INSTRUCTIONS_LIMIT]
        if extra:
            text = f"{text.rstrip()}\n\nStudio and project notes.\n{extra}\n"
    return text

INSTRUCTION_TOOLS = (
    "list_node_types", "node_type_info", "parm_info", "list_parms", "list_attributes",
    "vex_function_info", "get_entries", "load_package", "unload_package", "describe_tool",
    "run_rop", "job_status",
    "create_network", "undo", "set_parms", "connect_nodes", "measure_geometry",
    "run_python", "report_issue",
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


class ListChangedNotifier:
    """툴 목록이 바뀌면 연결된 클라이언트에 알린다(notifications/tools/list_changed).

    load_package / unload_package 나 핫 리로드로 레지스트리가 바뀌면 ToolSync 가 서버의
    툴을 고친 뒤 changed() 를 부른다. 클라이언트는 이 알림을 받아 tools/list 를 다시 읽는다.

    - 2025 세대 프로토콜: 세션에 직접 보낸다. 미들웨어로 요청을 보낸 세션을 기억해 둔다
      (툴 시그니처에 SDK Context 를 넣지 않기 위해서다 - 팩 등록 단계는 SDK 없이 돈다).
    - 2026-07-28 세대: 세션으로 보내면 SDK 가 버린다. 서버의 구독 버스에 ToolsListChanged 를
      발행하면 subscriptions/listen 스트림으로 간다.

    팩 하나를 올리면 등록이 여러 번 일어나도 레지스트리 batch 가 한 번으로 묶고, 여기서도
    짧게 모아 한 번만 보낸다.
    """

    def __init__(self) -> None:
        self._sessions: weakref.WeakSet[Any] = weakref.WeakSet()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: Any = None
        self._pending = False

    def bind(self, loop: asyncio.AbstractEventLoop, server: Any) -> None:
        self._loop = loop
        self._server = server

    async def __call__(self, ctx: Any, call_next: Any) -> Any:
        """MCPServer.middleware. 요청을 보낸 세션을 기억한다."""
        session = getattr(ctx, "session", None)
        if session is not None:
            try:
                self._sessions.add(session)
            except TypeError:
                pass  # 약한 참조를 못 거는 세션은 알림에서 빠진다
        return await call_next(ctx)

    def changed(self) -> None:
        """레지스트리가 바뀌었다. 아무 스레드에서나 부를 수 있다."""
        loop = self._loop
        if loop is None or self._pending or loop.is_closed():
            return
        self._pending = True
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._flush()))

    async def _flush(self) -> None:
        await asyncio.sleep(0.05)
        self._pending = False
        sent = 0
        for session in list(self._sessions):
            try:
                await session.send_tool_list_changed()
                sent += 1
            except Exception:  # noqa: BLE001 - 닫힌 세션이면 빼고 넘어간다
                self._sessions.discard(session)
        try:
            from mcp.server.subscriptions import ToolsListChanged

            bus = getattr(self._server, "_subscriptions", None)
            if bus is not None:
                await bus.publish(ToolsListChanged())
        except Exception:  # noqa: BLE001 - SDK 마이너 버전이 구독 버스를 바꿀 수 있다
            _log.debug("구독 버스에 ToolsListChanged 를 내지 못했습니다.", exc_info=True)
        _log.info("툴 목록 변경 알림: 세션 %d개", sent)


def _advertise_tool_list_changes(server: Any) -> None:
    """초기화 응답의 capabilities 에 tools.listChanged=true 를 싣는다.

    MCPServer 는 lowlevel Server.get_capabilities 를 옵션 없이 불러 2025 세대에서 이 값을
    false 로 둔다. false 면 클라이언트는 목록 변경 알림을 기대하지 않는다.
    """
    from mcp.server.lowlevel.server import NotificationOptions

    lowlevel = server._lowlevel_server
    original = lowlevel.get_capabilities

    def get_capabilities(notification_options: Any = None, *args: Any, **kwargs: Any) -> Any:
        options = notification_options or NotificationOptions(tools_changed=True)
        return original(options, *args, **kwargs)

    lowlevel.get_capabilities = get_capabilities


AUTO_ENABLE_ENV = "AUTO_ENABLE_HOUDINI_MCP"
"""Houdini 가 뜰 때 서버를 자동으로 띄울지. 0 이면 띄우지 않고 쉘프로 켠다."""


def auto_enable() -> bool:
    """AUTO_ENABLE_HOUDINI_MCP 판정. 변수가 없으면 켠다(예전 동작)."""
    return env_flag(AUTO_ENABLE_ENV, default=True)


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
        self._notifier = ListChangedNotifier()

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
        # 0/1 이 아닌 켬/끔 값은 읽을 때 알릴 수 없었다(로깅이 그 뒤에 설정된다) - 여기서 낸다.
        for message in invalid_messages():
            _warn(message)

        # 포트를 이미 누가 쓰고 있으면 이 인스턴스는 서버를 띄우지 않는다(first-wins).
        # 보통 다른 Houdini 인스턴스가 먼저 떠 있는 경우다. 이 인스턴스는 MCP 로
        # 제어되지 않으며, 클라이언트의 요청은 먼저 뜬 쪽으로 간다.
        if port_in_use(self.host, self.port):
            _warn(
                f"Port {self.host}:{self.port} is already in use by another process, "
                f"so this Houdini instance does not run the MCP server. "
                f"The Houdini that started first handles MCP requests. "
                f"To attach this instance separately, set a different "
                f"HOUDINI_MCP_PORT and restart."
            )
            return

        # import 는 여기서 한다. SDK 가 없을 때 모듈 import 자체가 실패하면
        # 안내 메시지를 낼 기회조차 없어진다.
        from mcp.server.mcpserver import MCPServer

        self._server = MCPServer(
            name=SERVER_NAME,
            version=SERVER_VERSION,
            instructions=build_instructions(),
        )

        # 툴 목록 변경 알림: 능력을 선언하고, 세션을 기억하는 미들웨어를 끼운다.
        try:
            _advertise_tool_list_changes(self._server)
            self._server.middleware.append(self._notifier)
        except Exception:  # noqa: BLE001 - SDK 마이너 버전 차이. 알림만 못 보낸다
            _log.warning("툴 목록 변경 알림을 켜지 못했습니다. load_package 뒤에는 재연결해야 목록이 바뀝니다.")

        # 로깅이 켜져 있으면 스키마 검증에서 거부된 호출도 통계에 잡히게 한다(observe.py).
        # middleware 는 SDK 가 provisional 로 표시한 API 라, 없으면 그 관측만 포기하고 계속 간다.
        if LOGGING_ENABLED:
            try:
                self._server.middleware.append(ToolCallObserver(get_registry()))
            except Exception:  # noqa: BLE001 - SDK 마이너 버전이 시그니처를 바꿀 수 있다
                _log.warning("MCPServer.middleware 를 쓸 수 없어 거부된 툴 호출은 기록하지 않습니다.")

        self._sync = ToolSync(self._server, get_registry(), on_change=self._notifier.changed)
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
        self._notifier.bind(loop, self._server)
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
