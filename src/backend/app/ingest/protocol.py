"""Provider adapter boundary shared by raw capture and repeatable parsing.

Adapters describe provider-specific request plans and parse retained response bodies. They do
not own a polling loop, schedule, credential, or network client; those concerns are supplied by
the capture worker after the relevant gates are approved.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

RequestKind = Literal["discovery", "pagination", "bulk_quotes", "depth"]


class TransportError(Exception):
    """A provider transport failure with a safe, allow-listed diagnostic category."""

    CATEGORIES = frozenset(
        {
            "dns_failure",
            "tls_certificate_failure",
            "proxy_failure",
            "connection_refused",
            "connection_timeout",
            "read_timeout",
            "write_timeout",
            "pool_timeout",
            "connect_failure",
            "transport_failure",
            "redirect_rejected",
            "endpoint_rejected",
            "credential_missing",
        }
    )

    def __init__(self, category: str):
        if category not in self.CATEGORIES:
            category = "transport_failure"
        self.category = category
        super().__init__(category)


class AdapterError(Exception):
    """A provider adapter could not construct a valid request plan."""


class EmptyOrderBook(AdapterError):
    """A well-formed order book with no resting levels and no last trade: no quote, not malformed."""


@dataclass(frozen=True)
class AdapterContext:
    """A bounded provider query; no cadence or schedule is implied by this value."""

    sport: str
    competition: str
    event_id: str | None = None
    cursor: str | None = None
    # Approved provider instruments: Polymarket (condition_id, yes_token, no_token) triples or
    # Kalshi (ticker,) singletons. Empty means the adapter's discovery/single-book plan.
    instruments: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class RequestSpec:
    request_id: str
    kind: RequestKind
    method: str
    url: str
    headers: Mapping[str, str]
    params: Mapping[str, str]
    context: Mapping[str, str] = field(default_factory=dict)
    # Exact request body bytes (read-only batch queries only); part of the request digest.
    body: bytes | None = None


@dataclass(frozen=True)
class RawResponse:
    """The retained response artefact. `body` is the exact byte sequence received."""

    status: int
    received_at: datetime
    response_url: str
    headers: Mapping[str, str]
    body: bytes
    content_encoding: str | None = None


@dataclass(frozen=True)
class ParsedOutcome:
    provider_outcome_key: str
    name: str
    price: str
    bid: str | None = None
    ask: str | None = None
    last: str | None = None
    depth: str | None = None


@dataclass(frozen=True)
class ParsedMarket:
    provider_event_key: str
    provider_market_key: str
    name: str
    outcomes: tuple[ParsedOutcome, ...]
    provider_ts: datetime | None = None
    price_format: Literal["decimal", "probability", "american"] = "decimal"
    bookmaker_key: str | None = None
    provider_market_name: str | None = None


class Adapter(Protocol):
    """A provider-specific request plan and pure parser over retained response bytes."""

    provider_slug: str
    venue_slug: str

    def request_plan(self, context: AdapterContext) -> Sequence[RequestSpec]: ...

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]: ...
