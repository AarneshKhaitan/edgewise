"""Demo sessions: simulated order books for demo markets, with no network call (rev 2.14 row 6).

A demo session runs the real capture → derivation → detector path over the demo mapping
(config/demo/world-events-demo-mapping-v1.json: politics & elections, geopolitics & world events).
Its transport answers each request with an order book in the venue's own format, generated here.
In each session one politics market and one world-events market disagree across the two venues by
4-6 probability points; every other market agrees within a fraction of a point. The session is
planned with origin `demo`, so everything derived from it is served and shown as Demo. The FOMC
markets are never simulated: they stay live-only.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg

from app.ingest.controlled_mapping import ControlledMapping
from app.ingest.live_session import REPO_ROOT
from app.ingest.protocol import RawResponse, RequestSpec

DEMO_MAPPING = REPO_ROOT / "config" / "demo" / "world-events-demo-mapping-v1.json"
DEMO_POLICY = REPO_ROOT / "config" / "demo" / "world-events-demo-policy-v1.json"
GAP = (Decimal("0.042"), Decimal("0.058"))  # de-vigged, about 4.2-5.9 points
AGREE = Decimal("0.002")
SPREAD = Decimal("0.01")

# Each market's starting YES probability and its simulated story, two markets per explanation
# class (rev 2.14 row 8). `thin`: Kalshi rests little size on its bids. `lagging`: Polymarket's book
# timestamp trails by ~50 s, depth equal. `news`: both books fresh and deep, Kalshi repriced after a
# simulated headline (config/demo/world-events-demo-news-v1.json) that Polymarket has not yet priced.
PROFILES: dict[str, tuple[Decimal, str]] = {
    "demo-us-2028-president-dem": (Decimal("0.48"), "thin"),
    "demo-us-2026-house-dem": (Decimal("0.55"), "lagging"),
    "demo-uk-pm-change-2027": (Decimal("0.22"), "news"),
    "demo-ceasefire-treaty-2026": (Decimal("0.18"), "news"),
    "demo-eu-ai-act-delay-2027": (Decimal("0.62"), "thin"),
    "demo-us-iran-deal-2027": (Decimal("0.12"), "lagging"),
}


def topics(mapping: ControlledMapping) -> dict[str, list[str]]:
    by_topic: dict[str, list[str]] = {}
    for event in mapping.document["events"]:
        by_topic.setdefault(mapping.document["topics"][event["slug"]], []).append(event["slug"])
    return by_topic


def diverging_events(mapping: ControlledMapping, rotation: int) -> set[str]:
    """One market per topic disagrees, rotating so successive sessions cover every market."""
    return {slugs[rotation % len(slugs)] for slugs in topics(mapping).values()}


def seed_demo_mapping(conn: psycopg.Connection, mapping: ControlledMapping) -> None:
    """Insert the demo events and markets once (development only, as the owning role).

    Content, not structure: like migration 0014's FOMC rows, but never part of the migration
    chain, so no database gets demo markets unless an operator runs a demo session against it."""
    doc = mapping.document
    with conn.transaction():
        for event in doc["events"]:
            if conn.execute("SELECT 1 FROM events WHERE slug = %s", (event["slug"],)).fetchone():
                continue
            event_id = conn.execute(
                "INSERT INTO events (slug, description, scheduled_start, settlement_basis, "
                "created_at) VALUES (%s, %s, %s, %s, now()) RETURNING id",
                (
                    event["slug"],
                    event["description"],
                    event["scheduled_start"],
                    event["settlement_basis"],
                ),
            ).fetchone()[0]
            outcomes = {
                o["slug"]: conn.execute(
                    "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
                    "VALUES (%s, %s, %s) RETURNING id",
                    (event_id, o["slug"], o["ordinal"]),
                ).fetchone()[0]
                for o in event["canonical_outcomes"]
            }
            for market in doc["provider_markets"]:
                if market["event_slug"] != event["slug"]:
                    continue
                market_id = conn.execute(
                    "INSERT INTO provider_markets (venue_id, provider_market_key, event_id, "
                    "mapping_version, mapping_state) SELECT id, %s, %s, %s, 'mapped' "
                    "FROM venues WHERE slug = %s RETURNING id",
                    (
                        market["provider_market_key"],
                        event_id,
                        mapping.mapping_version,
                        market["venue"],
                    ),
                ).fetchone()[0]
                for row in market["outcome_map"]:
                    conn.execute(
                        "INSERT INTO venue_outcome_map (provider_market_id, provider_outcome_key, "
                        "canonical_outcome_id, event_id, mapping_version) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (
                            market_id,
                            row["provider_outcome_key"],
                            outcomes[row["canonical_outcome"]],
                            event_id,
                            mapping.mapping_version,
                        ),
                    )


def demo_rotation(database_url: str) -> int:
    """How many demo sessions exist: the next session's place in the rotation."""
    url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(url) as conn:
        return conn.execute(
            "SELECT count(*) FROM collection_sessions WHERE origin = 'demo'"
        ).fetchone()[0]


def _price(value: Decimal) -> str:
    return str(min(max(value, Decimal("0.01")), Decimal("0.98")).quantize(Decimal("0.001")))


class DemoWorldTransport:
    def __init__(
        self,
        mapping: ControlledMapping,
        *,
        rotation: int,
        seed: int | None = None,
        diverging: set[str] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        """`diverging` overrides the rotation with chosen demo markets (operator setting)."""
        self._now = now
        self._rng = random.Random(rotation if seed is None else seed)
        known = {event["slug"] for event in mapping.document["events"]}
        if diverging is not None and (not diverging or not diverging <= known):
            raise ValueError("diverging markets must be named demo markets")
        self.diverging = diverging if diverging is not None else diverging_events(mapping, rotation)
        self._yes: dict[str, Decimal] = {slug: p for slug, (p, _) in PROFILES.items()}
        self._gap: dict[str, Decimal] = {}
        self._tokens: dict[str, tuple[str, str, str]] = {}  # token -> (event, condition, side)
        self._tickers: dict[str, str] = {}
        for market in mapping.document["provider_markets"]:
            for row in market["outcome_map"]:
                if market["venue"] == "polymarket":
                    self._tokens[row["provider_outcome_key"]] = (
                        market["event_slug"],
                        market["provider_market_key"],
                        row["canonical_outcome"],
                    )
            if market["venue"] == "kalshi":
                self._tickers[market["provider_market_key"]] = market["event_slug"]
        self.calls = 0

    def _step(self, event: str) -> tuple[Decimal, Decimal]:
        """Polymarket's YES bid and the Kalshi offset for this event, moved once per Polymarket poll."""
        drift = Decimal(self._rng.randint(-4, 4)) / 1000
        self._yes[event] = min(max(self._yes[event] + drift, Decimal("0.05")), Decimal("0.90"))
        if event in self.diverging:
            low, high = (int(v * 1000) for v in GAP)
            self._gap[event] = Decimal(self._rng.randint(low, high)) / 1000
        else:
            self._gap[event] = AGREE
        return self._yes[event], self._gap[event]

    def send(self, request: RequestSpec) -> RawResponse:
        self.calls += 1
        stamp = self._now()
        if request.url.endswith("/books"):
            books, stepped = [], {}
            for item in json.loads(request.body):
                event, condition, side = self._tokens[item["token_id"]]
                if event not in stepped:
                    stepped[event] = self._step(event)
                yes, _ = stepped[event]
                bid = yes if side == "yes" else Decimal(1) - yes - SPREAD
                lag = timedelta(seconds=50 if PROFILES[event][1] == "lagging" else 2)
                books.append(
                    {
                        "market": condition,
                        "asset_id": item["token_id"],
                        "timestamp": str(int((stamp - lag).timestamp() * 1000)),
                        "bids": [{"price": _price(bid), "size": "2500"}],
                        "asks": [{"price": _price(bid + SPREAD), "size": "2500"}],
                    }
                )
            body = json.dumps(books).encode()
        else:
            ticker = request.url.split("/markets/")[1].split("/")[0]
            event = self._tickers[ticker]
            yes = self._yes[event] + self._gap.get(event, AGREE)
            size = "15" if PROFILES[event][1] == "thin" else "2500"  # otherwise depth matches
            body = json.dumps(
                {
                    "orderbook_fp": {
                        "yes_dollars": [[_price(yes), size]],
                        "no_dollars": [[_price(Decimal(1) - yes - SPREAD), size]],
                    }
                }
            ).encode()
        return RawResponse(200, stamp, request.url, {"content-type": "application/json"}, body)


def load_demo_mapping(path: Path = DEMO_MAPPING) -> ControlledMapping:
    from app.ingest.controlled_mapping import load_controlled_mapping

    return load_controlled_mapping(path)
