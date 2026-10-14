"""Simulated news evidence for demo episodes only (WAVE-04-ACCEPTANCE revision 2.14 row 8).

EDGEWISE has no news source: live explanations see first-party market data only, so
`information_driven` is refused for them (revision 2.13). A demo market whose simulated story is a
news-driven repricing gets one simulated headline from config/demo/world-events-demo-news-v1.json,
marked as simulated in its source id, its title and its body. It is bound only to an episode whose
capturing session was planned with origin `demo`; for any live episode this source returns nothing,
so live evidence stays first-party only. The headline is "published" when its session opened, so
it is available before every observation in that session and never after a cutoff.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import psycopg

from app.explain.evidence import EvidenceCandidate

SOURCE_ID = "edgewise-demo-simulated-news"
METHOD = "demo-news-v1"
NEWS_PATH = (
    Path(__file__).resolve().parents[4] / "config" / "demo" / "world-events-demo-news-v1.json"
)


class DemoNewsEvidenceSource:
    def __init__(self, conn: psycopg.Connection, *, path: Path = NEWS_PATH):
        self.conn = conn
        self.items = json.loads(path.read_text(encoding="utf-8"))["items"]

    def candidates(self, *, episode_id: int, cutoff: datetime) -> Sequence[EvidenceCandidate]:
        row = self.conn.execute(
            "SELECT e.slug, cs.id, cs.origin, cs.opened_at FROM episodes ep "
            "JOIN events e ON e.id = ep.event_id JOIN detector_scopes s ON s.id = ep.scope_id "
            "JOIN session_derivations sd ON sd.id = s.derivation_id "
            "JOIN collection_sessions cs ON cs.id = sd.session_id WHERE ep.id = %s",
            (episode_id,),
        ).fetchone()
        if row is None:
            return []
        slug, session, origin, opened_at = row
        story = self.items.get(slug)
        if origin != "demo" or story is None or opened_at is None or opened_at > cutoff:
            return []
        body = {"kind": "news", "simulated": True, **story}
        return [
            EvidenceCandidate(
                source_id=SOURCE_ID,
                source_ref=f"{METHOD}:event:{slug}:session:{session}",
                title=story["headline"],
                body=json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8"),
                published_at=opened_at,
                first_observed_at=opened_at,
            )
        ]


class CombinedEvidenceSource:
    """Every source's candidates for the episode, in source order."""

    def __init__(self, *sources):
        self.sources = sources

    def candidates(self, *, episode_id: int, cutoff: datetime) -> Sequence[EvidenceCandidate]:
        return [
            item
            for source in self.sources
            for item in source.candidates(episode_id=episode_id, cutoff=cutoff)
        ]
