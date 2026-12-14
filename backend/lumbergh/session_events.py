"""Push session state changes to an outside hub (loom) instead of making it poll.

With ``LUMBERGH_LOOM_WEBHOOK_URL`` set, every idle-monitor sweep compares each session's
``idleState`` / ``needsAnswer`` / ``unseen`` / ``alive`` with what was last delivered, and
POSTs the sessions that changed. Each one goes out as the full row ``GET /api/sessions``
lists, so a receiver handles a push and a poll the same way. A session that is gone
altogether goes out as ``{"name", "alive": false, "removed": true}``.

The first sweep after the backend starts has nothing delivered to compare against, so it
sends every session: a receiver gets a full snapshot whenever Lumbergh restarts.

The key travels exactly as the overseer webhook's does (``LUMBERGH_LOOM_WEBHOOK_KEY``, as
a bearer token unless ``LUMBERGH_LOOM_WEBHOOK_HEADER`` names another header).
``LUMBERGH_MACHINE_NAME`` names this machine in every body; it defaults to the hostname.

A rejected or failed POST leaves the last-delivered state as it was and holds further
POSTs off for ``RETRY_AFTER_SECONDS``, after which the sweep sends everything that changed
in the meantime. The receiver is expected to keep polling as its backstop.
"""

import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from lumbergh.overseer_webhook import auth_headers

logger = logging.getLogger(__name__)

URL_ENV = "LUMBERGH_LOOM_WEBHOOK_URL"
KEY_ENV = "LUMBERGH_LOOM_WEBHOOK_KEY"
HEADER_ENV = "LUMBERGH_LOOM_WEBHOOK_HEADER"
MACHINE_ENV = "LUMBERGH_MACHINE_NAME"
TIMEOUT_SECONDS = 5.0
RETRY_AFTER_SECONDS = 60.0
WATCHED = ("idleState", "needsAnswer", "unseen", "alive")


def url() -> str:
    return os.environ.get(URL_ENV, "").strip()


def configured() -> bool:
    return bool(url())


def machine() -> str:
    return os.environ.get(MACHINE_ENV, "").strip() or socket.gethostname()


def _signature(row: dict) -> tuple:
    return tuple(row.get(field) for field in WATCHED)


class SessionEvents:
    def __init__(
        self,
        send: Callable[..., httpx.Response] = httpx.post,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._send = send
        self._clock = clock
        self._delivered: dict[str, tuple] = {}
        self._retry_at = 0.0

    def sweep(self, rows: list[dict]) -> bool:
        """POST the sessions that changed since the last delivery. True when one was sent."""
        if not configured() or self._clock() < self._retry_at:
            return False
        current = {row["name"]: _signature(row) for row in rows}
        changed = [row for row in rows if self._delivered.get(row["name"]) != current[row["name"]]]
        removed = [
            {"name": name, "alive": False, "removed": True}
            for name in self._delivered
            if name not in current
        ]
        if not changed and not removed:
            return False
        failure = self._post(changed + removed)
        if failure is None:
            self._delivered = current
            return True
        logger.warning(
            "session event webhook failed (%s); holding off %ds", failure, RETRY_AFTER_SECONDS
        )
        self._retry_at = self._clock() + RETRY_AFTER_SECONDS
        return False

    def _post(self, sessions: list[dict]) -> str | None:
        body = {
            "source": "lumbergh",
            "kind": "session_state",
            "machine": machine(),
            "sessions": sessions,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        headers = auth_headers(KEY_ENV, HEADER_ENV)
        try:
            resp = self._send(url(), json=body, headers=headers, timeout=TIMEOUT_SECONDS)
        except httpx.HTTPError as e:
            return type(e).__name__
        return f"HTTP {resp.status_code}" if resp.status_code >= 400 else None


events = SessionEvents()
# One worker, and a sweep is skipped while the last one is still out: a slow receiver
# must neither hold up the idle monitor nor queue a backlog of stale snapshots.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-events")
_inflight: Future | None = None
_lock = threading.Lock()


def _deliver() -> None:
    from lumbergh.routers.sessions import session_rows

    events.sweep(session_rows())


def kick() -> None:
    """Start a sweep in the background unless one is already running. Never blocks."""
    global _inflight
    if not configured():
        return
    with _lock:
        if _inflight is not None and not _inflight.done():
            return
        _inflight = _pool.submit(_deliver)
        _inflight.add_done_callback(_log_failure)


def _log_failure(future: Future) -> None:
    if future.exception() is not None:
        logger.warning("session event sweep failed", exc_info=future.exception())
