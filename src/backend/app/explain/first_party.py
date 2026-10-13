"""First-party market-data evidence (record revision 2.13, decisions 3 and 4).

Deterministic facts read from stored quotes only — no web, news or tool call exists. For the
episode's latest discrepancy at or before the cutoff, each compared venue quote yields two items:

* quote age — the quote's age at the market observation (`observed_at`, revision 2.14) against the
  versioned live-policy freshness reference
  (70 s, `config/wave4/live-policy-v2.json`), whose reference the item carries;
* liquidity context — bid/ask availability, spread, displayed depth, and a one-sided or empty
  book. These are observed facts, **not proof of a liquidity cause**; no numeric spread or depth
  threshold is applied (a future one needs its own approved policy and version).

An item is available at the discrepancy's detection time, so it can never post-date a cutoff the
discrepancy itself precedes. Bodies are canonical JSON, so the same quote always yields the same
item, and a replay reuses it.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import psycopg

from app.explain.evidence import EvidenceCandidate

SOURCE_ID = "edgewise-first-party-market-data"
# Part of every source_ref: an item built by an earlier method is never silently reused (2.14).
EVIDENCE_METHOD = "observed-age-v2"
FIRST_PARTY_SOURCES = frozenset({SOURCE_ID})
# The approved live policy (revision 2.13 row 9). v1 (threshold 0.05) is kept as history.
POLICY_PATH = Path(__file__).resolve().parents[4] / "config" / "wave4" / "live-policy-v2.json"
LIQUIDITY_NOTE = "liquidity context: observed facts, not proof of a liquidity cause"


def live_policy(path: Path = POLICY_PATH) -> tuple[str, Decimal]:
    """(policy reference, freshness seconds) from the versioned live policy, never a new value."""
    policy = json.loads(path.read_text(encoding="utf-8"))
    ref = f"{policy['policy_id']}-v{policy['policy_version']}"
    return ref, Decimal(str(policy["values"]["freshness_seconds"]))


def _text(value) -> str | None:
    return None if value is None else str(value)


def _book_state(bid, ask) -> str:
    if bid is None and ask is None:
        return "empty"
    return "two_sided" if bid is not None and ask is not None else "one_sided"


def _body(facts: dict) -> bytes:
    return json.dumps(facts, sort_keys=True, separators=(",", ":")).encode("utf-8")


class FirstPartyEvidenceSource:
    """Reads `discrepancy_quotes` → `outcome_quotes` → `venue_observations` for one episode."""

    def __init__(self, conn: psycopg.Connection, *, policy_path: Path = POLICY_PATH):
        self.conn = conn
        self.policy_ref, self.freshness_seconds = live_policy(policy_path)

    def candidates(self, *, episode_id: int, cutoff: datetime) -> Sequence[EvidenceCandidate]:
        row = self.conn.execute(
            "SELECT id, detected_at, observed_at FROM discrepancies WHERE episode_id = %s "
            "AND detected_at <= %s "
            "ORDER BY detected_at DESC, id DESC LIMIT 1",
            (episode_id, cutoff),
        ).fetchone()
        if row is None:
            return []  # nothing observed by the cutoff: insufficient evidence, so `unresolved`
        discrepancy, detected_at, observed_at = row
        quotes = self.conn.execute(
            "SELECT dq.venue_id, v.slug, dq.implied_probability, dq.provider_ts, dq.received_ts, "
            "vo.bid, vo.ask, vo.depth FROM discrepancy_quotes dq "
            "JOIN venues v ON v.id = dq.venue_id "
            "JOIN outcome_quotes oq ON oq.market_snapshot_id = dq.market_snapshot_id "
            "AND oq.canonical_outcome_id = dq.canonical_outcome_id "
            "JOIN venue_observations vo ON vo.id = oq.venue_observation_id "
            "WHERE dq.discrepancy_id = %s ORDER BY dq.venue_id",
            (discrepancy,),
        ).fetchall()
        items = []
        for venue_id, slug, probability, provider_ts, received_ts, bid, ask, depth in quotes:
            quoted_at = provider_ts or received_ts
            age = Decimal(str((observed_at - quoted_at).total_seconds()))
            base = f"{EVIDENCE_METHOD}:discrepancy:{discrepancy}:venue:{venue_id}"
            items.append(
                EvidenceCandidate(
                    source_id=SOURCE_ID,
                    source_ref=f"{base}:quote-age",
                    title=f"{slug} quote age at observation",
                    body=_body(
                        {
                            "kind": "quote_age",
                            "venue": slug,
                            "implied_probability": _text(probability),
                            "quoted_at": quoted_at.isoformat(),
                            "timestamp_basis": "provider" if provider_ts else "received",
                            "observed_at": observed_at.isoformat(),
                            "detected_at": detected_at.isoformat(),
                            "age_seconds": _text(age),
                            "freshness_seconds": _text(self.freshness_seconds),
                            "beyond_freshness": age > self.freshness_seconds,
                            "policy_ref": self.policy_ref,
                        }
                    ),
                    published_at=None,
                    first_observed_at=detected_at,
                )
            )
            items.append(
                EvidenceCandidate(
                    source_id=SOURCE_ID,
                    source_ref=f"{base}:liquidity-context",
                    title=f"{slug} order book at the compared quote",
                    body=_body(
                        {
                            "kind": "liquidity_context",
                            "venue": slug,
                            "bid": _text(bid),
                            "ask": _text(ask),
                            "bid_available": bid is not None,
                            "ask_available": ask is not None,
                            "spread": _text(ask - bid)
                            if bid is not None and ask is not None
                            else None,
                            "displayed_depth": _text(depth),
                            "book_state": _book_state(bid, ask),
                            "note": LIQUIDITY_NOTE,
                        }
                    ),
                    published_at=None,
                    first_observed_at=detected_at,
                )
            )
        return items
