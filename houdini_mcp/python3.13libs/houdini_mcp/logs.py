"""로깅 설정.

파일 로그는 JSONL 로 남긴다. 한 줄이 JSON 하나이고, JsonlLogViewer 로 읽는다.
    https://github.com/JuyeongYi/JsonlLogViewer

로깅 전체는 `ENABLE_HOUDINI_MCP_LOG` 로 켠다. 서버 패키지 JSON(`packages/houdini_mcp.json`)
의 `env` 가 1 로 선언하므로 보통은 켜져 있다. 값은 **import 시점에 한 번** 읽어
`ENABLED` 상수에 둔다. 어댑터는 이 상수를 보고 로깅 래퍼를 씌우거나(켜짐) 원래
함수를 그대로 돌려주므로(꺼짐), 꺼져 있으면 툴 호출에 로깅 비용이 전혀 들지 않는다.
런타임에 켜고 끄는 일은 없다 - 바꾸려면 Houdini 를 다시 띄운다.

로거 이름을 계층으로 쓴다.

    houdini_mcp                          루트
    houdini_mcp.server                   서버
    houdini_mcp.tools.<툴 팩 패키지명>    툴 팩별

계층 이름은 그대로 JSONL 의 `category` 필드가 된다. 파일을 팩별로 가르지 않아도
뷰어에서 category 로 걸러 보면 되므로, 로그 파일은 하나만 만든다.

JSONL 스키마 (뷰어가 요구하는 필드):
    timestamp  ISO 8601
    level      error | warn | info | debug
    msg        메시지
    category   로그를 낸 곳. "server", "adapter", "tools.<팩이름>"

여기에 `fields()` 로 넘긴 구조화 필드가 그대로 덧붙는다. 툴 호출은 adapter 와
observe 가 다음 필드를 남긴다 - scripts/tool_stats.py 가 이것을 집계한다.
    event       call | done | failed | rejected
    tool        툴 이름
    args        인자 이름들 (값은 남기지 않는다). call/done/failed 에서는 SDK 가 스키마
                검증 때 기본값을 채운 뒤의 것이라 보내지 않은 인자도 들어 있다.
                모델이 실제로 보낸 이름은 rejected 에서만 그대로다 (미들웨어가 검증 전에 본다)
    elapsed_ms  done/failed 에서, 메인 스레드 대기까지 포함한 소요 시간
    error       failed 에서, 예외 클래스 이름
    reason      rejected 에서, schema(인자가 스키마에 안 맞음) | unknown(등록되지 않은 툴)
    missing     rejected 에서, 스키마가 요구했는데 빠진 인자 이름들

환경변수:
    ENABLE_HOUDINI_MCP_LOG  1 이면 로깅. 없거나 0 이면 아무것도 남기지 않는다.
    HOUDINI_MCP_LOG_DIR     로그 디렉토리. 기본은 $HOUDINI_USER_PREF_DIR/log.
    HOUDINI_MCP_LOG_LEVEL   기본 INFO.
    HOUDINI_MCP_LOG_CONSOLE 1 이면 Houdini 콘솔에도 낸다. 기본 꺼짐 -
                            매 툴 호출마다 Houdini 콘솔 창이 떠서 방해가 된다.
    HOUDINI_MCP_LOG_VALUES  1 이면 call 이벤트에 인자 값(`values`, 값마다 앞 200자)도 남긴다.
                            기본 꺼짐 - 씬 경로·코드가 로그에 남는다. 무엇이 왜 실패했는지
                            (틀린 파라미터 이름 등) 통계로 보려면 켠다.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .envflag import env_flag

ROOT_NAME = "houdini_mcp"
TOOLS_PREFIX = f"{ROOT_NAME}.tools"

ENABLE_ENV = "ENABLE_HOUDINI_MCP_LOG"


def _read_enabled() -> bool:
    return env_flag(ENABLE_ENV)


ENABLED: bool = _read_enabled()
"""import 시점의 `ENABLE_HOUDINI_MCP_LOG`. 어댑터·서버·configure 가 전부 이것만 본다."""

VALUES_ENV = "HOUDINI_MCP_LOG_VALUES"
LOG_VALUES: bool = env_flag(VALUES_ENV)
"""import 시점의 `HOUDINI_MCP_LOG_VALUES`. 켜져 있으면 어댑터가 인자 값을 잘라서 남긴다."""

LOG_FILENAME = "houdini_mcp.jsonl"

CONSOLE_FORMAT = "%(asctime)s %(levelname)-5s [%(shortname)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# 호출마다 call/done 두 줄(약 500 바이트)이 남는다. 하루 1,000 회면 0.5 MB 라
# 10 MB x 5 면 석 달 남짓 보관된다. 통계를 낼 만큼은 남겨 둔다.
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5

FIELDS_ATTR = "hmcp"
"""LogRecord 에 구조화 필드를 싣는 속성 이름. LogRecord 의 기본 속성과 겹치지 않는다."""

# Python 로그 레벨 -> 뷰어가 아는 레벨. 나머지는 소문자로 내린다.
_LEVEL_MAP = {
    "WARNING": "warn",
    "CRITICAL": "error",
    "FATAL": "error",
}

THIRD_PARTY_LOGGERS = (
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "mcp",
    "sse_starlette",
)
"""서버가 끌어오는 라이브러리들의 로거.

이들은 자기 핸들러를 stdout 에 붙인다. 그대로 두면 Houdini 콘솔 창이 계속 떠서
작업을 방해하므로, 핸들러를 걷어내고 우리 파일로만 보낸다. 정보는 잃지 않는다.
"""

_configured = False
_log_path: Path | None = None


def fields(**values: Any) -> dict[str, Any]:
    """구조화 필드를 `extra=` 로 넘길 때 쓴다.

        logger.info("call %s", name, extra=fields(event="call", tool=name))

    JSONL 한 줄에 그대로 실린다. 값은 JSON 으로 직렬화 가능해야 한다.
    """
    return {FIELDS_ATTR: values}


def _category(name: str) -> str:
    """로거 이름에서 'houdini_mcp.' 접두사를 뗀 것."""
    if name == ROOT_NAME:
        return ROOT_NAME
    if name.startswith(f"{ROOT_NAME}."):
        return name[len(ROOT_NAME) + 1 :]
    return name


class _ShortNameFilter(logging.Filter):
    """콘솔 포맷에서 쓸 짧은 이름을 붙인다."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.shortname = _category(record.name)
        return True


class JsonlFormatter(logging.Formatter):
    """JsonlLogViewer 가 읽는 한 줄 JSON 으로 만든다."""

    def format(self, record: logging.LogRecord) -> str:
        created = datetime.fromtimestamp(record.created, timezone.utc).astimezone()
        doc: dict[str, object] = {
            "timestamp": created.isoformat(),
            "level": _LEVEL_MAP.get(record.levelname, record.levelname.lower()),
            "msg": record.getMessage(),
            "category": _category(record.name),
        }
        extra = getattr(record, FIELDS_ATTR, None)
        if isinstance(extra, dict):
            # 뷰어 필수 필드는 덮어쓰지 못하게 한다.
            doc.update({k: v for k, v in extra.items() if k not in doc})
        if record.exc_info:
            doc["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            doc["stack"] = self.formatStack(record.stack_info)
        # ensure_ascii=False 로 한글을 그대로 남긴다. default=str 는 Path 같은
        # 값이 섞여도 한 줄이 통째로 사라지지 않게 한다.
        return json.dumps(doc, ensure_ascii=False, default=str)


def _default_log_dir() -> Path | None:
    """$HOUDINI_USER_PREF_DIR/log 를 기본 위치로 쓴다.

    Houdini 밖(단위 테스트 등)에서는 hou 가 없으므로 파일 로깅을 끈다.
    """
    try:
        import hou

        pref = hou.text.expandString("$HOUDINI_USER_PREF_DIR")
    except Exception:  # noqa: BLE001 - hou 가 없거나 초기화 전이다
        return None
    if not pref:
        return None
    return Path(pref) / "log"


def _reset(root: logging.Logger) -> None:
    # Houdini 세션이 재시작 없이 다시 설정될 수 있다. 중복 출력을 막는다.
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def configure(force: bool = False) -> Path | None:
    """로깅을 한 번 설정한다. 로그 파일 경로를 돌려준다(파일 로깅이 없으면 None).

    툴 팩의 pythonrc.py 와 서버의 uiready.py 어느 쪽이 먼저 불러도 되도록
    멱등하게 만들었다.
    """
    global _configured, _log_path
    if _configured and not force:
        return _log_path

    root = logging.getLogger(ROOT_NAME)
    # 루트 로거로 올려보내지 않는다. Houdini 나 다른 라이브러리가 루트에 stdout
    # 핸들러를 붙여 두면 우리 로그까지 콘솔에 새어 나간다.
    root.propagate = False
    _reset(root)
    _log_path = None

    if not ENABLED:
        # 서버 기동 메시지 같은 툴 밖의 로그도 여기로 온다. 레벨을 CRITICAL 위로
        # 올려 레코드가 만들어지지도 않게 하고, 핸들러 없는 로거 경고는 NullHandler 로 막는다.
        root.setLevel(logging.CRITICAL + 1)
        root.addHandler(logging.NullHandler())
        quiet_third_party()
        _configured = True
        return None

    level_name = os.environ.get("HOUDINI_MCP_LOG_LEVEL", "INFO").upper()
    root.setLevel(getattr(logging, level_name, logging.INFO))

    if env_flag("HOUDINI_MCP_LOG_CONSOLE"):
        # 콘솔은 사람이 읽으므로 JSONL 이 아니라 평문으로 낸다.
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter(CONSOLE_FORMAT, DATE_FORMAT))
        console.addFilter(_ShortNameFilter())
        root.addHandler(console)

    raw_dir = os.environ.get("HOUDINI_MCP_LOG_DIR")
    log_dir = Path(raw_dir) if raw_dir else _default_log_dir()

    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            path = log_dir / LOG_FILENAME
            handler = logging.handlers.RotatingFileHandler(
                path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
            )
            handler.setFormatter(JsonlFormatter())
            root.addHandler(handler)
            _log_path = path
        except OSError as exc:
            print(f"[houdini_mcp] 로그 파일을 만들지 못했습니다: {log_dir} ({exc})")

    quiet_third_party()

    _configured = True
    return _log_path


def quiet_third_party() -> None:
    """서드파티 로거의 콘솔 출력을 걷어내고 우리 파일로 보낸다.

    로깅이 꺼져 있어도 콘솔은 조용해야 하므로 걷어내는 것은 그대로 한다.
    uvicorn 은 서버를 띄우면서 자기 로깅을 다시 설정하므로, 서버 기동 뒤에도 한 번
    더 불러야 할 수 있다.
    """
    file_handlers = [
        h for h in logging.getLogger(ROOT_NAME).handlers
        if isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    for name in THIRD_PARTY_LOGGERS:
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        logger.propagate = False
        for handler in file_handlers:
            logger.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    """`houdini_mcp.<name>` 로거."""
    configure()
    return logging.getLogger(f"{ROOT_NAME}.{name}")


def get_tool_logger(package: str) -> logging.Logger:
    """툴 팩 하나를 위한 로거.

    로그는 통합 파일 하나에 모이고, JSONL 의 `category` 가 "tools.<팩이름>" 이 되어
    뷰어에서 팩별로 걸러 볼 수 있다.
    """
    configure()
    return logging.getLogger(f"{TOOLS_PREFIX}.{package}")
