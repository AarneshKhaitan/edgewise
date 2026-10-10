"""Bounded retry classification for raw capture; scheduling is owned by the session worker."""

from __future__ import annotations

RETRYABLE_OUTCOMES = frozenset({"timeout", "rate_limited", "http_error"})


def should_retry(
    *,
    outcome: str,
    error_class: str | None,
    retry_number: int,
    max_retries: int,
) -> bool:
    """Retry only transient transport failures and never exceed the configured bound."""
    if retry_number < 0 or max_retries < 0:
        raise ValueError("retry counts cannot be negative")
    if retry_number >= max_retries or outcome not in RETRYABLE_OUTCOMES:
        return False
    if outcome == "http_error":
        return error_class == "http_5xx"
    return outcome in {"timeout", "rate_limited"}
