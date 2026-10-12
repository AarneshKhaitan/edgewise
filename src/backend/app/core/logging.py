"""JSON-lines logging with correlation id propagation and deny-list redaction."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

REDACT_FRAGMENTS = (
    "key",
    "secret",
    "token",
    "password",
    "authorization",
    "credential",
    "dsn",
    "url",
)
# Short parameter names a provider uses for a signed credential. Matched EXACTLY, not as a
# substring: "sig" inside a fragment list would redact "design", and a redaction that fires on
# unrelated keys makes the digest less able to distinguish requests, not more secure.
REDACT_EXACT = ("sig", "signature", "sign", "auth", "apikey", "pwd", "pass")
REDACTED = "[redacted]"

correlation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "correlation_id", default=None
)

# Supported optional fields (OPS-01); later phases pass them without touching the logger.
OPTIONAL_FIELDS = ("run_id", "discrepancy_id", "job_id")


def redact(value: Any, key: str = "") -> Any:
    lowered = key.lower()
    if lowered in REDACT_EXACT or any(f in lowered for f in REDACT_FRAGMENTS):
        return REDACTED
    if isinstance(value, dict):
        return {k: redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, key) for v in value]
    return value


class JsonFormatter(logging.Formatter):
    def __init__(self, component: str) -> None:
        super().__init__()
        self.component = component

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC)
        line: dict[str, Any] = {
            "ts": ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "component": getattr(record, "component", self.component),
            "event": getattr(record, "event", record.getMessage()),
            "correlation_id": correlation_id.get(),
        }
        for k, v in getattr(record, "fields", {}).items():
            line[k] = redact(v, k)
        return json.dumps(line, default=str)


class EventLogger:
    def __init__(self, component: str) -> None:
        self.component = component
        self._logger = logging.getLogger(f"edgewise.{component}")

    def _log(self, level: int, event: str, **fields: Any) -> None:
        self._logger.log(
            level, event, extra={"event": event, "component": self.component, "fields": fields}
        )

    def debug(self, event: str, **fields: Any) -> None:
        self._log(logging.DEBUG, event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self._log(logging.INFO, event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._log(logging.WARNING, event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self._log(logging.ERROR, event, **fields)


def configure_logging(component: str, level: str = "INFO", stream: Any = None) -> EventLogger:
    root = logging.getLogger("edgewise")
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(component))
    root.addHandler(handler)
    root.setLevel(level.upper())
    root.propagate = False
    return EventLogger(component)


def get_logger(component: str) -> EventLogger:
    return EventLogger(component)
