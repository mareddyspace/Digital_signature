"""Server-Timing: every API response says how long the server spent on it and on the database.

    Server-Timing: app;dur=182.4, db;dur=96.1;desc="14 queries"

Browsers show it in the Network panel (Timing tab), so slow requests can be split into network time (the
distance to the server) and server time, and database work can be told apart from everything else. Nothing
about the request or its data is recorded.
"""
from __future__ import annotations

import time
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine

_current: ContextVar[dict | None] = ContextVar("signguard_timing", default=None)


def start() -> dict:
    stats = {"queries": 0, "db": 0.0, "start": time.perf_counter()}
    _current.set(stats)
    return stats


def header(stats: dict) -> str:
    total = (time.perf_counter() - stats["start"]) * 1000
    return f'app;dur={total:.1f}, db;dur={stats["db"] * 1000:.1f};desc="{stats["queries"]} queries"'


def install(engine: Engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        conn.info.setdefault("sg_t", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        stack = conn.info.get("sg_t")
        began = stack.pop() if stack else time.perf_counter()
        stats = _current.get()
        if stats is not None:  # contextvars follow the request into FastAPI's worker thread
            stats["queries"] += 1
            stats["db"] += time.perf_counter() - began
