"""Cursor pagination (Record 2.1).

limit defaults to 50 and is at most 200; a larger value is 422 limit_too_large, never silently
clamped (clamping tells the client something untrue about what it asked for). The cursor is
opaque base64 of the ordering key and is bound to the ordering, the filter set and the dataset
epoch that produced it: presenting it with different filters, or after the data it indexed was
replaced, is 422 invalid_cursor -- never an empty page, which would read as "no more data".
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime

from starlette.datastructures import QueryParams

from app.api.errors import invalid_cursor, limit_too_large, unknown_filter, validation_failed

DEFAULT_LIMIT = 50
MAX_LIMIT = 200

Key = tuple[str, str]  # (sort value, id): the id is the tie-breaker, so pages never repeat or skip


def parse_query(params: QueryParams, allowed: set[str]) -> dict[str, str]:
    """Reject any parameter the operation does not declare, and any repeated one."""
    seen: dict[str, str] = {}
    for name in params:
        if name not in allowed:
            raise unknown_filter(name)
        values = params.getlist(name)
        if len(values) > 1:
            raise validation_failed(f"{name} may be given only once.")
        seen[name] = values[0]
    return seen


def parse_limit(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_LIMIT
    try:
        limit = int(raw)
    except ValueError:
        raise validation_failed("limit must be an integer.") from None
    if limit < 1:
        raise validation_failed("limit must be at least 1.")
    if limit > MAX_LIMIT:
        raise limit_too_large(MAX_LIMIT)
    return limit


def normalise_timestamp(raw: str) -> str:
    """RFC 3339 -> fixed-width UTC, so string order is time order."""
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise validation_failed("Timestamps must be RFC 3339.") from None
    if parsed.tzinfo is None:
        raise validation_failed("Timestamps must carry a timezone.")
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def scope_of(ordering: str, filters: Mapping[str, object]) -> str:
    blob = json.dumps({"o": ordering, "f": dict(sorted(filters.items()))}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def encode_cursor(scope: str, epoch: str, key: Key) -> str:
    raw = json.dumps({"v": 1, "s": scope, "e": epoch, "k": list(key)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(token: str, scope: str, epoch: str) -> Key:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        body = json.loads(raw)
        key = body["k"]
        valid = (
            body["v"] == 1
            and isinstance(key, list)
            and len(key) == 2
            and all(isinstance(part, str) for part in key)
        )
    except (binascii.Error, ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise invalid_cursor() from None
    if not valid or body["s"] != scope or body["e"] != epoch:  # other filters, or stale data
        raise invalid_cursor()
    return key[0], key[1]
