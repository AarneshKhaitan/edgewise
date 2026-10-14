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
    "drain_outcome, failure_reason, origin"
)
# Revision 2.14 row 6: a row's origin is its capturing session's, never stored twice or inferred.
SCOPE_ORIGIN = (
    "(SELECT cs.origin FROM detector_scopes s JOIN session_derivations sd ON sd.id = s.derivation_id "
    "JOIN collection_sessions cs ON cs.id = sd.session_id WHERE s.id = {scope})"
)


def dataset_origin(dataset: str) -> str:
    """`demo` when any case of the dataset comes from a demo session."""
    return (
        "CASE WHEN EXISTS (SELECT 1 FROM eval_cases oc JOIN discrepancies od "
        f"ON od.id = oc.discrepancy_id WHERE oc.dataset_id = {dataset} AND "
        f"{SCOPE_ORIGIN.format(scope='od.scope_id')} = 'demo') THEN 'demo' ELSE 'live' END"
    )


def _ts(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _session(row: tuple) -> dict[str, Any]:
    (sid, state, planned_start, planned_end, opened, closed, sealed, drain, reason, origin) = row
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
        "origin": origin,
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
        "AND j.episode_revision=d.episode_revision AND j.run_id IS NULL),'not_requested'),"
        # revision 2.14: the market time, beside the decision time in column 1
        "d.observed_at," + SCOPE_ORIGIN.format(scope="d.scope_id")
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
            "observed_at": _ts(row[16]),  # market time: the qualifying snapshot (rev 2.14)
            "detected_at": _ts(detected),  # decision time: audit, processing, evidence cutoff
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
            "origin": row[17],
        }

    @staticmethod
    def _fill_venues(conn: psycopg.Connection, summary: dict[str, Any], observed: datetime) -> None:
        """Each venue's quote, aged at the market observation, not at the processing time."""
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
                    0, int((observed - (provider_ts or received_ts)).total_seconds())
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
                    self._fill_venues(conn, item, row[16])
                    items.append(item)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        chunk = items[:limit]
        last = chunk[-1] if chunk else None
        next_key = (last["detected_at"], last["id"].zfill(ID_WIDTH)) if len(items) > limit else None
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
                self._fill_venues(conn, detail, row[16])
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
                    "SELECT i.source_id, i.source_ref, i.title, i.available_at FROM explanation_evidence c "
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
                {"source_id": s, "source_ref": r, "title": t, "available_at": _ts(a)}
                for s, r, t, a in evidence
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
    # Revision 2.14 row 9: a probe older than this says nothing about now (worker stopped).
    REACHABILITY_FRESH_SECONDS = 90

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
                    probe = conn.execute(
                        "SELECT reachable, checked_at, failure, latency_ms FROM venue_probes "
                        "WHERE venue_id = %s AND checked_at >= %s - make_interval(secs => %s) "
                        "ORDER BY checked_at DESC, id DESC LIMIT 1",
                        (venue_id, at, self.REACHABILITY_FRESH_SECONDS),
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
                            "reachability": None
                            if probe is None
                            else {
                                "reachable": probe[0],
                                "checked_at": _ts(probe[1]),
                                "failure": probe[2],
                                "latency_ms": probe[3],
                            },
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


# --- Wave 4 MR-C: runs, analytics and evaluation datasets ------------------------------------------

CLV_REASON = "closing-line value is not computed in Wave 4"  # revision 2.12, decision 5
# Withheld from annotators: the reference label and its basis, and anything the system concluded.
PACKET_EXCLUDED = [
    "reference",
    "rationale",
    "evidence_ref",
    "labeller_id",
    "attribution",
    "confidence",
]
# The freeze digest's formula (record §18.2), recomputed for a draft so its packet names its cases.
CASE_DIGEST = (
    "SELECT sha256(convert_to(string_agg(c.case_key || ':' || c.reference || ':' || "
    "c.case_version || ':' || c.evidence_ref, ',' ORDER BY c.discrepancy_id), 'UTF8')) "
    "FROM eval_cases c WHERE c.dataset_id = %s"
)
RUN_COLUMNS = (
    "r.id, r.state, r.requested_at, r.dataset_id, "
    "(SELECT count(*) FROM run_case_inputs i WHERE i.run_id = r.id), "
    "(SELECT count(DISTINCT a.job_id) FROM explanation_attempts a JOIN explanation_jobs j "
    "ON j.id = a.job_id WHERE j.run_id = r.id), "
    "(SELECT count(*) FROM eval_cases c WHERE c.dataset_id = r.dataset_id AND NOT EXISTS "
    "(SELECT 1 FROM run_case_results x WHERE x.run_id = r.id AND x.case_key = c.case_key)), "
    "r.failure_reason, (SELECT m.manifest_sha256 FROM run_input_manifests m WHERE m.run_id = r.id), "
    + dataset_origin("r.dataset_id")
)
DATASET_COLUMNS = (
    "d.id, d.slug, d.state, (SELECT count(*) FROM eval_cases c WHERE c.dataset_id = d.id), "
    "d.created_at, d.frozen_at, d.manifest_sha256, " + dataset_origin("d.id")
)


def _digest_ref(digest: bytes | None) -> str | None:
    return None if digest is None else "sha256:" + bytes(digest).hex()


def _run(row: tuple) -> dict[str, Any]:
    rid, state, requested, dataset, bound, attempted, unfinished = row[:7]
    return {
        "id": str(rid),
        "state": state,
        "created_at": _ts(requested),
        "dataset_id": str(dataset),
        "bound_count": bound,
        "attempted_count": attempted,
        "unfinished_count": unfinished,
        "origin": row[9],
    }


def _dataset(row: tuple) -> dict[str, Any]:
    did, slug, state, cases, created, frozen, digest, origin = row
    return {
        "id": str(did),
        "name": slug,
        "state": state,
        "case_count": cases,
        "created_at": _ts(created),
        "frozen_at": _ts(frozen),
        "manifest_digest": _digest_ref(digest),
        "origin": origin,
    }


def _unavailable(reason: str, numerator=None, denominator: int = 0) -> dict[str, Any]:
    return {
        "state": "unavailable",
        "value": None,
        "numerator": numerator,
        "denominator": denominator,
        "reason": reason,
    }


def _figure(row: tuple | None) -> dict[str, Any]:
    """OUT-03: a metric that was not computed, or has no denominator, is unavailable with its
    reason -- never zero."""
    if row is None:
        return _unavailable("not computed for this run")
    numerator, denominator, value = row
    if value is None:
        return _unavailable("no eligible cases", int(numerator), int(denominator))
    return {
        "state": "available",
        "value": float(value),
        "numerator": int(numerator),
        "denominator": int(denominator),
        "reason": None,
    }


def unavailable_figures(reason: str) -> dict[str, Any]:
    return {
        "coverage": _unavailable(reason),
        "accuracy": _unavailable(reason),
        "ambiguity": _unavailable(reason),
        "model_unresolved": _unavailable(reason),
        "clv": _unavailable(CLV_REASON),
    }


class PostgresEvaluationReader:
    """Runs, their figures and the evaluation datasets. SELECTs only: every evaluation write is a
    granted procedure called from app/evaluation/commands.py."""

    epoch = "postgres-evaluation-v1"

    def __init__(self, database_url: str):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._url, connect_timeout=2)
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    def _rows(self, sql: str, params) -> list[tuple]:
        try:
            with self._connect() as conn:
                return conn.execute(sql, params).fetchall()
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None

    @staticmethod
    def _keyset(after: Key | None, column: str) -> tuple[str, dict[str, Any]]:
        if after is None:
            return "", {}
        try:
            return (
                f"WHERE ({column}, id) < (%(ts)s, %(id)s)",
                {"ts": datetime.fromisoformat(after[0]), "id": int(after[1])},
            )
        except ValueError:
            raise ReaderUnavailable("bad cursor key") from None

    @staticmethod
    def _paged(items: list[dict[str, Any]], limit: int) -> Page:
        chunk = items[:limit]
        more = len(items) > limit and bool(chunk)
        last = chunk[-1] if chunk else None
        return Page(chunk, (last["created_at"], last["id"].zfill(ID_WIDTH)) if more else None)

    # --- principal resolution (revision 2.12, decision 3) ---------------------------------------

    def _analyst(self, user_id: str) -> int | None:
        rows = self._rows(
            "SELECT id FROM analysts WHERE clerk_user_id = %s AND analyst_kind = 'human' "
            "AND state = 'active'",
            (user_id,),
        )
        return rows[0][0] if rows else None

    # --- runs -----------------------------------------------------------------------------------

    def _backtests(self, after: Key | None, limit: int) -> Page:
        where, params = self._keyset(after, "requested_at")
        rows = self._rows(
            f"SELECT {RUN_COLUMNS} FROM (SELECT * FROM backtest_runs {where}) r "
            "ORDER BY r.requested_at DESC, r.id DESC LIMIT %(n)s",
            {**params, "n": limit + 1},
        )
        return self._paged([_run(r) for r in rows], limit)

    def _figures(self, run_id: int) -> dict[str, Any] | None:
        rows = {
            metric: (num, den, value)
            for metric, num, den, value in self._rows(
                "SELECT metric, numerator, denominator, value FROM backtest_results "
                "WHERE run_id = %s",
                (run_id,),
            )
        }
        if not rows:
            return None
        figures = unavailable_figures("")
        for metric in ("coverage", "accuracy", "ambiguity", "model_unresolved"):
            figures[metric] = _figure(rows.get(metric))
        return figures

    def _backtest(self, run_id: str) -> dict[str, Any] | None:
        if not run_id.isdigit() or int(run_id) > BIGINT_MAX:
            return None
        rows = self._rows(
            f"SELECT {RUN_COLUMNS} FROM backtest_runs r WHERE r.id = %s", (int(run_id),)
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "backtest": _run(row),
            "failure_reason": row[7],
            "analytics": self._figures(int(run_id)),
            "cases": self._run_cases(int(run_id)),
            "run_id": int(run_id),
            "manifest_ref": _digest_ref(row[8]),
        }

    def _run_cases(self, run_id: int) -> list[dict[str, Any]]:
        """Every case of the run's dataset with the model's answer (revision 2.14). The reference
        label is never selected: a run page shows what the model said, not what it was scored on."""
        rows = self._rows(
            "SELECT c.case_key, e.description, j.id, j.state, j.defer_reason, res.outcome_class "
            "FROM backtest_runs r JOIN eval_cases c ON c.dataset_id = r.dataset_id "
            "JOIN discrepancies d ON d.id = c.discrepancy_id JOIN events e ON e.id = d.event_id "
            "LEFT JOIN run_case_inputs i ON i.run_id = r.id AND i.case_key = c.case_key "
            "LEFT JOIN explanation_jobs j ON j.id = i.explanation_job_id "
            "LEFT JOIN run_case_results res ON res.run_id = r.id AND res.case_key = c.case_key "
            "WHERE r.id = %s ORDER BY c.discrepancy_id",
            (run_id,),
        )
        cases = []
        for key, event, job, state, defer_reason, outcome in rows:
            attribution = None
            if state == "done":
                (classification, confidence, narrative), *_ = self._rows(
                    "SELECT classification, confidence, narrative FROM explanations WHERE job_id = %s",
                    (job,),
                )
                attribution = {
                    "classification": classification,
                    "confidence": None if confidence is None else float(confidence),
                    "narrative": narrative,
                    "evidence": [
                        {"source_id": s, "source_ref": r, "title": t, "available_at": _ts(a)}
                        for s, r, t, a in self._rows(
                            "SELECT i.source_id, i.source_ref, i.title, i.available_at "
                            "FROM explanation_evidence c JOIN evidence_items i "
                            "ON i.id = c.evidence_item_id WHERE c.job_id = %s ORDER BY c.cited_ordinal",
                            (job,),
                        )
                    ],
                }
            cases.append(
                {
                    "case_id": key,
                    "event": event,
                    "explanation_state": state or "queued",
                    "outcome": outcome,
                    "defer_reason": defer_reason,
                    "attribution": attribution,
                }
            )
        return cases

    def _analytics(self) -> dict[str, Any]:
        """The latest COMPLETED run's figures. A partial run never enters (C-3, PROC-02), and
        runs are never merged, so an incompatible pair cannot be averaged."""
        rows = self._rows(
            "SELECT r.id, m.manifest_sha256 FROM backtest_runs r "
            "JOIN run_input_manifests m ON m.run_id = r.id WHERE r.state = 'completed' "
            "ORDER BY r.settled_at DESC, r.id DESC LIMIT 1",
            (),
        )
        if not rows:
            return {
                "figures": unavailable_figures("no completed runs"),
                "run_id": None,
                "manifest_ref": None,
            }
        run_id, digest = rows[0]
        figures = self._figures(run_id) or unavailable_figures("not computed for this run")
        return {"figures": figures, "run_id": run_id, "manifest_ref": _digest_ref(digest)}

    # --- datasets -------------------------------------------------------------------------------

    def _datasets(self, after: Key | None, limit: int) -> Page:
        where, params = self._keyset(after, "created_at")
        rows = self._rows(
            f"SELECT {DATASET_COLUMNS} FROM (SELECT * FROM eval_datasets {where}) d "
            "ORDER BY d.created_at DESC, d.id DESC LIMIT %(n)s",
            {**params, "n": limit + 1},
        )
        return self._paged([_dataset(r) for r in rows], limit)

    def _dataset(self, dataset_id: str) -> dict[str, Any] | None:
        if not dataset_id.isdigit() or int(dataset_id) > BIGINT_MAX:
            return None
        rows = self._rows(
            f"SELECT {DATASET_COLUMNS} FROM eval_datasets d WHERE d.id = %s", (int(dataset_id),)
        )
        if not rows:
            return None
        cases = self._rows(
            "SELECT case_key, reference, rationale, evidence_ref, labelled_at, labeller_id, "
            "case_version FROM eval_cases WHERE dataset_id = %s ORDER BY discrepancy_id",
            (int(dataset_id),),
        )
        return {
            "dataset": _dataset(rows[0]),
            "cases": [
                {
                    "discrepancy_id": key,
                    "reference": reference,
                    "rationale": rationale,
                    "evidence_ref": evidence,
                    "labelled_at": _ts(labelled),
                    "labeller_id": str(labeller),
                    "case_version": version,
                }
                for key, reference, rationale, evidence, labelled, labeller, version in cases
            ],
        }

    def _packet(self, dataset_id: str) -> dict[str, Any] | None:
        """The blinded packet: the cases as an annotator sees them, with the excluded fields and
        the digest recorded, because hiding them on a screen proves nothing."""
        if not dataset_id.isdigit() or int(dataset_id) > BIGINT_MAX:
            return None
        did = int(dataset_id)
        try:
            with self._connect() as conn:
                found = conn.execute(
                    f"SELECT coalesce(manifest_sha256, ({CASE_DIGEST})) FROM eval_datasets "
                    "WHERE id = %s",
                    (did, did),
                ).fetchone()
                if found is None:
                    return None
                cases = []
                for key, event, outcome, observed in conn.execute(
                    "SELECT c.case_key, e.description, o.slug, d.observed_at FROM eval_cases c "
                    "JOIN discrepancies d ON d.id = c.discrepancy_id "
                    "JOIN events e ON e.id = d.event_id "
                    "JOIN canonical_outcomes o ON o.id = d.canonical_outcome_id "
                    "WHERE c.dataset_id = %s ORDER BY c.discrepancy_id",
                    (did,),
                ).fetchall():
                    case: dict[str, Any] = {"id": key}
                    PostgresDiscrepancyReader._fill_venues(conn, case, observed)
                    cases.append(
                        {
                            "case_id": key,
                            "event": event,
                            "outcome": outcome,
                            "venues": case["venues"],
                            "evidence": [],  # first-party evidence arrives with MR-D
                        }
                    )
        except psycopg.Error as exc:
            raise ReaderUnavailable(type(exc).__name__) from None
        return {
            "dataset_id": str(did),
            "excluded_fields": PACKET_EXCLUDED,
            "case_count": len(cases),
            "manifest_digest": _digest_ref(found[0]),
            "cases": cases,
        }

    async def analyst(self, user_id: str) -> int | None:
        return await asyncio.to_thread(self._analyst, user_id)

    async def backtests(self, *, after: Key | None, limit: int) -> Page:
        return await asyncio.to_thread(self._backtests, after, limit)

    async def backtest(self, run_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._backtest, run_id)

    async def analytics(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._analytics)

    async def datasets(self, *, after: Key | None, limit: int) -> Page:
        return await asyncio.to_thread(self._datasets, after, limit)

    async def dataset(self, dataset_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._dataset, dataset_id)

    async def packet(self, dataset_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._packet, dataset_id)
