"""@timed: logs elapsed time only. Nothing is persisted in Phase 1."""

from __future__ import annotations

import functools
import inspect
import time
from collections.abc import Callable
from typing import Any

from app.core.logging import get_logger


def timed(event: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        log = get_logger("timing")

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def awrapper(*args: Any, **kwargs: Any) -> Any:
                start = time.perf_counter()
                try:
                    return await fn(*args, **kwargs)
                finally:
                    log.info(event, duration_ms=round((time.perf_counter() - start) * 1000, 3))

            return awrapper

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                log.info(event, duration_ms=round((time.perf_counter() - start) * 1000, 3))

        return wrapper

    return decorator
