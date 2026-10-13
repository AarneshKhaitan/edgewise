"""Thin detector schema, anti-join claims and first-worker race (W2 §4/D-23)."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import psycopg
import pytest

from app.detector.worker import DetectorConfig, consume_batch
from app.ingest.identity import observation_identity_v2, quote_digest_v2
from tests.integration.g3a.test_0008_derivation_layer import _mapped_snapshot
from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DET-01", "DET-03", "DET-05", "PERF-03", level="foundation"),
]


def _data(url):
    with connect(url, autocommit=True) as conn:
        return _mapped_snapshot(conn)


def _open_episode(conn, scope, event, outcome, seq=1, is_live=True):
    """A valid Wave 3 episode with revision 1, so a discrepancy test isolates its own constraint."""
    episode = conn.execute(
        "INSERT INTO episodes(scope_id,event_id,canonical_outcome_id,is_live,state,opened_at,"
        "opened_seq,threshold_ref,screening_label) "
        "VALUES (%s,%s,%s,%s,'open',now(),%s,'test','experimental') RETURNING id",
        (scope, event, outcome, is_live, seq),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO episode_revisions(episode_id,revision,created_at,created_seq,reason,policy_ref,"
        "statistic) VALUES (%s,1,now(),%s,'episode_opened','test',.1)",
        (episode, seq),
    )
    return episode


@pytest.mark.req("DET-05", level="foundation")
def test_live_detector_mode_refuses_batch_derivation_before_creating_scope(database_at):
    url = database_at("head")
    derivation = _data(url)[3]

    with pytest.raises(ValueError, match="configured derivation mode"):
        consume_batch(
            url,
            DetectorConfig(
                "live-only-scope",
                derivation,
                expected_derivation_mode="live",
            ),
        )

    assert (
        _counts(
            url,
            "SELECT count(*) FROM detector_scopes WHERE derivation_id=%s AND scope_key='live-only-scope'",
            (derivation,),
        )
        == 0
    )


def test_detector_config_refuses_blank_provisional_threshold_reference(database_at):
    url = database_at("head")
    derivation = _data(url)[3]
    with pytest.raises(ValueError, match="threshold_ref"):
        consume_batch(url, DetectorConfig("blank-ref", derivation, threshold_ref=" "))


def _backlog_history(url, quotes=None):
    """A=.70/B=.50 then both=.50, with all four retained before detector processing.

    ``quotes`` overrides the schedule as (venue index, home probability, provider_ts, received_ts).
    """
    if quotes is None:
        quotes = [
            (venue, Decimal(p), None, rows.T1)
            for venue, p in ((0, ".70"), (1, ".50"), (0, ".50"), (1, ".50"))
        ]
    with connect(url, autocommit=True) as conn:
        sid = rows.new_session(conn, "active")
        providers = [rows.new_provider(conn), rows.new_provider(conn)]
        venues = [
            conn.execute("SELECT id FROM venues WHERE provider_id=%s", (pid,)).fetchone()[0]
            for pid in providers
        ]
        response_rows = []
        for i, (venue_index, *_) in enumerate(quotes):
            attempt = rows.new_attempt(conn, sid, providers[venue_index])
            rows.new_result(conn, attempt, sid, "ok")
            response = rows.new_response(conn, attempt, sid, f"retained-{i}".encode())
            response_rows.append((response, venues[venue_index], i))
        rows.advance(conn, sid, "closing")
        rows.advance(conn, sid, "draining")
        rows.advance(conn, sid, "sealed")
        derivation = conn.execute(
            "INSERT INTO session_derivations(session_id,derivation_version,mode,mapping_version,transform_version,state,started_at) "
            "VALUES (%s,1,'batch',1,1,'building',%s) RETURNING id",
            (sid, rows.T1),
        ).fetchone()[0]
        event = conn.execute(
            "INSERT INTO events(slug,description,settlement_basis,created_at) VALUES (%s,'D9 synthetic event','regulation_time',%s) RETURNING id",
            (f"d9-{sid}", rows.T1),
        ).fetchone()[0]
        outcomes = {}
        for ordinal, key in enumerate(("home", "away")):
            outcomes[key] = conn.execute(
                "INSERT INTO canonical_outcomes(event_id,slug,ordinal) VALUES (%s,%s,%s) RETURNING id",
                (event, key, ordinal),
            ).fetchone()[0]
        markets = {}
        for venue in venues:
            market = conn.execute(
                "INSERT INTO provider_markets(venue_id,provider_market_key,event_id,mapping_version,mapping_state) "
                "VALUES (%s,'match-winner',%s,1,'mapped') RETURNING id",
                (venue, event),
            ).fetchone()[0]
            markets[venue] = market
            for provider_key, key in (("H", "home"), ("A", "away")):
                conn.execute(
                    "INSERT INTO venue_outcome_map(provider_market_id,provider_outcome_key,canonical_outcome_id,event_id,mapping_version) "
                    "VALUES (%s,%s,%s,%s,1)",
                    (market, provider_key, outcomes[key], event),
                )
        snapshot_ids = []
        for response, venue, index in response_rows:
            market = markets[venue]
            conn.execute(
                "INSERT INTO response_derivations(derivation_id,session_id,poll_response_id,status,processed_at) VALUES (%s,%s,%s,'derived',%s)",
                (derivation, sid, response, rows.T1),
            )
            conn.execute(
                "INSERT INTO response_markets(derivation_id,poll_response_id,provider_market_key,venue_id,parser_version,enumerated_at,is_resp_derived) "
                "VALUES (%s,%s,'match-winner',%s,1,%s,true)",
                (derivation, response, venue, rows.T1),
            )
            conn.execute(
                "INSERT INTO market_derivations(derivation_id,poll_response_id,provider_market_id,provider_market_key,venue_id,status,processed_at,is_resp_derived) "
                "VALUES (%s,%s,%s,'match-winner',%s,'derived',%s,true)",
                (derivation, response, market, venue, rows.T1),
            )
            snapshot = conn.execute(
                "INSERT INTO market_snapshots(derivation_id,session_id,poll_response_id,provider_market_id,venue_id,provider_market_key,event_id,mapping_version,transform_version,is_derived,received_ts,provider_ts,ordering_basis,outcome_set_state,exclusion_reason) "
                "VALUES (%s,%s,%s,%s,%s,'match-winner',%s,1,1,true,%s,%s,%s,'complete',NULL) RETURNING id",
                (
                    derivation,
                    sid,
                    response,
                    market,
                    venue,
                    event,
                    quotes[index][3],
                    quotes[index][2],
                    "received_ts" if quotes[index][2] is None else "provider_ts",
                ),
            ).fetchone()[0]
            snapshot_ids.append(snapshot)
            home_probability = quotes[index][1]
            derived_values = []
            for key, provider_key, probability in (
                ("home", "H", home_probability),
                ("away", "A", 1 - home_probability),
            ):
                odds = Decimal(1) / probability
                outcome_id = outcomes[key]
                digest = quote_digest_v2(price_format="decimal", decimal_odds=odds)
                identity = observation_identity_v2(
                    venue_id=venue,
                    provider_market_key="match-winner",
                    canonical_outcome_id=outcome_id,
                    provider_ts=quotes[index][2],
                    price_format="decimal",
                    decimal_odds=odds,
                )
                observation = conn.execute(
                    "INSERT INTO venue_observations(venue_id,provider_market_key,canonical_outcome_id,provider_outcome_key,provider_ts,price_format,decimal_odds,quote_digest,identity_version,observation_identity,first_seen_response_id,first_seen_at) "
                    "VALUES (%s,'match-winner',%s,%s,%s,'decimal',%s,%s,2,%s,%s,%s) "
                    "ON CONFLICT(identity_version,observation_identity) DO NOTHING RETURNING id",
                    (
                        venue,
                        outcome_id,
                        provider_key,
                        quotes[index][2],
                        odds,
                        digest,
                        identity,
                        response,
                        rows.T1,
                    ),
                ).fetchone()
                observation_id = (
                    observation[0]
                    if observation
                    else conn.execute(
                        "SELECT id FROM venue_observations WHERE identity_version=2 AND observation_identity=%s",
                        (identity,),
                    ).fetchone()[0]
                )
                conn.execute(
                    "INSERT INTO outcome_quotes(market_snapshot_id,canonical_outcome_id,venue_observation_id,venue_id,provider_market_key,provider_market_id,provider_outcome_key,event_id) "
                    "VALUES (%s,%s,%s,%s,'match-winner',%s,%s,%s)",
                    (snapshot, outcome_id, observation_id, venue, market, provider_key, event),
                )
                derived_values.append((snapshot, outcome_id, probability))
            for snapshot_id, outcome_id, probability in derived_values:
                conn.execute(
                    "INSERT INTO derived_quotes(market_snapshot_id,canonical_outcome_id,raw_implied,overround,implied_probability,transform_version) "
                    "VALUES (%s,%s,%s,1,%s,1)",
                    (snapshot_id, outcome_id, probability, probability),
                )
    return derivation, snapshot_ids


def _counts(url, query, params):
    with connect(url, autocommit=True) as conn:
        return conn.execute(query, params).fetchone()[0]


@pytest.mark.parametrize("run_id", [None, 901])
@pytest.mark.path("47", "race")
def test_two_first_workers_create_one_scope_checkpoint_and_claim_snapshot_once(database_at, run_id):
    url = database_at("head")
    _, _, _, derivation, _, _, _, snapshot = _data(url)
    config = DetectorConfig("scope-race", derivation, run_id, batch_size=10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: consume_batch(url, config), range(2)))
    assert sorted(result["claimed"] for result in results) == [0, 1]
    scope = _counts(
        url,
        "SELECT count(*) FROM detector_scopes WHERE scope_key='scope-race' AND derivation_id=%s AND run_id IS NOT DISTINCT FROM %s",
        (derivation, run_id),
    )
    checkpoints = _counts(
        url,
        "SELECT count(*) FROM detector_checkpoints c JOIN detector_scopes s ON s.id=c.scope_id WHERE s.scope_key='scope-race' AND s.derivation_id=%s AND s.run_id IS NOT DISTINCT FROM %s",
        (derivation, run_id),
    )
    claimed = _counts(
        url, "SELECT count(*) FROM detector_inputs WHERE market_snapshot_id=%s", (snapshot,)
    )
    assert (scope, checkpoints, claimed) == (1, 1, 1)
    with connect(url, autocommit=True) as conn:
        row = conn.execute(
            "SELECT decision,seq FROM detector_inputs WHERE market_snapshot_id=%s", (snapshot,)
        ).fetchone()
        assert row == ("insufficient_coverage", 1)


@pytest.mark.req("DET-01", level="foundation")
def test_d9_backlog_preserves_qualifying_historical_pair(database_at):
    url = database_at("head")
    derivation, snapshots = _backlog_history(url)
    result = consume_batch(url, DetectorConfig("d9-backlog", derivation, batch_size=10))
    assert result["claimed"] == 4
    with connect(url, autocommit=True) as conn:
        decisions = conn.execute(
            "SELECT seq,market_snapshot_id,decision FROM detector_inputs WHERE scope_id=%s ORDER BY seq",
            (result["scope_id"],),
        ).fetchall()
        discrepancies = conn.execute(
            "SELECT id,seq,statistic,screening_label FROM discrepancies WHERE scope_id=%s ORDER BY seq",
            (result["scope_id"],),
        ).fetchall()
        compared = conn.execute(
            "SELECT dq.implied_probability FROM discrepancy_quotes dq WHERE dq.discrepancy_id=%s ORDER BY dq.implied_probability",
            (discrepancies[0][0],),
        ).fetchall()
        evidence_counts = conn.execute(
            "SELECT di.seq,count(q.market_snapshot_id) FROM detector_inputs di "
            "LEFT JOIN detector_input_quotes q USING(scope_id,seq) "
            "WHERE di.scope_id=%s GROUP BY di.seq ORDER BY di.seq",
            (result["scope_id"],),
        ).fetchall()
    assert decisions == [
        (1, snapshots[0], "insufficient_coverage"),
        (2, snapshots[1], "qualifying"),
        (3, snapshots[2], "no_discrepancy"),
        (4, snapshots[3], "no_discrepancy"),
    ]
    assert len(discrepancies) == 1
    assert discrepancies[0][1:] == (2, Decimal("0.200000000000"), "experimental")
    assert compared == [(Decimal("0.500000000000"),), (Decimal("0.700000000000"),)]
    assert evidence_counts == [(1, 2), (2, 4), (3, 4), (4, 4)]


@pytest.mark.requires_services
@pytest.mark.req("DET-01", level="foundation")
def test_d8_crash_before_commit_reclaims_without_double_counting(database_at):
    url = database_at("head")
    derivation, _ = _backlog_history(url)
    with connect(url, autocommit=True) as conn:
        conn.execute("""
          CREATE FUNCTION fail_detector_checkpoint_once() RETURNS trigger AS $$
          BEGIN RAISE EXCEPTION 'injected detector crash'; END $$ LANGUAGE plpgsql
        """)
        conn.execute("""
          CREATE TRIGGER injected_detector_crash BEFORE UPDATE ON detector_checkpoints
          FOR EACH ROW EXECUTE FUNCTION fail_detector_checkpoint_once()
        """)
    config = DetectorConfig("d8-crash", derivation, batch_size=10)
    with pytest.raises(psycopg.errors.RaiseException, match="injected detector crash"):
        consume_batch(url, config)
    with connect(url, autocommit=True) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM detector_inputs i JOIN detector_scopes s ON s.id=i.scope_id "
                "WHERE s.scope_key='d8-crash' AND s.derivation_id=%s",
                (derivation,),
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM detector_input_quotes q JOIN detector_scopes s ON s.id=q.scope_id "
                "WHERE s.scope_key='d8-crash' AND s.derivation_id=%s",
                (derivation,),
            ).fetchone()[0]
            == 0
        )
        conn.execute("DROP TRIGGER injected_detector_crash ON detector_checkpoints")
        conn.execute("DROP FUNCTION fail_detector_checkpoint_once()")
    result = consume_batch(url, config)
    assert result["claimed"] == 4
    with connect(url, autocommit=True) as conn:
        assert (
            conn.execute(
                "SELECT count(*) FROM detector_inputs WHERE scope_id=%s", (result["scope_id"],)
            ).fetchone()[0]
            == 4
        )
        assert (
            conn.execute(
                "SELECT count(*) FROM detector_input_quotes WHERE scope_id=%s",
                (result["scope_id"],),
            ).fetchone()[0]
            == 14
        )
        assert (
            conn.execute(
                "SELECT last_seq FROM detector_checkpoints WHERE scope_id=%s", (result["scope_id"],)
            ).fetchone()[0]
            == 4
        )


@pytest.mark.parametrize("threshold_ref", ["", "   ", "threshold-valid"])
@pytest.mark.requires_services
def test_threshold_ref_is_nonblank_with_positive_control(database_at, threshold_ref):
    url = database_at("head")
    derivation, snapshots = _backlog_history(url)
    with connect(url, autocommit=True) as conn:
        event, outcome = conn.execute(
            "SELECT ms.event_id,oq.canonical_outcome_id FROM market_snapshots ms "
            "JOIN outcome_quotes oq ON oq.market_snapshot_id=ms.id "
            "WHERE ms.id=%s AND oq.provider_outcome_key='H'",
            (snapshots[0],),
        ).fetchone()
        scope = conn.execute(
            "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) "
            "VALUES('threshold-check',%s,NULL,now()) RETURNING id",
            (derivation,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO detector_checkpoints(scope_id,last_seq,epoch,updated_at) VALUES(%s,0,0,now())",
            (scope,),
        )
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,claimed_at) "
            "VALUES(%s,1,%s,%s,'qualifying',now())",
            (scope, snapshots[0], derivation),
        )
        episode = _open_episode(conn, scope, event, outcome)
        sql = (
            "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,detector_method,"
            "threshold_ref,screening_label,detected_at,is_live,episode_id,episode_revision,observed_at) "
            "VALUES(%s,1,%s,%s,.1,'test',%s,'experimental',now(),true,%s,1,now())"
        )
        if threshold_ref.strip():
            conn.execute(sql, (scope, event, outcome, threshold_ref, episode))
        else:
            with pytest.raises(psycopg.errors.CheckViolation) as error:
                conn.execute(sql, (scope, event, outcome, threshold_ref, episode))
            assert error.value.diag.constraint_name == "discrepancies_threshold_ref_nonblank"


@pytest.mark.path("47", "rejection")
def test_partial_unique_indexes_separate_live_and_replay_and_reject_duplicate(database_at):
    url = database_at("head")
    _, _, _, derivation, _, _, _, _ = _data(url)
    live = DetectorConfig("partition", derivation)
    consume_batch(url, live)
    with connect(url) as conn, pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) VALUES('partition',%s,NULL,now())",
            (derivation,),
        )
    consume_batch(url, DetectorConfig("partition", derivation, 22))
    assert (
        _counts(
            url,
            "SELECT count(*) FROM detector_scopes WHERE scope_key='partition' AND derivation_id=%s",
            (derivation,),
        )
        == 2
    )


@pytest.mark.path("29", "rejection")
def test_checkpoint_cannot_advance_without_a_dense_input(database_at):
    url = database_at("head")
    _, _, _, derivation, _, _, _, _ = _data(url)
    result = consume_batch(url, DetectorConfig("dense", derivation, batch_size=1))
    with (
        connect(url) as conn,
        pytest.raises(psycopg.errors.CheckViolation, match="checkpoint must advance densely"),
    ):
        conn.execute(
            "UPDATE detector_checkpoints SET last_seq=last_seq+2,epoch=epoch+2 WHERE scope_id=%s",
            (result["scope_id"],),
        )
    with (
        connect(url) as conn,
        pytest.raises(
            psycopg.errors.CheckViolation,
            match="detector input sequence must be the next dense",
        ),
    ):
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,claimed_at) "
            "SELECT i.scope_id,c.last_seq+2,i.market_snapshot_id,i.derivation_id,'no_discrepancy',now() "
            "FROM detector_inputs i JOIN detector_checkpoints c ON c.scope_id=i.scope_id "
            "WHERE i.scope_id=%s LIMIT 1",
            (result["scope_id"],),
        )


@pytest.mark.path("36", "rejection")
def test_scope_identity_is_immutable(database_at):
    url = database_at("head")
    _, _, _, derivation, _, _, _, _ = _data(url)
    result = consume_batch(url, DetectorConfig("frozen", derivation, batch_size=1))
    with (
        connect(url) as conn,
        pytest.raises(psycopg.errors.RestrictViolation, match="detector scopes are immutable"),
    ):
        conn.execute(
            "UPDATE detector_scopes SET scope_key='changed' WHERE id=%s", (result["scope_id"],)
        )


@pytest.mark.path("30", "rejection")
def test_snapshot_claim_is_absorbed_once_and_duplicate_claim_is_refused(database_at):
    url = database_at("head")
    _, _, _, derivation, _, _, _, snapshot = _data(url)
    result = consume_batch(url, DetectorConfig("claim-once", derivation, batch_size=1))
    assert result["claimed"] == 1
    with (
        connect(url) as conn,
        pytest.raises(
            psycopg.errors.UniqueViolation, match="detector_inputs_scope_id_market_snapshot_id_key"
        ),
    ):
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,claimed_at) "
            "VALUES (%s,2,%s,%s,'no_discrepancy',now())",
            (result["scope_id"], snapshot, derivation),
        )


@pytest.mark.path("34", "rejection")
def test_detector_input_cannot_pair_other_derivation_with_snapshot(database_at):
    url = database_at("head")
    _, _, _, derivation_a, _, _, _, _ = _data(url)
    _, _, _, _, _, _, _, snapshot_b = _data(url)
    result = consume_batch(url, DetectorConfig("provenance", derivation_a, batch_size=0 + 1))
    with (
        connect(url) as conn,
        pytest.raises(
            psycopg.errors.ForeignKeyViolation,
            match="detector_inputs_market_snapshot_id_derivation_id_fkey",
        ),
    ):
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,claimed_at) "
            "VALUES (%s,2,%s,%s,'no_discrepancy',now())",
            (result["scope_id"], snapshot_b, derivation_a),
        )


@pytest.mark.path("41", "rejection")
def test_discrepancy_requires_a_recorded_detector_input(database_at):
    url = database_at("head")
    _, _, _, derivation, event, _, outcomes, _ = _data(url)
    result = consume_batch(url, DetectorConfig("input-fk", derivation, batch_size=1))
    with (
        connect(url) as conn,
        pytest.raises(psycopg.errors.ForeignKeyViolation, match="discrepancies_scope_id_seq_fkey"),
    ):
        episode = _open_episode(conn, result["scope_id"], event, outcomes["home"])
        conn.execute(
            "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,detector_method,threshold_ref,screening_label,detected_at,is_live,episode_id,episode_revision,observed_at) "
            "VALUES (%s,2,%s,%s,.1,'test','test','experimental',now(),true,%s,1,now())",
            (result["scope_id"], event, outcomes["home"], episode),
        )


@pytest.mark.path("43", "rejection")
def test_discrepancy_mode_must_match_scope_mode(database_at):
    url = database_at("head")
    _, _, _, derivation, event, _, outcomes, _ = _data(url)
    result = consume_batch(url, DetectorConfig("mode-fk", derivation, batch_size=1))
    with (
        connect(url) as conn,
        pytest.raises(
            psycopg.errors.ForeignKeyViolation, match="discrepancies_scope_id_is_live_fkey"
        ),
    ):
        episode = _open_episode(conn, result["scope_id"], event, outcomes["home"])
        conn.execute(
            "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,detector_method,threshold_ref,screening_label,detected_at,is_live,episode_id,episode_revision,observed_at) "
            "VALUES (%s,1,%s,%s,.1,'test','test','experimental',now(),false,%s,1,now())",
            (result["scope_id"], event, outcomes["home"], episode),
        )


@pytest.mark.requires_services
@pytest.mark.req("DET-01", level="foundation")
def test_late_old_provider_time_snapshot_is_found_after_prior_pass(database_at):
    url = database_at("head")
    sid, first_response, venue, derivation, event, market, _, first_snapshot = (
        _make_data_with_second_response(url)
    )
    config = DetectorConfig("late-arrival", derivation, batch_size=10)
    first = consume_batch(url, config)
    assert first["claimed"] == 1
    with connect(url, autocommit=True) as conn:
        second_response = conn.execute(
            "SELECT id FROM poll_responses WHERE session_id=%s AND id<>%s", (sid, first_response)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO response_derivations(derivation_id,session_id,poll_response_id,status,processed_at) "
            "VALUES (%s,%s,%s,'derived',%s)",
            (derivation, sid, second_response, rows.T1),
        )
        conn.execute(
            "INSERT INTO response_markets(derivation_id,poll_response_id,provider_market_key,venue_id,parser_version,enumerated_at,is_resp_derived) "
            "VALUES (%s,%s,'match-winner',%s,1,%s,true)",
            (derivation, second_response, venue, rows.T1),
        )
        conn.execute(
            "INSERT INTO market_derivations(derivation_id,poll_response_id,provider_market_id,provider_market_key,venue_id,status,processed_at,is_resp_derived) "
            "VALUES (%s,%s,%s,'match-winner',%s,'derived',%s,true)",
            (derivation, second_response, market, venue, rows.T1),
        )
        late_snapshot = conn.execute(
            "INSERT INTO market_snapshots(derivation_id,session_id,poll_response_id,provider_market_id,venue_id,provider_market_key,event_id,mapping_version,transform_version,is_derived,received_ts,provider_ts,ordering_basis,outcome_set_state,exclusion_reason) "
            "VALUES (%s,%s,%s,%s,%s,'match-winner',%s,1,1,true,%s,%s,'provider_ts','complete',NULL) RETURNING id",
            (
                derivation,
                sid,
                second_response,
                market,
                venue,
                event,
                rows.T2,
                "2026-10-09T07:00:00Z",
            ),
        ).fetchone()[0]
    second = consume_batch(url, config)
    assert second["claimed"] == 1 and second["last_seq"] == 2
    assert late_snapshot > first_snapshot
    assert (
        _counts(
            url,
            "SELECT count(*) FROM detector_inputs WHERE market_snapshot_id=%s",
            (late_snapshot,),
        )
        == 1
    )


def _make_data_with_second_response(url):
    with connect(url, autocommit=True) as conn:
        return _mapped_snapshot(conn, second_response=True)


def test_delayed_older_provider_quote_is_processed_but_newer_quote_stays_the_comparison(
    database_at,
):
    """A late-arriving quote with an older provider time is retained and claimed, yet the
    comparison keeps each venue's newest quote by the approved order key, not by claim order."""
    from datetime import UTC, datetime

    url = database_at("head")
    newer, older = (
        datetime(2026, 10, 9, 9, 0, 10, tzinfo=UTC),
        datetime(2026, 10, 9, 9, 0, tzinfo=UTC),
    )
    derivation, snapshots = _backlog_history(
        url,
        [
            (0, Decimal(".70"), newer, datetime(2026, 10, 9, 9, 0, 11, tzinfo=UTC)),
            (1, Decimal(".70"), newer, datetime(2026, 10, 9, 9, 0, 11, tzinfo=UTC)),
            # Venue A again, received last but carrying an older provider timestamp.
            (0, Decimal(".50"), older, datetime(2026, 10, 9, 9, 0, 30, tzinfo=UTC)),
        ],
    )
    newer_a, _, delayed_a = snapshots
    assert delayed_a > newer_a  # claimed after the newer quote
    result = consume_batch(url, DetectorConfig("order-key", derivation, batch_size=10))
    assert result["claimed"] == 3 and result["last_seq"] == 3
    with connect(url, autocommit=True) as conn:
        decision = conn.execute(
            "SELECT di.seq, di.decision FROM detector_inputs di WHERE di.market_snapshot_id=%s",
            (delayed_a,),
        ).fetchone()
        compared = {
            row[0]
            for row in conn.execute(
                "SELECT q.market_snapshot_id FROM detector_inputs di "
                "JOIN detector_input_quotes q ON q.scope_id=di.scope_id AND q.seq=di.seq "
                "WHERE di.market_snapshot_id=%s",
                (delayed_a,),
            ).fetchall()
        }
        discrepancies = conn.execute(
            "SELECT count(*) FROM discrepancies d JOIN detector_scopes s ON s.id=d.scope_id "
            "WHERE s.scope_key='order-key' AND s.derivation_id=%s",
            (derivation,),
        ).fetchone()[0]
    # Retained and processed: the delayed snapshot has its own durable detector input.
    assert decision == (3, "no_discrepancy")
    # The comparison used venue A's newer quote (.70), not the delayed older one (.50).
    assert newer_a in compared and delayed_a not in compared
    assert discrepancies == 0
