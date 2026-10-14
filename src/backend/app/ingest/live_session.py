"""One explicitly bounded Wave 2 real session: capture → seal → derivation → detector → evidence.

Development-only and opt-in (`--execute`). Capture uses only the approved mapping's instruments;
the sealed session is derived in batch with transform v2 and mapping v1, then the detector
consumes every snapshot in durable order under the versioned live policy. The evidence report
holds counts, timings and decisions only — never provider response bodies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import psycopg

from app.core.config import Settings, load_settings
from app.detector.episodes import finalize_scope
from app.detector.worker import DetectorConfig, consume_batch
from app.explain.orchestration import LiveJobRefs
from app.explain.worker import detector_explain_refs
from app.health.evaluator import DEFAULT_POLICY as DEFAULT_HEALTH_POLICY
from app.ingest.capture import digest_request
from app.ingest.controlled_mapping import load_controlled_mapping
from app.ingest.derivation import (
    derive_enumerated_market,
    parse_retained_response,
    record_response_enumeration,
)
from app.ingest.live_policy import canonical_sha256
from app.ingest.live_runtime import run_live_session
from app.ingest.normalise import PROBABILITY_TRANSFORM_VERSION
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterContext, RawResponse
from app.ingest.providers import KalshiAdapter, PolymarketAdapter

MAX_SESSION_MINUTES = 5
PARSER_VERSION = 1
SCOPE_KEY = "wave2-live-fomc"
DEMO_SCOPE_KEY = "wave2-demo-world"  # a demo episode never joins a live one
REPO_ROOT = Path(__file__).resolve().parents[4]
GATE_REFERENCES = {
    "G1": "docs/testing/G1-EVIDENCE-FOMC-2026-10.md",
    "B1": "docs/quality/DECISIONS.md#wave-2-live-decisions",
    "B11": "docs/quality/DECISIONS.md#wave-2-live-decisions",
    "B13": "docs/quality/DECISIONS.md#wave-2-live-decisions",
}


def _adapters(mapping) -> dict[str, tuple[Any, AdapterContext]]:
    return {
        "polymarket": (
            PolymarketAdapter(),
            AdapterContext("", "", instruments=mapping.instruments("polymarket")),
        ),
        "kalshi": (
            KalshiAdapter(),
            AdapterContext("", "", instruments=mapping.instruments("kalshi")),
        ),
    }


def capture_config(
    policy: dict[str, Any], mapping_path: str, session_id: int, minutes: int
) -> dict:
    cadence = policy["values"]["poll_cadence_seconds"]
    cycles = minutes * 60 // cadence + 1
    # one Polymarket batch, then one Kalshi book per mapped ticker
    per_cycle = 1 + len(load_controlled_mapping(mapping_path).instruments("kalshi"))
    return {
        "live_enabled": True,
        "active_session_id": session_id,
        "mapping_artefact": mapping_path,
        "health_policy_artefact": str(DEFAULT_HEALTH_POLICY),
        "max_attempts_per_session": cycles * per_cycle * 2,  # room for one retry per request
        "max_retries_per_request": 1,
        "gate_references": GATE_REFERENCES,
        "venues": [
            {
                "provider_slug": slug,
                "venue_slug": slug,
                "cadence_seconds": cadence,
                "retry_backoff_seconds": 5,
            }
            for slug in ("polymarket", "kalshi")
        ],
    }


def plan_session(
    database_url: str, minutes: int, *, lead_seconds: int = 5, origin: str = "live"
) -> int:
    if not 1 <= minutes <= MAX_SESSION_MINUTES:
        raise ValueError(f"session length must be 1..{MAX_SESSION_MINUTES} minutes")
    start = datetime.now(UTC) + timedelta(seconds=lead_seconds)
    with psycopg.connect(database_url) as conn, conn.transaction():
        return conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end, origin) "
            "VALUES ('planned', %s, %s, %s) RETURNING id",
            (start, start + timedelta(minutes=minutes), origin),
        ).fetchone()[0]


def derive_sealed_session(
    database_url: str, store: PayloadStore, *, session_id: int, mapping, mapping_version: int
) -> int:
    """Batch-derive every retained response of a sealed session from its exact stored bytes."""
    adapters = _adapters(mapping)
    plans: dict[bytes, tuple[str, Any, Any]] = {}
    for slug, (adapter, context) in adapters.items():
        for request in adapter.request_plan(context):
            digest = digest_request(
                request.method,
                request.url,
                headers=request.headers,
                params=request.params,
                body=request.body,
            )
            plans[digest] = (slug, adapter, request)
    with psycopg.connect(database_url, autocommit=True) as conn:
        derivation_id = conn.execute(
            "INSERT INTO session_derivations "
            "(session_id, derivation_version, mode, mapping_version, transform_version, state, started_at) "
            "VALUES (%s, 1, 'batch', %s, %s, 'building', now()) RETURNING id",
            (session_id, mapping_version, PROBABILITY_TRANSFORM_VERSION),
        ).fetchone()[0]
        responses = conn.execute(
            "SELECT r.id, r.venue_id, r.received_at, r.payload_ref, r.content_encoding, a.request_digest "
            "FROM poll_responses r JOIN poll_attempts a ON a.id = r.attempt_id "
            "WHERE r.session_id = %s ORDER BY r.id",
            (session_id,),
        ).fetchall()
        for response_id, venue_id, received_at, payload_ref, encoding, request_digest in responses:
            planned = plans.get(bytes(request_digest))
            if planned is None:
                raise LookupError(f"response {response_id} does not match an approved request plan")
            _, adapter, request = planned
            raw = RawResponse(200, received_at, request.url, {}, store.read(payload_ref), encoding)
            parsed = parse_retained_response(adapter, request, raw)
            record_response_enumeration(
                conn,
                derivation_id=derivation_id,
                session_id=session_id,
                response_id=response_id,
                venue_id=venue_id,
                parser_version=PARSER_VERSION,
                parsed=parsed,
                processed_at=datetime.now(UTC),
            )
            for market in parsed.markets:
                derive_enumerated_market(
                    conn,
                    derivation_id=derivation_id,
                    session_id=session_id,
                    response_id=response_id,
                    venue_id=venue_id,
                    market=market,
                    mapping_version=mapping_version,
                    transform_version=PROBABILITY_TRANSFORM_VERSION,
                    received_at=received_at,
                    processed_at=datetime.now(UTC),
                )
        conn.execute(
            "UPDATE session_derivations SET state='complete', settled_at=now() WHERE id=%s",
            (derivation_id,),
        )
    return derivation_id


def detector_config(
    policy: dict[str, Any],
    derivation_id: int,
    explain: LiveJobRefs | None = None,
    *,
    scope_key: str = SCOPE_KEY,
) -> DetectorConfig:
    """`explain` queues one explanation job per new live episode revision (revision 2.13)."""
    values = policy["values"]
    return DetectorConfig(
        scope_key=scope_key,
        derivation_id=derivation_id,
        threshold=Decimal(values["detector_threshold"]),
        threshold_ref=policy["threshold_ref"],
        freshness_seconds=Decimal(values["freshness_seconds"]),
        alignment_seconds=Decimal(values["alignment_seconds"]),
        explain=explain,
    )


def run_detector(database_url: str, config: DetectorConfig) -> dict[str, Any]:
    total, last = 0, None
    while True:
        result = consume_batch(database_url, config)
        total += result["claimed"]
        last = result
        if result["claimed"] == 0:
            return {"scope_id": last["scope_id"], "claimed": total, "last_seq": last["last_seq"]}


def policy_provenance(path: Path, raw: bytes, policy: dict, *, root: Path = REPO_ROOT) -> dict:
    """The report's record of the policy the session actually ran under: its repository-relative
    path, the SHA-256 of the exact bytes read, and that file's threshold reference and values.
    A policy outside the repository is not a versioned artefact and is refused."""
    try:
        relative = path.resolve().relative_to(root.resolve())
    except ValueError:
        raise ValueError("the policy must be a versioned file inside the repository") from None
    return {
        "path": relative.as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "threshold_ref": policy["threshold_ref"],
        "values": policy["values"],
    }


def session_venues(
    conn: psycopg.Connection, *, session_id: int, derivation_id: int, deadline
) -> dict[str, Any]:
    """Every venue that took part in THIS session -- any attempt, answered or not -- and no other.
    A participating venue whose attempts failed or never got a result is reported, honestly."""

    def grouped(sql: str, *params) -> dict[str, Any]:
        return {str(k): v for k, v in conn.execute(sql, params).fetchall()}

    venues = {}
    for venue_id, slug in conn.execute(
        "SELECT v.id, v.slug FROM venues v WHERE EXISTS (SELECT 1 FROM poll_attempts a "
        "WHERE a.session_id = %s AND a.venue_id = v.id) ORDER BY v.slug",
        (session_id,),
    ).fetchall():
        received = [
            r[0]
            for r in conn.execute(
                "SELECT received_at FROM poll_responses WHERE session_id=%s AND venue_id=%s ORDER BY received_at",
                (session_id, venue_id),
            ).fetchall()
        ]
        gaps = [(b - a).total_seconds() for a, b in pairwise(received)]
        attempts, unanswered = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM poll_attempt_results r "
            "WHERE r.attempt_id = a.id)) FROM poll_attempts a WHERE a.session_id=%s AND a.venue_id=%s",
            (session_id, venue_id),
        ).fetchone()
        venues[slug] = {
            "attempts": attempts,
            "attempts_without_result": unanswered,
            "attempt_outcomes": grouped(
                "SELECT r.outcome, count(*) FROM poll_attempts a JOIN poll_attempt_results r "
                "ON r.attempt_id=a.id WHERE a.session_id=%s AND a.venue_id=%s GROUP BY 1",
                session_id,
                venue_id,
            ),
            "responses": len(received),
            "max_gap_between_responses_seconds": max(gaps, default=None),
            "health": "healthy" if received and max(gaps, default=0) <= deadline else "degraded",
            "snapshots": conn.execute(
                "SELECT count(*) FROM market_snapshots WHERE derivation_id=%s AND venue_id=%s",
                (derivation_id, venue_id),
            ).fetchone()[0],
        }
    return venues


def summarise(
    database_url: str, *, session_id: int, derivation_id: int, scope_id: int, policy
) -> dict:
    deadline = policy["values"]["health_deadline_seconds"]
    with psycopg.connect(database_url) as conn:
        session = conn.execute(
            "SELECT state, drain_outcome, planned_start, planned_end, opened_at, sealed_at "
            "FROM collection_sessions WHERE id=%s",
            (session_id,),
        ).fetchone()

        def grouped(sql: str, *params) -> dict[str, Any]:
            return {str(k): v for k, v in conn.execute(sql, params).fetchall()}

        venues = session_venues(
            conn, session_id=session_id, derivation_id=derivation_id, deadline=deadline
        )
        report = {
            "session": {
                "id": session_id,
                "state": session[0],
                "drain_outcome": session[1],
                "planned_start": session[2].isoformat(),
                "planned_end": session[3].isoformat(),
                "opened_at": session[4].isoformat() if session[4] else None,
                "sealed_at": session[5].isoformat() if session[5] else None,
            },
            "venues": venues,
            "derivation": {
                "id": derivation_id,
                "state": conn.execute(
                    "SELECT state FROM session_derivations WHERE id=%s", (derivation_id,)
                ).fetchone()[0],
                "mapping_version": 1,
                "transform_version": PROBABILITY_TRANSFORM_VERSION,
                "response_status": grouped(
                    "SELECT coalesce(exclusion_reason, status), count(*) FROM response_derivations "
                    "WHERE derivation_id=%s GROUP BY 1",
                    derivation_id,
                ),
                "market_status": grouped(
                    "SELECT coalesce(exclusion_reason, status), count(*) FROM market_derivations "
                    "WHERE derivation_id=%s GROUP BY 1",
                    derivation_id,
                ),
                "derived_quotes": conn.execute(
                    "SELECT count(*) FROM derived_quotes dq JOIN market_snapshots ms ON ms.id=dq.market_snapshot_id "
                    "WHERE ms.derivation_id=%s",
                    (derivation_id,),
                ).fetchone()[0],
            },
            "detector": {
                "scope_id": scope_id,
                "scope_key": SCOPE_KEY,
                "threshold_ref": policy["threshold_ref"],
                "screening_label": "experimental",
                "decisions": grouped(
                    "SELECT decision, count(*) FROM detector_inputs WHERE scope_id=%s GROUP BY 1",
                    scope_id,
                ),
                "decision_reasons": grouped(
                    "SELECT coalesce(decision_reason, decision), count(*) FROM detector_inputs "
                    "WHERE scope_id=%s GROUP BY 1",
                    scope_id,
                ),
                "processing_order_contiguous": conn.execute(
                    "SELECT count(*) = coalesce(max(seq), 0) AND coalesce(min(seq), 1) = 1 "
                    "FROM detector_inputs WHERE scope_id=%s",
                    (scope_id,),
                ).fetchone()[0],
                "checkpoint_last_seq": conn.execute(
                    "SELECT last_seq FROM detector_checkpoints WHERE scope_id=%s", (scope_id,)
                ).fetchone()[0],
                "discrepancies": [
                    {
                        "id": r[0],
                        "event": r[1],
                        "outcome": r[2],
                        "statistic": str(r[3]),
                        "screening_label": r[4],
                        "threshold_ref": r[5],
                    }
                    for r in conn.execute(
                        "SELECT d.id, e.slug, co.slug, d.statistic, d.screening_label, d.threshold_ref "
                        "FROM discrepancies d JOIN events e ON e.id=d.event_id "
                        "JOIN canonical_outcomes co ON co.id=d.canonical_outcome_id "
                        "WHERE d.scope_id=%s ORDER BY d.seq",
                        (scope_id,),
                    ).fetchall()
                ],
            },
        }
    return report


def wave3_summary(database_url: str, *, scope_id: int) -> dict[str, Any]:
    """Episodes, finalization and persisted feed health for the session (Wave 3)."""
    with psycopg.connect(database_url) as conn:
        episodes = [
            {
                "event": event,
                "outcome": outcome,
                "state": state,
                "opened_seq": opened,
                "closed_seq": closed,
                "close_reason": reason,
                "revisions": revisions,
                "discrepancies": discrepancies,
            }
            for event, outcome, state, opened, closed, reason, revisions, discrepancies in conn.execute(
                "SELECT e2.slug, co.slug, e.state, e.opened_seq, e.closed_seq, e.close_reason, "
                "(SELECT count(*) FROM episode_revisions r WHERE r.episode_id=e.id), "
                "(SELECT count(*) FROM discrepancies d WHERE d.episode_id=e.id) "
                "FROM episodes e JOIN events e2 ON e2.id=e.event_id "
                "JOIN canonical_outcomes co ON co.id=e.canonical_outcome_id "
                "WHERE e.scope_id=%s ORDER BY e.opened_seq",
                (scope_id,),
            ).fetchall()
        ]
        finalization = conn.execute(
            "SELECT last_seq_at_finalize, episodes_closed FROM detector_scope_finalizations "
            "WHERE scope_id=%s",
            (scope_id,),
        ).fetchone()
        health = {
            slug: {
                "state": state,
                "rejection_rate": None if rate is None else str(rate),
                "markets_parsed_in_window": parsed,
                "policy_ref": ref,
                "events": [
                    f"{old or 'none'} -> {new} ({reason})"
                    for old, new, reason in conn.execute(
                        "SELECT from_state, to_state, reason FROM feed_health_events "
                        "WHERE venue_id=%s ORDER BY id",
                        (venue_id,),
                    ).fetchall()
                ],
            }
            for venue_id, slug, state, rate, parsed, ref in conn.execute(
                "SELECT v.id, v.slug, s.state, s.rejection_rate, s.markets_parsed_in_window, "
                "s.policy_ref FROM venues v LEFT JOIN feed_health_state s ON s.venue_id=v.id "
                "ORDER BY v.slug"
            ).fetchall()
        }
    return {
        "episodes": episodes,
        "finalization": None
        if finalization is None
        else {"last_seq": finalization[0], "episodes_closed": finalization[1]},
        "feed_health": health,
    }


class PolicyRefused(ValueError):
    """The policy or mapping is not the approved pair: refused before any session is planned."""


def run_bounded_session(
    settings: Settings,
    *,
    policy_path: Path,
    mapping_path: str,
    minutes: int,
    origin: str = "live",
    transport: Any = None,
    on_planned: Callable[[int], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Plan, capture, seal, derive, detect and finalize one bounded session, and summarise it.

    A `demo` session (revision 2.14 row 6) runs the same path with the demo mapping and a simulating
    `transport`: it is planned with origin `demo`, never touches feed health, and detects in its own
    scope.
    """
    if origin not in ("live", "demo") or (origin == "demo") != (transport is not None):
        raise ValueError(
            "a demo session needs a simulating transport and a live one must not have one"
        )
    assert settings.database_url and settings.blob_uri
    policy_raw = policy_path.read_bytes()
    policy = json.loads(policy_raw)
    try:
        provenance = policy_provenance(policy_path, policy_raw, policy)
    except ValueError as exc:
        raise PolicyRefused(str(exc)) from None
    mapping = load_controlled_mapping(mapping_path)
    if policy["provenance"]["mapping_canonical_sha256"] != canonical_sha256(mapping.document):
        raise PolicyRefused("policy was derived for a different mapping artefact")

    session_id = plan_session(settings.database_url, minutes, origin=origin)
    if on_planned is not None:
        on_planned(session_id)
    config = capture_config(policy, mapping_path, session_id, minutes)
    if origin == "demo":
        config.pop("health_policy_artefact")  # simulated books never make a venue look healthy
    with tempfile.TemporaryDirectory() as scratch:
        config_path = Path(scratch) / "capture.json"
        config_path.write_text(json.dumps(config))
        run_live_session(
            settings, config_path=config_path, transport=transport, stop_requested=stop_requested
        )
    store = PayloadStore.from_uri(settings.blob_uri)
    derivation_id = derive_sealed_session(
        settings.database_url,
        store,
        session_id=session_id,
        mapping=mapping,
        mapping_version=mapping.mapping_version,
    )
    detected = run_detector(
        settings.database_url,
        detector_config(
            policy,
            derivation_id,
            detector_explain_refs(settings),
            scope_key=DEMO_SCOPE_KEY if origin == "demo" else SCOPE_KEY,
        ),
    )
    with psycopg.connect(settings.database_url) as conn, conn.transaction():
        # Wave 3 §3.6: the drained scope is finalized, closing residual episodes as
        # scope_finalized (processing ended), never as a resolution.
        finalize_scope(conn, scope_id=detected["scope_id"], stamp=datetime.now(UTC))
    report = {
        "report_type": "Wave 2 bounded real session (development)"
        if origin == "live"
        else "Demo session over simulated demo-market books (development)",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "screening_label": "experimental",
        "origin": origin,
        "policy": provenance,
        "mapping_version": mapping.mapping_version,
        "minutes": minutes,
        **summarise(
            settings.database_url,
            session_id=session_id,
            derivation_id=derivation_id,
            scope_id=detected["scope_id"],
            policy=policy,
        ),
        "wave3": wave3_summary(settings.database_url, scope_id=detected["scope_id"]),
        "notes": [
            "Raw provider bodies are retained only in the local content-addressed store, not in Git.",
            "Detector output is an experimental screening flag; no statistical validation is claimed.",
        ],
    }
    return {
        "report": report,
        "session_id": session_id,
        "derivation_id": derivation_id,
        "detected": detected,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One bounded Wave 2 real FOMC session")
    parser.add_argument("--wave2-live-session", action="store_true")
    parser.add_argument("--execute", action="store_true", help="confirm public provider requests")
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--minutes", type=int, default=MAX_SESSION_MINUTES)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.wave2_live_session:
        raise SystemExit("select --wave2-live-session")
    if not args.execute:
        raise SystemExit("public provider calls refused; pass --execute explicitly")
    if args.report.exists():
        raise SystemExit("report destination already exists; choose a new timestamped path")
    settings: Settings = load_settings()
    if settings.environment != "development" or not settings.database_url or not settings.blob_uri:
        raise SystemExit("live session needs development, a database URL and a blob URI")
    try:
        result = run_bounded_session(
            settings, policy_path=args.policy, mapping_path=args.mapping, minutes=args.minutes
        )
    except PolicyRefused as exc:
        raise SystemExit(str(exc)) from None  # refused before any session or public call
    report = result["report"]
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "report": str(args.report),
                "session_id": result["session_id"],
                "derivation_id": result["derivation_id"],
                **result["detected"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
