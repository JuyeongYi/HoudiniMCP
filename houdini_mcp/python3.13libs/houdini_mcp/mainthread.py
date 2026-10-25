"""Utilities for handing calls over to the Houdini main thread.

`hou` is not thread-safe. The MCP server calls tools on an asyncio loop running in a
background thread, so code that touches `hou` must always be handed over to the main
thread. `hdefereval` is the channel for that.

Of the 5 existing implementations surveyed, only the two with the most tools (dcc-mcp-houdini with 259,
fxhoudinimcp with 188) do this marshalling properly; the rest call `hou`
directly from a worker thread. The latter could blow up at any time.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Callable, TypeVar

T = TypeVar("T")

TIMEOUT_ENV = "HOUDINI_MCP_MAIN_THREAD_TIMEOUT"
FALLBACK_TIMEOUT = 120.0


def _timeout_from_env() -> float:
    raw = os.environ.get(TIMEOUT_ENV, "").strip()
    try:
        value = float(raw) if raw else FALLBACK_TIMEOUT
    except ValueError:
        return FALLBACK_TIMEOUT
    return value if value > 0 else FALLBACK_TIMEOUT


DEFAULT_TIMEOUT = _timeout_from_env()
"""Limit (seconds) for waiting on a main-thread response. HOUDINI_MCP_MAIN_THREAD_TIMEOUT, default 120.

When Houdini is busy with heavy work, the event loop runs late. Waiting forever would let the MCP
client side die first, so we cut it off here. It must be shorter than the client's tool-call timeout for
this message to reach the model. Read once at import time (the env of the package JSON is applied before that).
"""


class MainThreadTimeout(RuntimeError):
    """The main thread did not respond within the time limit."""


def is_main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


def ui_available() -> bool:
    """Whether the Houdini UI event loop is alive.

    Without a UI, as in hython/hbatch, there is no event loop for hdefereval to run on either.
    """
    try:
        import hou
    except ImportError:
        return False
    try:
        return bool(hou.isUIAvailable())
    except Exception:  # noqa: BLE001 - can fail during initialization
        return False


def run_in_main_thread(
    fn: Callable[..., T],
    *args: Any,
    timeout: float | None = DEFAULT_TIMEOUT,
    **kwargs: Any,
) -> T:
    """Run fn on the Houdini main thread and return the result.

    In the following two cases it is called in place, without marshalling:
      - Already on the main thread. Waiting on itself would deadlock, so this must be filtered out.
      - There is no UI (hython/hbatch). There is no event loop to hand it to.

    hdefereval.executeInMainThreadWithResult() does not take a timeout, so instead we hand over with
    executeDeferred() and wait here ourselves. This keeps a worker thread from hanging forever
    when Houdini is held up by a long task.

    Raises:
        MainThreadTimeout: When the main thread could not run it within the time limit.
    """
    if is_main_thread() or not ui_available():
        return fn(*args, **kwargs)

    import hdefereval

    done = threading.Event()
    result: dict[str, Any] = {}

    def call() -> None:
        try:
            result["value"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - pass it on to the caller as is
            result["error"] = exc
        finally:
            done.set()

    hdefereval.executeDeferred(call)

    if not done.wait(timeout):
        raise MainThreadTimeout(
            f"Houdini's main thread did not run {getattr(fn, '__name__', fn)!r} within "
            f"{timeout} s; it may be busy with another task. Wait and retry, or run "
            f"long cooks and renders in the background."
        )

    if "error" in result:
        raise result["error"]
    return result["value"]
