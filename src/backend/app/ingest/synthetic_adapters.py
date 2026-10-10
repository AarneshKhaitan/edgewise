"""Deterministic adapters used to exercise G1b-syn without provider access."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import ClassVar

from app.ingest.protocol import (
    AdapterContext,
    ParsedMarket,
    ParsedOutcome,
    RawResponse,
    RequestSpec,
)


class FixtureAdapterError(ValueError):
    """A retained fixture does not match the provider response shape."""


class _SyntheticAdapter:
    provider_slug: ClassVar[str]
    venue_slug: ClassVar[str]
    base: ClassVar[str]

    def request_plan(self, context: AdapterContext) -> Sequence[RequestSpec]:
        event = context.event_id or "synthetic-event"
        return (
            RequestSpec(
                f"{self.provider_slug}.discovery",
                "discovery",
                "GET",
                f"{self.base}/events",
                {"Accept-Encoding": "identity"},
                {"sport": context.sport, "competition": context.competition},
            ),
            RequestSpec(
                f"{self.provider_slug}.pagination",
                "pagination",
                "GET",
                f"{self.base}/events",
                {"Accept-Encoding": "identity"},
                {"cursor": context.cursor or "synthetic-page-2"},
            ),
            self._bulk_request(event),
            self._depth_request(event),
        )

    def parse_response(
        self, request: RequestSpec, response: RawResponse
    ) -> tuple[ParsedMarket, ...]:
        if not 200 <= response.status < 300:
            return ()
        if request.kind != "bulk_quotes":
            return ()
        try:
            document = json.loads(response.body)
            event_key = str(document["event_key"])
            markets = document["markets"]
            parsed = []
            for market in markets:
                outcomes = tuple(
                    ParsedOutcome(
                        provider_outcome_key=str(outcome["key"]),
                        name=str(outcome["name"]),
                        price=self._decimal_text(outcome["price"]),
                    )
                    for outcome in market["outcomes"]
                )
                if not outcomes:
                    raise FixtureAdapterError("a market must contain at least one outcome")
                parsed.append(
                    ParsedMarket(
                        provider_event_key=event_key,
                        provider_market_key=str(market["key"]),
                        name=str(market["name"]),
                        outcomes=outcomes,
                        provider_ts=self._timestamp(market.get("provider_ts")),
                    )
                )
            return tuple(parsed)
        except (KeyError, TypeError, json.JSONDecodeError, InvalidOperation) as exc:
            raise FixtureAdapterError("invalid synthetic bulk-quotes response") from exc

    @staticmethod
    def _decimal_text(value: object) -> str:
        try:
            decimal = Decimal(str(value))
        except InvalidOperation as exc:
            raise FixtureAdapterError("outcome price must be a decimal") from exc
        if not decimal.is_finite() or decimal <= 1:
            raise FixtureAdapterError("decimal odds must be finite and greater than 1")
        return format(decimal.normalize(), "f")

    @staticmethod
    def _timestamp(value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise FixtureAdapterError("provider timestamp must be an RFC 3339 string")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise FixtureAdapterError("invalid provider timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise FixtureAdapterError("provider timestamp must include a timezone")
        return parsed

    def _bulk_request(self, event: str) -> RequestSpec:
        raise NotImplementedError

    def _depth_request(self, event: str) -> RequestSpec:
        raise NotImplementedError


class SyntheticAlphaAdapter(_SyntheticAdapter):
    """Synthetic venue whose bulk response contains all markets for one event."""

    provider_slug = "synthetic-alpha-provider"
    venue_slug = "synthetic-alpha"
    base = "https://alpha.synthetic.invalid/v1"

    def _bulk_request(self, event: str) -> RequestSpec:
        return RequestSpec(
            "alpha.bulk-quotes",
            "bulk_quotes",
            "GET",
            f"{self.base}/odds",
            {"Accept-Encoding": "identity"},
            {"event": event, "markets": "h2h,totals"},
        )

    def _depth_request(self, event: str) -> RequestSpec:
        return RequestSpec(
            "alpha.depth",
            "depth",
            "GET",
            f"{self.base}/depth",
            {"Accept-Encoding": "identity"},
            {"event": event, "market": "h2h", "levels": "5"},
        )


class SyntheticBetaAdapter(_SyntheticAdapter):
    """Synthetic venue requiring event-scoped routes and an explicit depth level."""

    provider_slug = "synthetic-beta-provider"
    venue_slug = "synthetic-beta"
    base = "https://beta.synthetic.invalid/api"

    def _bulk_request(self, event: str) -> RequestSpec:
        return RequestSpec(
            "beta.bulk-quotes",
            "bulk_quotes",
            "GET",
            f"{self.base}/events/{event}/markets",
            {"Accept-Encoding": "identity"},
            {"include": "prices"},
        )

    def _depth_request(self, event: str) -> RequestSpec:
        return RequestSpec(
            "beta.depth",
            "depth",
            "GET",
            f"{self.base}/events/{event}/orderbook",
            {"Accept-Encoding": "identity"},
            {"market": "h2h", "depth": "10"},
        )
