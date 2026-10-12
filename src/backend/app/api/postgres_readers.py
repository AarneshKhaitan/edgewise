"""Postgres-backed read-only implementations of the session and discrepancy protocols.

Each reader matches its fixture implementation's ordering and payload shape, so configuration
swaps do not change routes (wave-exit criterion C-1). The discrepancy projection reads detector
evidence; it cannot create or update it.

psycopg runs in a worker thread: its async mode needs a selector event loop, which Windows' default
lacks, and the readiness probe already works this way.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import psycopg

from app.api.errors import ReaderUnavailable
from app.api.pagination import Key
from app.api.readers import FeedFilters, Page

ID_WIDTH = 20  # ids are bigints; zero-padding makes string order equal numeric order in cursors

SESSION_COLUMNS = (
    "id, state, planned_start, planned_end, opened_at, closed_at, sealed_at, "
    "drain_outcome, failure_reason"
)


def _ts(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _session(row: tuple) -> dict[str, Any]:
    (sid, state, planned_start, planned_end, opened, closed, sealed, drain, reason) = row
    return {
        "id": str(sid),
        "state": state,
        "planned_start": _ts(planned_start),
        "planned_end": _ts(planned_end),
        "opened_at": _ts(opened),
        "closed_at": _ts(closed),
        "sealed_at": _ts(sealed),
        "drain_outcome": drain,
        "failure_reason": reason,
    }


def _key(session: dict[str, Any]) -> Key:
    return (session["planned_start"], session["id"].zfill(ID_WIDTH))


BIGINT_MAX = 9223372036854775807


class PostgresSessionReader:
    # Sessions are durable rows ordered by a keyset, so a cursor cannot go stale the way a replaced
    # in-memory dataset can: a constant epoch is the honest value.
    epoch = "postgres-sessions-v1"

    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    def _page(self, after: Key | None, limit: int) -> Page:
        where, params = "", {"n": limit + 1}
        if after is not None:
            where = "WHERE (planned_start, id) < (%(ts)s, %(id)s)"
            try:
                params |= {"ts": datetime.fromisoformat(after[0]), "id": int(after[1])}
            except ValueError:
                raise ReaderUnavailable("bad cursor key") from None
        sql = (
            f"SELECT {SESSION_COLUMNS} FROM collection_sessions {where} "
            "ORDER BY planned_start DESC, id DESC LIMIT %(n)s"
        )
        try:
            with self._connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        sessions = [_session(r) for r in rows]
        chunk = sessions[:limit]
        return Page(chunk, _key(chunk[-1]) if len(sessions) > limit else None)

    def _get(self, session_id: str) -> dict[str, Any] | None:
        # A bigint reaches 9223372036854775807, which is 19 digits, so rejecting every
        # 19-digit id refused ids the database can legitimately hold. Bound by value.
        if not session_id.isdigit() or int(session_id) > BIGINT_MAX:
            return None  # not an id we could have issued: no such session
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT {SESSION_COLUMNS} FROM collection_sessions WHERE id = %s",
                    (int(session_id),),
                ).fetchone()
                if row is None:
                    return None
                counts = conn.execute(
                    "SELECT attempts, results, responses, failed_results, no_result_at_seal "
                    "FROM session_capture_counts WHERE session_id = %s",
                    (int(session_id),),
                ).fetchone()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        attempts, results, responses, failed, no_result = counts
        return {
            "session": _session(row),
            "counts": {
                "attempts": attempts,
                "results": results,
                "responses": responses,
                "failed_results": failed,
                "no_result_at_seal": no_result,
            },
        }

    async def page(self, *, after: Key | None, limit: int) -> Page:
        return await asyncio.to_thread(self._page, after, limit)

    async def get(self, session_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get, session_id)


class PostgresDiscrepancyReader:
    """Read-only live discrepancy projection, matching FixtureDiscrepancyReader's contract."""

    epoch = "postgres-discrepancies-v1"

    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    # B18: one SELECT list for page and detail, so the two cannot disagree on episode fields.
    COLUMNS = (
        "d.id,d.detected_at,e.description,o.slug,d.statistic,d.screening_label,d.threshold_ref,"
        "ep.id,d.episode_revision,ep.state,ep.close_reason,ep.opened_at,"
        "(SELECT count(*) FROM episode_revisions r WHERE r.episode_id=ep.id),d.is_live,"
        # B19: the episode revision's LIVE explanation job (at most one, path 74)
        "(SELECT j.id FROM explanation_jobs j WHERE j.episode_id=ep.id "
        "AND j.episode_revision=d.episode_revision AND j.run_id IS NULL),"
        "coalesce((SELECT j.state FROM explanation_jobs j WHERE j.episode_id=ep.id "
        "AND j.episode_revision=d.episode_revision AND j.run_id IS NULL),'not_requested')"
    )
    FROM = (
        "FROM discrepancies d JOIN events e ON e.id=d.event_id "
        "JOIN canonical_outcomes o ON o.id=d.canonical_outcome_id "
        "JOIN episodes ep ON ep.id=d.episode_id AND ep.scope_id=d.scope_id "
    )

    @staticmethod
    def _summary_row(row) -> dict[str, Any]:
        (did, detected, event, outcome, statistic, label, threshold) = row[:7]
        episode_id, revision, state, close_reason, opened_at, revisions, is_live = row[7:14]
        explanation_state = row[15]
        return {
            "id": str(did),
            "event": event,
            "outcome": outcome,
            "venues": [],
            "divergence": float(statistic),
            "observed_at": _ts(detected),
            "screening_label": label,
            "threshold_ref": threshold,
            "explanation_state": explanation_state,
            "episode_id": str(episode_id),
            "episode_revision": revision,
            "episode_state": state,
            "episode_close_reason": close_reason,
            "episode_opened_at": _ts(opened_at),
            "revision_count": revisions,
            "mode": "live" if is_live else "replay",
        }

    @staticmethod
    def _fill_venues(conn: psycopg.Connection, summary: dict[str, Any], detected: datetime) -> None:
        rows = conn.execute(
            "SELECT v.slug, dq.implied_probability, dq.provider_ts, dq.received_ts "
            "FROM discrepancy_quotes dq JOIN venues v ON v.id=dq.venue_id "
            "WHERE dq.discrepancy_id=%s ORDER BY v.slug",
            (int(summary["id"]),),
        ).fetchall()
        summary["venues"] = [
            {
                "venue": slug,
                "price": float(price),
                "observed_at": _ts(provider_ts or received_ts),
                "freshness_seconds": max(
                    0, int((detected - (provider_ts or received_ts)).total_seconds())
                ),
            }
            for slug, price, provider_ts, received_ts in rows
        ]

    @staticmethod
    def _where(filters: FeedFilters, after: Key | None):
        clauses = ["d.is_live"]
        params: dict[str, Any] = {"n": 101}
        if filters.event:
            clauses.append("(e.slug ILIKE %(event)s OR e.description ILIKE %(event)s)")
            params["event"] = f"%{filters.event}%"
        if filters.market:
            clauses.append(
                "EXISTS (SELECT 1 FROM discrepancy_quotes q JOIN market_snapshots ms "
                "ON ms.id=q.market_snapshot_id WHERE q.discrepancy_id=d.id "
                "AND ms.provider_market_key ILIKE %(market)s)"
            )
            params["market"] = f"%{filters.market}%"
        if filters.from_:
            clauses.append("d.detected_at >= %(from_ts)s")
            params["from_ts"] = datetime.fromisoformat(filters.from_)
        if filters.to:
            clauses.append("d.detected_at <= %(to_ts)s")
            params["to_ts"] = datetime.fromisoformat(filters.to)
        if after:
            clauses.append("(d.detected_at, d.id) < (%(after_ts)s, %(after_id)s)")
            params["after_ts"] = datetime.fromisoformat(after[0])
            params["after_id"] = int(after[1])
        return " AND ".join(clauses), params

    def _page(self, filters: FeedFilters, after: Key | None, limit: int) -> Page:
        where, params = self._where(filters, after)
        params["n"] = limit + 1
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT {self.COLUMNS} {self.FROM}"
                    f"WHERE {where} ORDER BY d.detected_at DESC,d.id DESC LIMIT %(n)s",
                    params,
                ).fetchall()
                items = []
                for row in rows:
                    item = self._summary_row(row)
                    self._fill_venues(conn, item, row[1])
                    items.append(item)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        chunk = items[:limit]
        last = chunk[-1] if chunk else None
        next_key = (last["observed_at"], last["id"].zfill(ID_WIDTH)) if len(items) > limit else None
        return Page(chunk, next_key)

    def _get(self, discrepancy_id: str) -> dict[str, Any] | None:
        if not discrepancy_id.isdigit() or int(discrepancy_id) > BIGINT_MAX:
            return None
        try:
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT {self.COLUMNS} {self.FROM}WHERE d.id=%s AND d.is_live",
                    (int(discrepancy_id),),
                ).fetchone()
                if row is None:
                    return None
                detail = self._summary_row(row)
                self._fill_venues(conn, detail, row[1])
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        detail["attribution"] = (
            self._attribution(row[14]) if detail["explanation_state"] == "done" else None
        )
        return detail

    def _attribution(self, job_id: int) -> dict[str, Any]:
        """A-33: the evidence panel is served from the persisted citations, never from model
        output, in the order the model cited them."""
        try:
            with self._connect() as conn:
                classification, confidence, narrative = conn.execute(
                    "SELECT classification, confidence, narrative FROM explanations WHERE job_id=%s",
                    (job_id,),
                ).fetchone()
                evidence = conn.execute(
                    "SELECT i.source_id, i.source_ref, i.available_at FROM explanation_evidence c "
                    "JOIN evidence_items i ON i.id=c.evidence_item_id WHERE c.job_id=%s "
                    "ORDER BY c.cited_ordinal",
                    (job_id,),
                ).fetchall()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        return {
            "classification": classification,
            "confidence": None if confidence is None else float(confidence),
            "narrative": narrative,
            "evidence": [
                {"source_id": s, "source_ref": r, "available_at": _ts(a)} for s, r, a in evidence
            ],
        }

    async def page(self, *, filters: FeedFilters, after: Key | None, limit: int) -> Page:
        return await asyncio.to_thread(self._page, filters, after, limit)

    async def get(self, discrepancy_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get, discrepancy_id)


class PostgresFeedHealthReader:
    """Persisted feed health (Wave 3 §4). Every read is a read-refresh evaluation first, so a
    dashboard opened long after a session re-evaluates rather than showing a stale projection."""

    RECENT_EVENTS = 10

    def __init__(self, database_url: str, policy_path: str | None = None):
        from app.health.evaluator import DEFAULT_POLICY, load_health_policy

        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        self._policy = load_health_policy(policy_path or DEFAULT_POLICY)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2, autocommit=True)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    def _all(self, at: datetime) -> list[dict[str, Any]]:
        from app.health.evaluator import evaluate_venue

        venues = []
        try:
            with self._connect() as conn:
                for venue_id, slug in conn.execute(
                    "SELECT id, slug FROM venues ORDER BY slug"
                ).fetchall():
                    with conn.transaction():
                        evaluate_venue(conn, venue_id, at, self._policy)  # read refresh
                    state, last_success, rate = conn.execute(
                        "SELECT state, last_success_at, rejection_rate FROM feed_health_state "
                        "WHERE venue_id=%s",
                        (venue_id,),
                    ).fetchone()
                    events = conn.execute(
                        "SELECT occurred_at, from_state, to_state, reason FROM feed_health_events "
                        "WHERE venue_id=%s ORDER BY id DESC LIMIT %s",
                        (venue_id, self.RECENT_EVENTS),
                    ).fetchall()
                    venues.append(
                        {
                            "venue": slug,
                            "state": state,
                            "last_success_at": _ts(last_success),
                            "rejection_rate": None if rate is None else float(rate),
                            "recent_events": [
                                {
                                    "at": _ts(occurred),
                                    "event": f"{old or 'none'} → {new} ({reason})",
                                }
                                for occurred, old, new, reason in events
                            ],
                        }
                    )
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        return venues

    async def all_venues(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._all, datetime.now(UTC))
