"""Versioned raw-observation identity encoding from Build Plan §09."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

SEPARATOR = "\x1f"
# Wave 2 writes v2. Keep the v1 functions below byte-for-byte compatible for
# historical reproducibility.
IDENTITY_VERSION = 2
_RFC3339_FRACTION = re.compile(r"[Tt][^Zz+.-]+\.(\d+)(?:[Zz]|[+-]\d\d:\d\d)$")


def canonical_decimal(value: Decimal | str | int) -> str:
    """Render a finite decimal without exponent, plus sign, or insignificant zeroes."""
    if isinstance(value, (bool, float)):
        raise TypeError("binary floats and booleans are not canonical decimal inputs")
    try:
        number = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"invalid canonical decimal: {value!r}") from exc
    if not number.is_finite():
        raise ValueError("canonical decimal must be finite")
    if number.is_zero():
        return "0"
    rendered = format(number, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    rendered = rendered.removeprefix("+")
    if rendered.startswith("."):
        rendered = "0" + rendered
    if rendered.startswith("-."):
        rendered = "-0" + rendered[1:]
    return rendered


def canonical_timestamp(value: datetime | str | None) -> str:
    """Return an exact six-digit RFC3339 UTC timestamp, or empty when absent."""
    if value is None:
        return ""
    if isinstance(value, str):
        fraction = _RFC3339_FRACTION.search(value)
        if fraction and len(fraction.group(1)) > 6:
            raise ValueError("sub-microsecond timestamp precision is not supported")
        source = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
        try:
            value = datetime.fromisoformat(source)
        except ValueError as exc:
            raise ValueError("timestamp must be RFC3339") from exc
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    utc_value = value.astimezone(UTC)
    return utc_value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def quote_digest(
    *,
    bid: Decimal | str | int | None = None,
    ask: Decimal | str | int | None = None,
    last: Decimal | str | int | None = None,
    volume: Decimal | str | int | None = None,
    depth: Decimal | str | int | None = None,
) -> bytes | None:
    """Hash the canonical quote fields, preserving absent fields as empty components."""
    fields = (bid, ask, last, volume, depth)
    if all(value is None for value in fields):
        return None
    canonical = ["" if value is None else canonical_decimal(value) for value in fields]
    payload = SEPARATOR.join(canonical).encode("utf-8")
    return hashlib.sha256(payload).digest()


def identity_preimage(
    *,
    venue_id: int,
    provider_market_key: str,
    canonical_outcome_id: int,
    provider_ts: datetime | str | None,
    quote_hash: bytes | None,
) -> bytes:
    if isinstance(venue_id, bool) or not isinstance(venue_id, int) or venue_id <= 0:
        raise ValueError("venue_id must be a positive decimal integer")
    if (
        isinstance(canonical_outcome_id, bool)
        or not isinstance(canonical_outcome_id, int)
        or canonical_outcome_id <= 0
    ):
        raise ValueError("canonical_outcome_id must be a positive decimal integer")
    if not isinstance(provider_market_key, str):
        raise TypeError("provider_market_key must be text")
    encoded_market = quote(provider_market_key, safe="-._~", encoding="utf-8", errors="strict")
    timestamp = canonical_timestamp(provider_ts)
    if quote_hash is not None and (not isinstance(quote_hash, bytes) or len(quote_hash) != 32):
        raise ValueError("quote_hash must be a SHA-256 digest")
    digest_text = "" if quote_hash is None else quote_hash.hex()
    fields = (
        "v1",
        str(venue_id),
        encoded_market,
        str(canonical_outcome_id),
        timestamp,
        digest_text,
    )
    return SEPARATOR.join(fields).encode("utf-8")


def observation_identity(**kwargs) -> bytes:
    return hashlib.sha256(identity_preimage(**kwargs)).digest()


def identity_preimage_v2(
    *,
    venue_id: int,
    provider_market_key: str,
    canonical_outcome_id: int,
    provider_ts: datetime | str | None,
    quote_hash: bytes,
) -> bytes:
    """Build the validated Wave 2 identity preimage."""
    if isinstance(venue_id, bool) or not isinstance(venue_id, int) or venue_id <= 0:
        raise ValueError("venue_id must be a positive decimal integer")
    if (
        isinstance(canonical_outcome_id, bool)
        or not isinstance(canonical_outcome_id, int)
        or canonical_outcome_id <= 0
    ):
        raise ValueError("canonical_outcome_id must be a positive decimal integer")
    if not isinstance(provider_market_key, str):
        raise TypeError("provider_market_key must be text")
    if not isinstance(quote_hash, bytes) or len(quote_hash) != 32:
        raise ValueError("quote_hash must be a SHA-256 digest")
    encoded_market = quote(provider_market_key, safe="-._~", encoding="utf-8", errors="strict")
    fields = (
        "v2",
        str(venue_id),
        encoded_market,
        str(canonical_outcome_id),
        canonical_timestamp(provider_ts),
        quote_hash.hex(),
    )
    return SEPARATOR.join(fields).encode("utf-8")


def quote_digest_v2(
    *,
    price_format: str,
    decimal_odds: Decimal | str | int | None = None,
    bid: Decimal | str | int | None = None,
    ask: Decimal | str | int | None = None,
    last: Decimal | str | int | None = None,
    volume: Decimal | str | int | None = None,
    depth: Decimal | str | int | None = None,
) -> bytes:
    """Hash format-aware quote values without conflating distinct fields."""
    if price_format not in {"decimal", "probability", "american"}:
        raise ValueError("price_format must be a controlled enum value")
    fields = (price_format, decimal_odds, bid, ask, last, volume, depth)
    canonical = [
        value if index == 0 else ("" if value is None else canonical_decimal(value))
        for index, value in enumerate(fields)
    ]
    return hashlib.sha256(SEPARATOR.join(canonical).encode("utf-8")).digest()


def has_usable_price_v2(
    *,
    price_format: str,
    decimal_odds: Decimal | str | int | None = None,
    bid: Decimal | str | int | None = None,
    ask: Decimal | str | int | None = None,
    last: Decimal | str | int | None = None,
) -> bool:
    """Whether a row has a valid price component in its declared format."""
    if price_format not in {"decimal", "probability", "american"}:
        return False
    values = (decimal_odds, bid, ask, last)
    prices = tuple(
        None if value is None else Decimal(canonical_decimal(value)) for value in values
    )
    if price_format == "decimal":
        return any(value is not None and value > 1 for value in prices)
    if price_format == "probability":
        return any(value is not None and Decimal(0) < value < Decimal(1) for value in prices[1:])
    return any(
        value is not None
        and abs(value) >= 100
        and value == value.to_integral_value()
        for value in prices[1:]
    )


def observation_identity_v2(
    *,
    venue_id: int,
    provider_market_key: str,
    canonical_outcome_id: int,
    provider_ts: datetime | str | None,
    price_format: str,
    decimal_odds: Decimal | str | int | None = None,
    bid: Decimal | str | int | None = None,
    ask: Decimal | str | int | None = None,
    last: Decimal | str | int | None = None,
    volume: Decimal | str | int | None = None,
    depth: Decimal | str | int | None = None,
) -> bytes:
    """Return the Wave 2 identity, refusing malformed price-less observations."""
    if not has_usable_price_v2(
        price_format=price_format,
        decimal_odds=decimal_odds,
        bid=bid,
        ask=ask,
        last=last,
    ):
        raise ValueError("observation has no usable price for its price_format")
    digest = quote_digest_v2(
        price_format=price_format,
        decimal_odds=decimal_odds,
        bid=bid,
        ask=ask,
        last=last,
        volume=volume,
        depth=depth,
    )
    return hashlib.sha256(
        identity_preimage_v2(
            venue_id=venue_id,
            provider_market_key=provider_market_key,
            canonical_outcome_id=canonical_outcome_id,
            provider_ts=provider_ts,
            quote_hash=digest,
        )
    ).digest()
