"""Wave 3 feed health H-3 to H-13, paths 56-60, 63, 68, 69, 71, 72, and resilience R-1b / R-2.

Every rejection is a pair on a fresh parent row, asserting WHICH constraint fired, with the
acceptance case beside it (§13). Instants are explicit; nothing is inserted between steps unless
the step is the insert.
"""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.api.app import create_app
from app.core.config import Settings
from app.health.evaluator import HealthPolicy, evaluate_all, evaluate_venue, load_health_policy
from tests.integration.g3a.test_wave3_feed_health import (
    POLICY,
    T,
    _events,
    _venue,
    evaluate,
    open_session,
    seal,
    success,
)
from tests.support import rows
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("MON-01", "BR-05", "VAL-02", level="foundation"),
]

PAIRED = (psycopg.errors.CheckViolation, psycopg.errors.ForeignKeyViolation)


def _policy(policy_id: str, freshness=70, deadline=140, window=300) -> HealthPolicy:
    return HealthPolicy(
        policy_id, freshness, deadline, window, hashlib.sha256(policy_id.encode()).hexdigest()
    )


def _state(conn, slug="kalshi"):
    return conn.execute(
        "SELECT state, session_id, last_success_at, attempts_in_window, failures_in_window, "
        "markets_parsed_in_window, markets_rejected_in_window, rejection_rate, policy_ref "
        "FROM feed_health_state WHERE venue_id=%s",
        (_venue(conn, slug)[0],),
    ).fetchone()


def _attempt(conn, sid, slug, requested_at, outcome=None, completed_at=None):
    venue_id, provider_id = _venue(conn, slug)
    attempt = conn.execute(
        "INSERT INTO poll_attempts (session_id, provider_id, venue_id, requested_at, request_digest) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (
            sid,
            provider_id,
            venue_id,
            requested_at,
            rows.sha(f"{sid}-{slug}-{requested_at}".encode()),
        ),
    ).fetchone()[0]
    if outcome:
        rows.new_result(conn, attempt, sid, outcome, completed_at=completed_at or requested_at)
    return attempt


# --- H-3, H-5, H-10, H-11 --------------------------------------------------------------------------------


def test_h3_repeated_evaluation_at_one_instant_writes_no_second_event(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        for _ in range(4):
            evaluate(conn, T + timedelta(seconds=100))
        assert _events(conn) == [(None, "degraded", "first_evaluation")]


def test_an_out_of_order_evaluation_never_rewrites_newer_health(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        assert evaluate(conn, T + timedelta(seconds=200)) == "down"
        assert evaluate(conn, T + timedelta(seconds=10)) == "down"  # older instant: no-op
        assert _events(conn) == [(None, "down", "first_evaluation")]


def test_h5_zero_attempts_is_unavailable_not_zero_percent(database_at):
    url = database_at("head")
    start = datetime.now(UTC) - timedelta(minutes=5)  # the API read refresh evaluates at now
    with connect(url, autocommit=True) as conn:
        open_session(conn, start)
        evaluate(conn, start + timedelta(seconds=30))
        state, _, _, attempts, failures, parsed, rejected, rate, _ = _state(conn)
        assert (state, attempts, failures, parsed, rejected, rate) == ("unknown", 0, 0, 0, 0, None)
    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        feed_health_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        response = client.get("/api/feeds/health")
        assert_conforms("get", "/api/feeds/health", response)
        kalshi = next(v for v in response.json()["venues"] if v["venue"] == "kalshi")
        assert kalshi["rejection_rate"] is None  # unavailable, never 0%


@pytest.mark.path("69", "rejection")
def test_h10_a_stale_success_does_not_survive_a_session_boundary(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        first = open_session(conn, T)
        success(conn, first, "kalshi", T + timedelta(seconds=5))
        assert evaluate(conn, T + timedelta(seconds=10)) == "up"
        seal(conn, first, T + timedelta(seconds=20))
        second = open_session(conn, T + timedelta(seconds=30))
        # 31 s after the old success: inside freshness, but it belongs to another session.
        assert evaluate(conn, T + timedelta(seconds=36)) == "unknown"
        state, session, last_success, *_ = _state(conn)
        assert (state, session, last_success) == ("unknown", second, None)
        # Path 69: a projection cannot remember a success with no session.
        venue_id, _ = _venue(conn)
        event = conn.execute(
            "SELECT id, policy_ref FROM feed_health_events WHERE venue_id=%s ORDER BY id DESC LIMIT 1",
            (venue_id,),
        ).fetchone()
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(
                "UPDATE feed_health_state SET session_id=NULL, last_success_at=%s WHERE venue_id=%s",
                (T, venue_id),
            )
        assert refused.value.diag.constraint_name == "fhs_success_needs_session"
        conn.execute(
            "UPDATE feed_health_state SET last_success_at=%s WHERE venue_id=%s", (T, venue_id)
        )  # acceptance: with its session
        assert event


def test_a_demo_session_never_binds_feed_health(database_at):
    """Revision 2.14 row 6: simulated responses never make a venue look up, degraded or down."""
    with connect(database_at("head"), autocommit=True) as conn:
        live = open_session(conn, T)
        success(conn, live, "kalshi", T + timedelta(seconds=5))
        assert evaluate(conn, T + timedelta(seconds=10)) == "up"
        demo = open_session(conn, T + timedelta(seconds=20))
        conn.execute("SET session_replication_role = replica")  # origin is fixed once planned
        conn.execute("UPDATE collection_sessions SET origin = 'demo' WHERE id = %s", (demo,))
        conn.execute("SET session_replication_role = origin")
        success(conn, demo, "kalshi", T + timedelta(seconds=25))
        # still bound to the live session, judged on its own success alone
        assert evaluate(conn, T + timedelta(seconds=30)) == "up"
        state, session, last_success, *_ = _state(conn)
        assert (state, session, last_success) == ("up", live, T + timedelta(seconds=5))


def test_h11_attempt_window_definitions(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        at = T + timedelta(seconds=250)
        success(conn, sid, "kalshi", T + timedelta(seconds=240))  # terminal ok
        _attempt(conn, sid, "kalshi", T + timedelta(seconds=200), "timeout")  # terminal failure
        _attempt(conn, sid, "kalshi", T + timedelta(seconds=245))  # in flight, young: neither
        _attempt(conn, sid, "kalshi", T + timedelta(seconds=60))  # in flight, overdue: failure
        evaluate(conn, at)
        attempts, failures = _state(conn)[3:5]
        assert (attempts, failures) == (3, 2)
        seal(conn, sid, T + timedelta(seconds=260))
        evaluate(conn, T + timedelta(seconds=261))
        attempts, failures = _state(conn)[3:5]
        # After seal, the young in-flight attempt has no result at seal: it counts, as a failure.
        assert (attempts, failures) == (4, 3)


# --- H-4: the four invocation points ------------------------------------------------------------------------


def test_h4_read_refresh_re_evaluates_a_stale_projection(database_at):
    url = database_at("head")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        sid = open_session(conn, now - timedelta(minutes=30))
        success(conn, sid, "kalshi", now - timedelta(minutes=20))
        assert evaluate(conn, now - timedelta(minutes=20) + timedelta(seconds=1)) == "up"
    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        feed_health_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        kalshi = next(
            v for v in client.get("/api/feeds/health").json()["venues"] if v["venue"] == "kalshi"
        )
    assert kalshi["state"] == "down"  # re-evaluated at read time, not the last written value
    assert kalshi["recent_events"][0]["event"] == "up → down (elapsed_time)"


def test_h4_capture_invokes_health_at_session_start_cycle_tick_and_drain(database_at, tmp_path):
    from app.ingest.capture_config import parse_capture_config
    from app.ingest.controlled_mapping import load_controlled_mapping
    from app.ingest.live_capture import run_concurrent_live_session
    from app.ingest.live_runtime import _provider_runtimes
    from app.ingest.live_session import capture_config
    from app.ingest.payload_store import PayloadStore
    from tests.integration.test_wave2_live_session import (
        MAPPING,
        SyntheticFomcTransport,
    )
    from tests.integration.test_wave2_live_session import (
        _policy as live_policy,
    )

    url = database_at("head")
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=2.5)),
        ).fetchone()[0]
    config = parse_capture_config(capture_config(live_policy(), str(MAPPING), session_id, 1))
    policy, points = load_health_policy(POLICY), []

    def hook(point, at):
        points.append(point)
        with connect(url, autocommit=True) as conn:
            evaluate_all(conn, at, policy)

    run_concurrent_live_session(
        url,
        PayloadStore(tmp_path / "blobs"),
        config=config,
        runtimes=_provider_runtimes(url, config),
        transport=SyntheticFomcTransport(load_controlled_mapping(MAPPING)),
        health_hook=hook,
    )
    assert points[0] == "session_start" and points[-1] == "session_drain"
    assert "cycle_tick" in points
    with connect(url, autocommit=True) as conn:
        reasons = [r[2] for r in _events(conn, "polymarket")]
    assert reasons[0] == "first_evaluation" and reasons[-1] == "session_drained"
    assert "success_observed" in reasons


# --- H-6 / path 56: privilege split --------------------------------------------------------------------


@pytest.mark.path("56", "rejection")
def test_h6_the_application_role_cannot_update_health_but_can_evaluate(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        evaluate(conn, T + timedelta(seconds=10))
        conn.execute("SET ROLE edgewise_app")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE feed_health_state SET state='up'")
        policy = load_health_policy(POLICY)
        assert evaluate_venue(conn, _venue(conn)[0], T + timedelta(seconds=200), policy) == "down"
        conn.execute("RESET ROLE")
        assert _state(conn)[0] == "down"


# --- H-7 / paths 57, 58; H-8 -----------------------------------------------------------------------------


@pytest.mark.path("57", "rejection")
def test_h7_the_health_history_is_append_only(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        open_session(conn, T)
        evaluate(conn, T + timedelta(seconds=1))
        for sql in (
            "UPDATE feed_health_events SET reason='elapsed_time'",
            "DELETE FROM feed_health_events",
        ):
            with pytest.raises(psycopg.errors.RestrictViolation, match="append-only"):
                conn.execute(sql)
        assert len(_events(conn)) == 1


@pytest.mark.path("58", "rejection")
def test_h7_same_state_events_only_for_policy_change_and_the_projection_follows(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        venue_id = _venue(conn)[0]
        first, second = _policy("health-a"), _policy("health-b")
        assert evaluate_venue(conn, venue_id, T + timedelta(seconds=10), first) == "up"
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(
                "INSERT INTO feed_health_events(venue_id,session_id,from_state,to_state,occurred_at,"
                "reason,policy_ref) VALUES (%s,%s,'up','up',%s,'elapsed_time',%s)",
                (venue_id, sid, T + timedelta(seconds=11), first.policy_ref),
            )
        assert refused.value.diag.constraint_name == "fhe_real_transition_or_policy_change"
        # Same state, new policy: recorded as policy_change, and the projection adopts it.
        assert evaluate_venue(conn, venue_id, T + timedelta(seconds=12), second) == "up"
        assert _events(conn)[-1] == ("up", "up", "policy_change")
        assert _state(conn)[-1] == second.policy_ref


def test_h8_policy_identity_is_id_and_hash_and_history_is_not_reinterpreted(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        venue_id = _venue(conn)[0]
        a, b = _policy("health-a"), _policy("health-b", freshness=20, deadline=40)
        evaluate_venue(conn, venue_id, T + timedelta(seconds=30), a)  # up under a
        evaluate_venue(conn, venue_id, T + timedelta(seconds=31), b)  # degraded under b
        history = conn.execute(
            "SELECT to_state, policy_ref FROM feed_health_events WHERE venue_id=%s ORDER BY id",
            (venue_id,),
        ).fetchall()
        assert history == [("up", a.policy_ref), ("degraded", b.policy_ref)]
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(
                "INSERT INTO feed_health_events(venue_id,to_state,occurred_at,reason,policy_ref) "
                "VALUES (%s,'unknown',now(),'first_evaluation','v1')",
                (venue_id,),
            )
        assert refused.value.diag.constraint_name == "fhe_policy_ref_is_id_and_hash"
        assert load_health_policy(POLICY).policy_ref.startswith("wave3-health-policy-v1@")


# --- H-9: reader swap ------------------------------------------------------------------------------------


def test_h9_postgres_health_reader_validates_against_venue_health_unchanged(database_at):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        sid = open_session(conn, datetime.now(UTC) - timedelta(seconds=30))
        success(conn, sid, "polymarket", datetime.now(UTC) - timedelta(seconds=5))
    for reader in ("postgres", "fixture"):
        settings = Settings(
            _env_file=None,
            environment="development",
            database_url=url,
            auth_mode="disabled",
            feed_health_reader=reader,
        )
        with TestClient(create_app(settings, probes=[])) as client:
            response = client.get("/api/feeds/health")
            assert_conforms("get", "/api/feeds/health", response)
    states = {v["venue"]: v["state"] for v in response.json()["venues"]}
    assert states  # fixture
    with TestClient(
        create_app(
            Settings(
                _env_file=None,
                environment="development",
                database_url=url,
                auth_mode="disabled",
                feed_health_reader="postgres",
            ),
            probes=[],
        )
    ) as client:
        live = {v["venue"]: v["state"] for v in client.get("/api/feeds/health").json()["venues"]}
    assert live == {"kalshi": "unknown", "polymarket": "up"}


# --- H-12: paths 59, 60, 63, 68 ---------------------------------------------------------------------------


def _fresh_projection(conn):
    """A fresh venue with one evaluated projection; returns (venue_id, session_id, event id, ref)."""
    provider = rows.new_provider(conn)
    venue_id = conn.execute("SELECT id FROM venues WHERE provider_id=%s", (provider,)).fetchone()[0]
    sid = open_session(conn, T)
    attempt = conn.execute(
        "INSERT INTO poll_attempts (session_id, provider_id, venue_id, requested_at, request_digest) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (sid, provider, venue_id, T, rows.sha(f"fresh-{venue_id}".encode())),
    ).fetchone()[0]
    rows.new_result(conn, attempt, sid, "ok", completed_at=T + timedelta(seconds=1))
    rows.new_response(conn, attempt, sid, received_at=T + timedelta(seconds=1))
    policy = load_health_policy(POLICY)
    evaluate_venue(conn, venue_id, T + timedelta(seconds=2), policy)
    event = conn.execute(
        "SELECT last_event_id FROM feed_health_state WHERE venue_id=%s", (venue_id,)
    ).fetchone()[0]
    return venue_id, sid, event, policy.policy_ref


@pytest.mark.path("59", "rejection")
def test_path_59_no_session_means_unknown(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        venue_id, *_ = _fresh_projection(conn)
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(
                "UPDATE feed_health_state SET session_id=NULL, last_success_at=NULL WHERE venue_id=%s",
                (venue_id,),
            )
        assert refused.value.diag.constraint_name == "fhs_unknown_without_session"
        assert _state_of(conn, venue_id) == "up"


def _state_of(conn, venue_id):
    return conn.execute(
        "SELECT state FROM feed_health_state WHERE venue_id=%s", (venue_id,)
    ).fetchone()[0]


@pytest.mark.path("60", "rejection")
@pytest.mark.path("72", "rejection")
def test_paths_60_and_72_rate_is_unavailable_exactly_when_nothing_was_parsed(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        venue_id, *_ = _fresh_projection(conn)
        for sql in (
            "UPDATE feed_health_state SET rejection_rate=0 WHERE venue_id=%s",  # 60: none parsed
            "UPDATE feed_health_state SET markets_parsed_in_window=3 WHERE venue_id=%s",  # 72
        ):
            with pytest.raises(psycopg.errors.CheckViolation) as refused:
                conn.execute(sql, (venue_id,))
            assert refused.value.diag.constraint_name == "fhs_rate_unavailable_iff_nothing_parsed"
        conn.execute(
            "UPDATE feed_health_state SET markets_parsed_in_window=3, markets_rejected_in_window=1, "
            "rejection_rate=0.33333 WHERE venue_id=%s",
            (venue_id,),
        )


@pytest.mark.path("71", "rejection")
def test_path_71_rate_must_equal_its_own_counts(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        venue_id, *_ = _fresh_projection(conn)
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(
                "UPDATE feed_health_state SET markets_parsed_in_window=3, "
                "markets_rejected_in_window=1, rejection_rate=0.5 WHERE venue_id=%s",
                (venue_id,),
            )
        assert refused.value.diag.constraint_name == "fhs_rate_matches_counts"
        conn.execute(
            "UPDATE feed_health_state SET markets_parsed_in_window=4, markets_rejected_in_window=2, "
            "rejection_rate=0.5 WHERE venue_id=%s",
            (venue_id,),
        )


@pytest.mark.path("68", "rejection")
def test_path_68_the_projection_is_bound_to_its_exact_event(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        venue_a, _, event_a, ref = _fresh_projection(conn)
        _, _, event_b, _ = _fresh_projection(conn)
        for sql, args in (
            ("UPDATE feed_health_state SET last_event_id=%s WHERE venue_id=%s", (event_b, venue_a)),
            ("UPDATE feed_health_state SET state='down' WHERE venue_id=%s", (venue_a,)),
            (
                "UPDATE feed_health_state SET policy_ref=%s WHERE venue_id=%s",
                ("other-policy@0123456789ab", venue_a),
            ),
        ):
            with pytest.raises(psycopg.errors.ForeignKeyViolation) as refused:
                conn.execute(sql, args)
            assert refused.value.diag.constraint_name == "fhs_projection_matches_event"
        conn.execute(
            "UPDATE feed_health_state SET last_event_id=%s WHERE venue_id=%s", (event_a, venue_a)
        )
        assert ref


@pytest.mark.path("63", "rejection")
@pytest.mark.path("63", "race")
def test_path_63_concurrent_evaluators_write_one_transition(database_at):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        sid = open_session(conn, T)
        success(conn, sid, "kalshi", T + timedelta(seconds=5))
        venue_id = _venue(conn)[0]
    policy, barrier = load_health_policy(POLICY), Barrier(4)

    def evaluator():
        barrier.wait(timeout=10)
        with connect(url) as conn, conn.transaction():
            return evaluate_venue(conn, venue_id, T + timedelta(seconds=100), policy)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = [f.result(timeout=30) for f in [pool.submit(evaluator) for _ in range(4)]]
    assert results == ["degraded"] * 4
    with connect(url, autocommit=True) as conn:
        assert _events(conn) == [(None, "degraded", "first_evaluation")]


# --- H-13: rejection_rate source query and time basis ------------------------------------------------------


def _derived_markets(conn, sid, plan):
    """plan: [(received_offset_s, [(market key, status)])] for Kalshi under one derivation."""
    venue_id, _ = _venue(conn, "kalshi")
    markets = dict(
        conn.execute(
            "SELECT provider_market_key, id FROM provider_markets WHERE venue_id=%s", (venue_id,)
        ).fetchall()
    )
    responses = []
    for offset, entries in plan:
        received = T + timedelta(seconds=offset)
        attempt = _attempt(conn, sid, "kalshi", received - timedelta(seconds=1), "ok", received)
        responses.append((rows.new_response(conn, attempt, sid, received_at=received), entries))
    seal(conn, sid, T + timedelta(seconds=500))
    derivation = conn.execute(
        "INSERT INTO session_derivations(session_id,derivation_version,mode,mapping_version,"
        "transform_version,state,started_at) VALUES (%s,1,'batch',1,2,'building',%s) RETURNING id",
        (sid, T + timedelta(seconds=600)),
    ).fetchone()[0]
    processed = T + timedelta(seconds=650)  # a batch derivation, long after receipt
    for response, entries in responses:
        conn.execute(
            "INSERT INTO response_derivations(derivation_id,session_id,poll_response_id,status,"
            "processed_at) VALUES (%s,%s,%s,'derived',%s)",
            (derivation, sid, response, processed),
        )
        for key, status in entries:
            conn.execute(
                "INSERT INTO response_markets(derivation_id,poll_response_id,provider_market_key,"
                "venue_id,parser_version,enumerated_at,is_resp_derived) VALUES (%s,%s,%s,%s,1,%s,true)",
                (derivation, response, key, venue_id, processed),
            )
        for key, status in entries:
            conn.execute(
                "INSERT INTO market_derivations(derivation_id,poll_response_id,provider_market_id,"
                "provider_market_key,venue_id,status,exclusion_reason,processed_at,is_resp_derived) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,true)",
                (
                    derivation,
                    response,
                    markets[key],
                    key,
                    venue_id,
                    status,
                    "incomplete_outcome_set" if status == "excluded" else None,
                    processed,
                ),
            )
    return venue_id


SOURCE_QUERY = """
WITH w AS (
  SELECT md.status
    FROM market_derivations md
    JOIN poll_responses  pr ON pr.id = md.poll_response_id
    JOIN session_derivations sd ON sd.id = md.derivation_id
   WHERE md.venue_id = %(venue)s
     AND sd.session_id = %(session)s
     AND pr.received_at >  %(at)s - make_interval(secs => %(window)s)
     AND pr.received_at <= %(at)s
)
SELECT count(*) AS markets_parsed_in_window,
       count(*) FILTER (WHERE status = 'excluded') AS markets_rejected_in_window
  FROM w
"""


def test_h13_rejection_rate_is_the_source_query_on_received_at(database_at):
    with connect(database_at("head"), autocommit=True) as conn:
        sid = open_session(conn, T)
        h0, h25, c25 = (
            "KXFEDDECISION-26OCT-H0",
            "KXFEDDECISION-26OCT-H25",
            "KXFEDDECISION-26OCT-C25",
        )
        venue_id = _derived_markets(
            conn,
            sid,
            [
                (10, [(h0, "derived"), (h25, "excluded")]),
                (20, [(h0, "excluded"), (c25, "derived")]),
                (400, [(h0, "derived")]),
            ],
        )
        at = T + timedelta(seconds=300)
        evaluate(conn, at)
        stored = _state(conn)[5:8]
        expected = conn.execute(
            SOURCE_QUERY, {"venue": venue_id, "session": sid, "at": at, "window": 300}
        ).fetchone()
        assert stored[:2] == expected == (4, 2)
        assert stored[2] == Decimal("0.50000")
        # Pinned deliberately: the processed_at basis puts the whole batch in one later window.
        by_processed = conn.execute(
            "SELECT count(*) FROM market_derivations md WHERE md.venue_id=%s "
            "AND md.processed_at > %s - interval '300 s' AND md.processed_at <= %s",
            (venue_id, at, at),
        ).fetchone()[0]
        assert by_processed == 0 != stored[0]


# --- R-1b and R-2: fault injection with two venues (outcome B) ---------------------------------------------


class _DroppingTransport:
    """SYNTHETIC: Kalshi answers once, then times out; Polymarket keeps answering and MOVES, so a
    discrepancy from one venue's movement alone is the tempting failure (§7 R-1b)."""

    # Polymarket moves only once Kalshi has been silent for longer than the alignment window, so
    # every moved quote is one venue alone; earlier quotes AGREE. (Under load, a moved quote landing
    # inside the window of Kalshi's last real quote is a genuine two-venue comparison.)
    SILENT_BEFORE_MOVING = timedelta(seconds=1.5)

    def __init__(self, inner):
        self.inner, self.kalshi_calls, self.poly_calls = inner, 0, 0
        self.kalshi_last_ok = None

    def send(self, request):
        if "kalshi" in request.url:
            self.kalshi_calls += 1
            if self.kalshi_calls > 3:  # three books in the first cycle, then the feed drops
                raise TimeoutError
            response = self.inner.send(request)
            self.kalshi_last_ok = response.received_at
            if request.url.split("/markets/")[1].startswith("KXFEDDECISION-26OCT-H0/"):
                # Before the drop the venues AGREE on the hold bracket (Polymarket 0.83 / 0.16),
                # so any discrepancy afterwards could only come from one venue moving alone.
                from app.ingest.protocol import RawResponse

                body = {
                    "orderbook_fp": {
                        "yes_dollars": [["0.83", "50"]],
                        "no_dollars": [["0.16", "40"]],
                    }
                }
                return RawResponse(
                    200,
                    response.received_at,
                    request.url,
                    response.headers,
                    json.dumps(body).encode(),
                )
            return response
        self.poly_calls += 1
        response = self.inner.send(request)
        books = json.loads(response.body)
        silent = self.kalshi_calls > 3 and (
            response.received_at - self.kalshi_last_ok > self.SILENT_BEFORE_MOVING
        )
        if silent:
            for book in books:  # the hold Yes book climbs far from Kalshi's last quote
                if book["bids"][0]["price"] == "0.83":
                    book["bids"], book["asks"] = (
                        [{"price": "0.97", "size": "100"}],
                        [{"price": "0.98", "size": "100"}],
                    )
                elif book["bids"][0]["price"] == "0.16":
                    book["bids"], book["asks"] = (
                        [{"price": "0.02", "size": "100"}],
                        [{"price": "0.03", "size": "100"}],
                    )
        from app.ingest.protocol import RawResponse

        return RawResponse(
            200, response.received_at, request.url, response.headers, json.dumps(books).encode()
        )


def test_r1b_a_dropped_feed_goes_down_without_a_false_discrepancy(database_at, tmp_path):
    from dataclasses import replace

    from app.detector.worker import consume_batch
    from app.ingest.capture_config import parse_capture_config
    from app.ingest.controlled_mapping import load_controlled_mapping
    from app.ingest.live_capture import run_concurrent_live_session
    from app.ingest.live_runtime import _provider_runtimes
    from app.ingest.live_session import capture_config, derive_sealed_session, detector_config
    from app.ingest.payload_store import PayloadStore
    from tests.integration.test_wave2_live_session import (
        MAPPING,
        SyntheticFomcTransport,
    )
    from tests.integration.test_wave2_live_session import (
        _policy as live_policy,
    )

    url = database_at("head")
    mapping = load_controlled_mapping(MAPPING)
    now = datetime.now(UTC)
    with connect(url, autocommit=True) as conn:
        session_id = conn.execute(
            "INSERT INTO collection_sessions (state, planned_start, planned_end) "
            "VALUES ('planned', %s, %s) RETURNING id",
            (now - timedelta(seconds=1), now + timedelta(seconds=6.5)),
        ).fetchone()[0]
    policy = live_policy()
    raw = capture_config(policy, str(MAPPING), session_id, 1)
    raw["max_retries_per_request"] = 0
    config = parse_capture_config(raw)
    # Compressed SYNTHETIC health policy so a drop is observable in seconds; the real 70/140 s
    # boundaries are pinned by H-1b.
    fast = _policy("fault-injection", freshness=1, deadline=2, window=60)
    ticks = []

    def hook(point, at):
        with connect(url, autocommit=True) as conn:
            ticks.append((point, evaluate_all(conn, at, fast)))

    transport = _DroppingTransport(SyntheticFomcTransport(mapping))
    run_concurrent_live_session(
        url,
        PayloadStore(tmp_path / "blobs"),
        config=config,
        runtimes=_provider_runtimes(url, config),
        transport=transport,
        health_hook=hook,
    )
    assert transport.kalshi_calls > 3 and transport.poly_calls >= 3
    with connect(url, autocommit=True) as conn:
        kalshi_history = [r[1] for r in _events(conn, "kalshi")]
    assert "down" in kalshi_history  # the correct transition, from elapsed time
    assert any(states.get("polymarket") == "up" for _, states in ticks)

    derivation = derive_sealed_session(
        url,
        PayloadStore(tmp_path / "blobs"),
        session_id=session_id,
        mapping=mapping,
        mapping_version=1,
    )
    tight = replace(detector_config(policy, derivation), alignment_seconds=Decimal("0.75"))
    consume_batch(url, replace(tight, batch_size=500))
    with connect(url, autocommit=True) as conn:
        discrepancies = conn.execute("SELECT count(*) FROM discrepancies").fetchone()[0]
    with connect(url, autocommit=True) as conn:
        kalshi_last = conn.execute(
            "SELECT max(ms.received_ts) FROM market_snapshots ms JOIN venues v ON v.id=ms.venue_id "
            "WHERE v.slug='kalshi'"
        ).fetchone()[0]
        after_drop = conn.execute(
            "SELECT di.decision, di.decision_reason, v.slug FROM detector_inputs di "
            "JOIN market_snapshots ms ON ms.id=di.market_snapshot_id JOIN venues v ON v.id=ms.venue_id "
            "WHERE v.slug='polymarket' AND ms.received_ts - %s > interval '0.75 s' ORDER BY di.seq",
            (kalshi_last,),
        ).fetchall()
    assert discrepancies == 0  # no false discrepancy from one venue's movement alone
    assert after_drop and all(d[0] == "insufficient_coverage" for d in after_drop)
    assert {d[1] for d in after_drop} == {
        "fewer than two venue observations within the freshness/alignment policy"
    }

    # R-2: the transition is visible through the dashboard's API, not only in the database.
    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        feed_health_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        response = client.get("/api/feeds/health")
        assert_conforms("get", "/api/feeds/health", response)
        kalshi = next(v for v in response.json()["venues"] if v["venue"] == "kalshi")
    assert any("→ down (elapsed_time)" in e["event"] for e in kalshi["recent_events"])
