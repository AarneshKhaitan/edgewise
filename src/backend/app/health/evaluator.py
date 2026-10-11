"""Feed-health evaluation over the versioned health policy (WAVE-03-ACCEPTANCE §4).

The state machine itself is the database function ``evaluate_feed_health`` (migration 0016): it
runs as the owning role, so the application role can request an evaluation without holding UPDATE
on the projection (path 56). This module loads the policy artefact, forms its ``policy_ref``
(``<policy_id>@<first 12 hex of sha256>``), and calls the function at the four invocation points:
cycle tick, session start, session drain and read refresh (§4.2).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg

DEFAULT_POLICY = Path(__file__).resolve().parents[4] / "config" / "wave3" / "health-policy-v1.json"
INVOCATION_POINTS = ("cycle_tick", "session_start", "session_drain", "read_refresh")


@dataclass(frozen=True)
class HealthPolicy:
    policy_id: str
    freshness_seconds: int
    health_deadline_seconds: int
    rejection_window_seconds: int
    sha256: str

    @property
    def policy_ref(self) -> str:
        return f"{self.policy_id}@{self.sha256[:12]}"


def load_health_policy(path: str | Path = DEFAULT_POLICY) -> HealthPolicy:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
    values = document["values"]
    return HealthPolicy(
        policy_id=document["policy_id"],
        freshness_seconds=int(values["freshness_seconds"]),
        health_deadline_seconds=int(values["health_deadline_seconds"]),
        rejection_window_seconds=int(values["rejection_window_seconds"]),
        sha256=hashlib.sha256(canonical).hexdigest(),
    )


def evaluate_venue(
    conn: psycopg.Connection, venue_id: int, at: datetime, policy: HealthPolicy
) -> str:
    """Evaluate one venue at ``at``; idempotent, appends an event only on a change."""
    return conn.execute(
        "SELECT evaluate_feed_health(%s, %s, %s, %s, %s, %s)",
        (
            venue_id,
            at,
            policy.freshness_seconds,
            policy.health_deadline_seconds,
            policy.rejection_window_seconds,
            policy.policy_ref,
        ),
    ).fetchone()[0]


def evaluate_all(conn: psycopg.Connection, at: datetime, policy: HealthPolicy) -> dict[str, str]:
    """Evaluate every configured venue; returns ``{venue slug: state}``."""
    return {
        slug: evaluate_venue(conn, venue_id, at, policy)
        for venue_id, slug in conn.execute("SELECT id, slug FROM venues ORDER BY slug").fetchall()
    }
