"""Logging setup.

File logs are written as JSONL. One line is one JSON object, read with JsonlLogViewer.
    https://github.com/JuyeongYi/JsonlLogViewer

All logging is turned on with `ENABLE_HOUDINI_MCP_LOG`. The server package JSON (`packages/houdini_mcp.json`)
declares its `env` as 1, so it is normally on. The value is read **once at import time** and
kept in the `ENABLED` constant. The adapter looks at this constant and either wraps the tool with a logging wrapper (on) or
returns the original function as is (off), so when off, tool calls pay no logging cost at all.
There is no turning it on or off at runtime - restart Houdini to change it.

Logger names are used as a hierarchy.

    houdini_mcp                          root
    houdini_mcp.server                   server
    houdini_mcp.tools.<tool pack package name>    per tool pack

The hierarchy name becomes the `category` field of the JSONL as is. There is no need to split files per pack, since
the viewer can filter by category, so only one log file is made.

JSONL schema (fields the viewer requires):
    timestamp  ISO 8601
    level      error | warn | info | debug
    msg        message
    category   where the log came from. "server", "adapter", "tools.<pack name>"

Structured fields passed with `fields()` are appended as they are. For tool calls, adapter and
observe leave the following fields - scripts/tool_stats.py aggregates them.
    event       call | done | failed | rejected
    tool        tool name
    args        argument names (values are not kept). In call/done/failed these are the ones after the SDK filled in
                defaults during schema validation, so they include arguments that were not sent.
                The names the model actually sent are exact only in rejected (the middleware sees them before validation)
    elapsed_ms  in done/failed, elapsed time including the wait for the main thread
    error       in failed, the exception class name
    reason      in rejected, schema (arguments do not match the schema) | unknown (unregistered tool)
    missing     in rejected, names of arguments the schema required but are missing

Environment variables:
    ENABLE_HOUDINI_MCP_LOG  1 to log. If unset or 0, nothing is recorded.
    HOUDINI_MCP_LOG_DIR     log directory. Default is $HOUDINI_USER_PREF_DIR/log.
    HOUDINI_MCP_LOG_LEVEL   default INFO.
    HOUDINI_MCP_LOG_CONSOLE 1 to also write to the Houdini console. Off by default -
                            a Houdini console window pops up on every tool call and gets in the way.
    HOUDINI_MCP_LOG_VALUES  1 to also record argument values (`values`, first 200 chars of each) in call events.
                            Off by default - scene paths and code end up in the log. Turn it on to see
                            in the stats what failed and why (wrong parameter names, etc.).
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
"""`ENABLE_HOUDINI_MCP_LOG` at import time. The adapter, server and configure all look only at this."""

VALUES_ENV = "HOUDINI_MCP_LOG_VALUES"
LOG_VALUES: bool = env_flag(VALUES_ENV)
"""`HOUDINI_MCP_LOG_VALUES` at import time. When on, the adapter truncates argument values and records them."""

LOG_FILENAME = "houdini_mcp.jsonl"

CONSOLE_FORMAT = "%(asctime)s %(levelname)-5s [%(shortname)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Each call leaves two lines, call/done (about 500 bytes). 1,000 calls a day is 0.5 MB, so
# 10 MB x 5 keeps a little over three months. Enough is kept to compute stats.
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5

FIELDS_ATTR = "hmcp"
"""Attribute name that carries structured fields on a LogRecord. Does not collide with LogRecord's default attributes."""

# Python log level -> level the viewer knows. The rest are lowered to lowercase.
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
"""Loggers of the libraries the server pulls in.

These attach their own handlers to stdout. Left as is, the Houdini console window keeps popping up and
gets in the way of work, so the handlers are removed and output goes only to our file. No information is lost.
"""

_configured = False
_log_path: Path | None = None


def fields(**values: Any) -> dict[str, Any]:
    """Use this to pass structured fields via `extra=`.

        logger.info("call %s", name, extra=fields(event="call", tool=name))

    They are carried in one JSONL line as is. Values must be JSON-serializable.
    """
    return {FIELDS_ATTR: values}


def _category(name: str) -> str:
    """The logger name with the 'houdini_mcp.' prefix stripped."""
    if name == ROOT_NAME:
        return ROOT_NAME
    if name.startswith(f"{ROOT_NAME}."):
        return name[len(ROOT_NAME) + 1 :]
    return name


class _ShortNameFilter(logging.Filter):
    """Attach a short name for use in the console format."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.shortname = _category(record.name)
        return True


class JsonlFormatter(logging.Formatter):
    """Build the one-line JSON that JsonlLogViewer reads."""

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
            # Required viewer fields must not be overwritten.
            doc.update({k: v for k, v in extra.items() if k not in doc})
        if record.exc_info:
            doc["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            doc["stack"] = self.formatStack(record.stack_info)
        # ensure_ascii=False keeps non-ASCII text such as Korean as is. default=str keeps one line
        # from vanishing entirely when values like Path get mixed in.
        return json.dumps(doc, ensure_ascii=False, default=str)


def _default_log_dir() -> Path | None:
    """Use $HOUDINI_USER_PREF_DIR/log as the default location.

    Outside Houdini (unit tests, etc.) there is no hou, so file logging is turned off.
    """
    try:
        import hou

        pref = hou.text.expandString("$HOUDINI_USER_PREF_DIR")
    except Exception:  # noqa: BLE001 - hou is missing or not initialized yet
        return None
    if not pref:
        return None
    return Path(pref) / "log"


def _reset(root: logging.Logger) -> None:
    # A Houdini session can be configured again without a restart. Prevent duplicate output.
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def configure(force: bool = False) -> Path | None:
    """Set up logging once. Returns the log file path (None if there is no file logging).

    Made idempotent so that it does not matter whether the tool pack's pythonrc.py or
    the server's uiready.py calls it first.
    """
    global _configured, _log_path
    if _configured and not force:
        return _log_path

    root = logging.getLogger(ROOT_NAME)
    # Do not propagate to the root logger. If Houdini or another library attaches a stdout
    # handler to the root, our logs leak to the console too.
    root.propagate = False
    _reset(root)
    _log_path = None

    if not ENABLED:
        # Logs from outside tools, such as the server startup message, come here too. Raise the level above
        # CRITICAL so records are not even created, and block no-handler logger warnings with a NullHandler.
        root.setLevel(logging.CRITICAL + 1)
        root.addHandler(logging.NullHandler())
        quiet_third_party()
        _configured = True
        return None

    level_name = os.environ.get("HOUDINI_MCP_LOG_LEVEL", "INFO").upper()
    root.setLevel(getattr(logging, level_name, logging.INFO))

    if env_flag("HOUDINI_MCP_LOG_CONSOLE"):
        # The console is read by people, so output plain text rather than JSONL.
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
            print(f"[houdini_mcp] failed to create the log file: {log_dir} ({exc})")

    quiet_third_party()

    _configured = True
    return _log_path


def quiet_third_party() -> None:
    """Remove third-party loggers' console output and send it to our file.

    Even when logging is off the console must stay quiet, so the removal is done regardless.
    uvicorn reconfigures its own logging when it starts the server, so it may need to be
    called once more after the server has started.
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
    """The `houdini_mcp.<name>` logger."""
    configure()
    return logging.getLogger(f"{ROOT_NAME}.{name}")


def get_tool_logger(package: str) -> logging.Logger:
    """A logger for one tool pack.

    Logs are gathered in one unified file, and the JSONL `category` becomes "tools.<pack name>", so
    they can be filtered per pack in the viewer.
    """
    configure()
    return logging.getLogger(f"{TOOLS_PREFIX}.{package}")
