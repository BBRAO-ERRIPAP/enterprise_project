"""
logger.py — Structured Logging
================================
JSON-formatted logs with per-request context injection via ContextVar.
Every log record includes timestamp, level, logger name, request_id,
tenant_id, and any extra fields passed by the caller.
"""

import json
import logging
import sys
import time
import traceback
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Optional

# Per-request context (set by middleware on each incoming request)
_request_id: ContextVar[str] = ContextVar("request_id", default="-")
_tenant_id: ContextVar[str] = ContextVar("tenant_id", default="-")
_user_id: ContextVar[str] = ContextVar("user_id", default="-")

# Reserved LogRecord attribute names — never pass these as extra keys
_RESERVED = frozenset({
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "message", "asctime", "taskName",
})


def set_request_context(
    request_id: str,
    tenant_id: str = "-",
    user_id: str = "-",
) -> None:
    """Inject per-request identifiers into log context."""
    _request_id.set(request_id)
    _tenant_id.set(tenant_id)
    _user_id.set(user_id)


def _safe_extra(**kwargs: Any) -> dict:
    """Prefix any reserved key with 'x_' to avoid LogRecord conflicts."""
    return {
        (f"x_{k}" if k in _RESERVED else k): v
        for k, v in kwargs.items()
    }


class JsonFormatter(logging.Formatter):
    """Emit each log record as a single-line JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": _request_id.get(),
            "tenant_id": _tenant_id.get(),
            "user_id": _user_id.get(),
            "module": record.module,
            "line": record.lineno,
        }
        # Merge caller-supplied extra fields
        for key, val in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_") and key not in payload:
                payload[key] = val
        if record.exc_info:
            payload["exception"] = traceback.format_exception(*record.exc_info)
        return json.dumps(payload, default=str)


class TextFormatter(logging.Formatter):
    """Human-readable formatter for local development."""
    def __init__(self):
        super().__init__(
            fmt="[{asctime}] {levelname:<8} {name}: {message}",
            style="{",
            datefmt="%H:%M:%S",
        )


def get_logger(name: str) -> logging.Logger:
    """
    Return a configured logger for *name*.

    Format is controlled by the LOG_FORMAT setting (json | text).
    """
    from src.core.config import settings

    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter() if settings.LOG_FORMAT == "json" else TextFormatter()
    )
    logger.addHandler(handler)
    logger.propagate = False
    return logger


class TimedOperation:
    """
    Context manager that logs the duration of a named block.

    Usage::

        with TimedOperation(logger, "db_query", table="products"):
            rows = db.execute(...)
    """

    def __init__(self, log: logging.Logger, operation: str, **tags: Any) -> None:
        self._log = log
        self._op = operation
        self._tags = _safe_extra(**tags)
        self._start = 0.0

    def __enter__(self) -> "TimedOperation":
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type, *_) -> None:
        elapsed_ms = round((time.perf_counter() - self._start) * 1000, 2)
        self._log.info(
            "operation_complete",
            extra={
                "operation": self._op,
                "duration_ms": elapsed_ms,
                "status": "error" if exc_type else "ok",
                **self._tags,
            },
        )
