"""Wave 3 episode criteria E-2 to E-6, E-8 to E-10, E-14 and paths 51-55, 61, 62, 64-67, 70.

Every rejection is a pair: the refusal on a fresh parent row, asserting WHICH constraint or
trigger fired, and the acceptance case proving the refusal was the right one (§13).
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier

import psycopg
import pytest

from app.detector.episodes import (
    ScopeNotDrained,
    apply_episode_decision,
    finalize_scope,
)
from app.detector.worker import DetectorConfig, consume_batch
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DET-01", "DET-02", "VAL-02", "BR-05", "PROC-03", level="foundation"),
]

T0 = datetime(2026, 10, 9, 9, 0, tzinfo=UTC)
CLOSED = psycopg.errors.ObjectNotInPrerequisiteState
THRESHOLD = Decimal("0.05")


def _rows(event, quotes: dict) -> list[tuple]:
    """Comparison rows ``(outcome, event, venue, snapshot, p, provider_ts, received_ts)``:
    ``quotes`` maps an outcome to its probabilities, one per distinct venue (ids 1, 2, ...)."""
    return [
        (outcome, event, venue, 1000 + venue, Decimal(p), None, T0)
        for outcome, probabilities in quotes.items()
        for venue, p in enumerate(probabilities, start=1)
    ]


IMMUTABLE = psycopg.errors.RestrictViolation


def _at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def _event_outcomes(conn, snapshot):
    rows = conn.execute(
        "SELECT ms.event_id, co.slug, co.id FROM market_snapshots ms "
        "JOIN canonical_outcomes co ON co.event_id = ms.event_id WHERE ms.id = %s",
        (snapshot,),
    ).fetchall()
    return rows[0][0], {slug: oid for _, slug, oid in rows}


def _scope(conn, derivation, key, run_id=None):
    scope = conn.execute(
        "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) "
        "VALUES (%s,%s,%s,now()) RETURNING id",
        (key, derivation, run_id),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO detector_checkpoints(scope_id,last_seq,epoch,updated_at) VALUES (%s,0,0,now())",
        (scope,),
    )
    return scope


def _input(conn, scope, seq, snapshot, derivation, decision="qualifying"):
    reason = "test" if decision in ("insufficient_coverage", "detection_error") else None
    conn.execute(
        "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,"
        "decision_reason,claimed_at) VALUES (%s,%s,%s,%s,%s,%s,now())",
        (scope, seq, snapshot, derivation, decision, reason),
    )
    conn.execute(
        "UPDATE detector_checkpoints SET last_seq=%s, epoch=epoch+1, updated_at=now() "
        "WHERE scope_id=%s",
        (seq, scope),
    )


def _episode(conn, scope, event, outcome, *, is_live=True, seq=1):
    episode = conn.execute(
        "INSERT INTO episodes(scope_id,event_id,canonical_outcome_id,is_live,state,opened_at,"
        "opened_seq,threshold_ref,screening_label) "
        "VALUES (%s,%s,%s,%s,'open',now(),%s,'test','experimental') RETURNING id",
        (scope, event, outcome, is_live, seq),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO episode_revisions(episode_id,revision,created_at,created_seq,reason,"
        "policy_ref,statistic) VALUES (%s,1,now(),%s,'episode_opened','test',.2)",
        (episode, seq),
    )
    return episode


def _close(conn, episode, seq=1, reason="scope_finalized"):
    conn.execute(
        "UPDATE episodes SET state='closed', closed_at=opened_at, closed_seq=%s, close_reason=%s "
        "WHERE id=%s",
        (seq, reason, episode),
    )


def _discrepancy(conn, scope, seq, event, outcome, episode, revision=1, is_live=True):
    return conn.execute(
        "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,"
        "detector_method,threshold_ref,screening_label,detected_at,is_live,episode_id,"
        "episode_revision,observed_at) VALUES (%s,%s,%s,%s,.2,'test','test','experimental',now(),"
        "%s,%s,%s,now()) "
        "RETURNING id",
        (scope, seq, event, outcome, is_live, episode, revision),
    ).fetchone()[0]


@pytest.fixture
def world(database_at):
    """A fresh database with one synthetic derivation; tests take fresh parents from it."""
    url = database_at("head")
    derivation, snapshots = _backlog_history(url)
    with connect(url, autocommit=True) as conn:
        event, outcomes = _event_outcomes(conn, snapshots[0])
    return url, derivation, snapshots, event, outcomes


def _decisions(conn, scope):
    return [
        r[0]
        for r in conn.execute(
            "SELECT decision FROM detector_inputs WHERE scope_id=%s ORDER BY seq", (scope,)
        ).fetchall()
    ]


# --- E-2 to E-6: the close rule and revisions --------------------------------------------------------------


def test_e2_detection_error_does_not_advance_the_close_counter(world):
    url, derivation, _, event, outcomes = world
    best = (Decimal(".2"), outcomes["home"], event, [])
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "e2")
        kwargs = {
            "scope_id": scope,
            "is_live": True,
            "snapshot_event_id": event,
            "threshold_ref": "t",
            "threshold": THRESHOLD,
            "comparison_rows": _rows(event, {outcomes["home"]: (".50", ".51")}),
        }
        sequence = ["qualifying", "no_discrepancy", "no_discrepancy", "detection_error"]
        for seq, decision in enumerate(sequence, start=1):
            apply_episode_decision(
                conn, decision=decision, seq=seq, best=best, stamp=_at(seq), **kwargs
            )
        assert conn.execute(
            "SELECT state, consecutive_below FROM episodes WHERE scope_id=%s", (scope,)
        ).fetchone() == ("open", 2)
        apply_episode_decision(
            conn, decision="no_discrepancy", seq=5, best=None, stamp=_at(5), **kwargs
        )
        assert conn.execute(
            "SELECT state, closed_seq, close_reason FROM episodes WHERE scope_id=%s", (scope,)
        ).fetchone() == ("closed", 5, "below_threshold_three_cycles")


def test_e3_three_comparable_below_threshold_decisions_close_and_two_do_not(world):
    url, derivation, _, event, outcomes = world
    best = (Decimal(".2"), outcomes["home"], event, [])
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "e3")
        kwargs = {
            "scope_id": scope,
            "is_live": True,
            "snapshot_event_id": event,
            "threshold_ref": "t",
            "threshold": THRESHOLD,
            "comparison_rows": _rows(event, {outcomes["home"]: (".50", ".51")}),
        }
        apply_episode_decision(
            conn, decision="qualifying", seq=1, best=best, stamp=_at(1), **kwargs
        )
        for seq in (2, 3):
            apply_episode_decision(
                conn, decision="no_discrepancy", seq=seq, best=None, stamp=_at(seq), **kwargs
            )
        assert conn.execute(
            "SELECT state FROM episodes WHERE scope_id=%s", (scope,)
        ).fetchone() == ("open",)
        apply_episode_decision(
            conn, decision="no_discrepancy", seq=4, best=None, stamp=_at(4), **kwargs
        )
        assert conn.execute(
            "SELECT state, close_reason FROM episodes WHERE scope_id=%s", (scope,)
        ).fetchone() == ("closed", "below_threshold_three_cycles")


@pytest.mark.path("52", "rejection")
def test_e4_a_later_qualifying_decision_opens_a_new_episode_and_closed_never_reopens(world):
    url, derivation, _, event, outcomes = world
    best = (Decimal(".2"), outcomes["home"], event, [])
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "e4")
        kwargs = {
            "scope_id": scope,
            "is_live": True,
            "snapshot_event_id": event,
            "threshold_ref": "t",
            "threshold": THRESHOLD,
            "comparison_rows": _rows(event, {outcomes["home"]: (".50", ".51")}),
        }
        apply_episode_decision(
            conn, decision="qualifying", seq=1, best=best, stamp=_at(1), **kwargs
        )
        for seq in (2, 3, 4):
            apply_episode_decision(
                conn, decision="no_discrepancy", seq=seq, best=None, stamp=_at(seq), **kwargs
            )
        apply_episode_decision(
            conn, decision="qualifying", seq=5, best=best, stamp=_at(5), **kwargs
        )
        episodes = conn.execute(
            "SELECT id, opened_seq, state FROM episodes WHERE scope_id=%s ORDER BY opened_seq",
            (scope,),
        ).fetchall()
        assert [(o, s) for _, o, s in episodes] == [(1, "closed"), (5, "open")]
        with pytest.raises(CLOSED, match="is closed and immutable"):
            conn.execute(
                "UPDATE episodes SET state='open', closed_at=NULL, closed_seq=NULL, "
                "close_reason=NULL WHERE id=%s",
                (episodes[0][0],),
            )
        # Acceptance: the OPEN episode's counter may still change.
        conn.execute("UPDATE episodes SET consecutive_below = 1 WHERE id=%s", (episodes[1][0],))


def test_e5_many_qualifying_discrepancies_share_one_revision(database_at):
    url = database_at("head")
    quotes = [
        (0, Decimal(".70"), None, _at(0)),
        (1, Decimal(".50"), None, _at(1)),
        (0, Decimal(".75"), None, _at(2)),
        (1, Decimal(".50"), None, _at(3)),
    ]
    derivation, _ = _backlog_history(url, quotes)
    result = consume_batch(url, DetectorConfig("e5", derivation, batch_size=10))
    with connect(url, autocommit=True) as conn:
        assert _decisions(conn, result["scope_id"]) == [
            "insufficient_coverage",
            "qualifying",
            "qualifying",
            "qualifying",
        ]
        assert conn.execute(
            "SELECT count(*) FROM episodes WHERE scope_id=%s", (result["scope_id"],)
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*) FROM episode_revisions r JOIN episodes e ON e.id=r.episode_id "
            "WHERE e.scope_id=%s",
            (result["scope_id"],),
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT count(*), count(DISTINCT episode_id), max(episode_revision) "
            "FROM discrepancies WHERE scope_id=%s",
            (result["scope_id"],),
        ).fetchone() == (3, 1, 1)


@pytest.mark.path("67", "rejection")
def test_e6_a_discrepancy_needs_an_existing_revision(world):
    url, derivation, snapshots, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "e6")
        episode = _episode(conn, scope, event, outcomes["home"])
        _input(conn, scope, 1, snapshots[0], derivation)
        _input(conn, scope, 2, snapshots[1], derivation)
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as refused:
            _discrepancy(conn, scope, 2, event, outcomes["home"], episode, revision=2)
        assert refused.value.diag.constraint_name == "fk_discrepancies_episode_revision"
        assert _discrepancy(conn, scope, 1, event, outcomes["home"], episode, revision=1)


# --- E-8: each path refuses and the permitted case is accepted --------------------------------------------


@pytest.mark.path("51", "rejection")
def test_path_51_one_open_episode_per_scope_event_outcome(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "p51")
        first = _episode(conn, scope, event, outcomes["home"])
        with pytest.raises(psycopg.errors.UniqueViolation) as refused:
            _episode(conn, scope, event, outcomes["home"], seq=2)
        assert refused.value.diag.constraint_name == "uq_open_episode"
        _close(conn, first)
        assert _episode(conn, scope, event, outcomes["home"], seq=2)


@pytest.mark.path("52", "race")
def test_path_52_concurrent_close_then_update_is_refused(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        episode = _episode(conn, _scope(conn, derivation, "p52"), event, outcomes["home"])
    barrier = Barrier(2)

    def closer():
        with connect(url) as conn, conn.transaction():
            _close(conn, episode)
            barrier.wait(timeout=10)
        return "closed"

    def updater():
        barrier.wait(timeout=10)
        try:
            with connect(url) as conn, conn.transaction():
                conn.execute(
                    "UPDATE episodes SET consecutive_below = consecutive_below + 1 WHERE id=%s",
                    (episode,),
                )
            return "updated"
        except CLOSED:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes_ = [f.result(timeout=30) for f in (pool.submit(closer), pool.submit(updater))]
    assert outcomes_[0] == "closed"
    with connect(url, autocommit=True) as conn:
        state, below = conn.execute(
            "SELECT state, consecutive_below FROM episodes WHERE id=%s", (episode,)
        ).fetchone()
    # Either the update won before the close committed (and is preserved), or it was refused
    # after: never a write to a closed episode.
    assert state == "closed"
    assert (outcomes_[1], below) in {("refused", 0), ("updated", 1)}


@pytest.mark.path("53", "rejection")
def test_path_53_episodes_cannot_be_deleted(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        episode = _episode(conn, _scope(conn, derivation, "p53"), event, outcomes["home"])
        with pytest.raises(IMMUTABLE, match="episodes cannot be deleted"):
            conn.execute("DELETE FROM episodes WHERE id=%s", (episode,))
        assert conn.execute("SELECT count(*) FROM episodes WHERE id=%s", (episode,)).fetchone() == (
            1,
        )


@pytest.mark.path("54", "rejection")
def test_path_54_identity_columns_are_frozen_while_counters_move(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        episode = _episode(conn, _scope(conn, derivation, "p54"), event, outcomes["home"])
        for change in ("opened_seq = opened_seq + 1", "opened_at = opened_at + interval '1 s'"):
            with pytest.raises(IMMUTABLE, match="identity columns are immutable"):
                conn.execute(f"UPDATE episodes SET {change} WHERE id=%s", (episode,))
        conn.execute("UPDATE episodes SET consecutive_below = 2 WHERE id=%s", (episode,))
        assert conn.execute(
            "SELECT consecutive_below FROM episodes WHERE id=%s", (episode,)
        ).fetchone() == (2,)


@pytest.mark.path("55", "rejection")
def test_path_55_a_discrepancy_cannot_cite_another_scopes_episode(world):
    url, derivation, snapshots, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        mine, other = _scope(conn, derivation, "p55a"), _scope(conn, derivation, "p55b")
        foreign = _episode(conn, other, event, outcomes["home"])
        own = _episode(conn, mine, event, outcomes["home"])
        _input(conn, mine, 1, snapshots[0], derivation)
        _input(conn, mine, 2, snapshots[1], derivation)
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as refused:
            _discrepancy(conn, mine, 1, event, outcomes["home"], foreign)
        assert refused.value.diag.constraint_name == "fk_discrepancies_episode_scope"
        assert _discrepancy(conn, mine, 2, event, outcomes["home"], own)


@pytest.mark.path("61", "rejection")
@pytest.mark.parametrize(
    ("update", "constraint"),
    [
        (
            "state='closed', closed_at=opened_at, closed_seq=opened_seq",
            "episodes_close_reason_matches_state",
        ),
        (
            "state='closed', closed_seq=opened_seq, close_reason='scope_finalized'",
            "episodes_closed_at_matches_state",
        ),
        (
            "state='closed', closed_at=opened_at, close_reason='scope_finalized'",
            "episodes_closed_seq_matches_state",
        ),
        (
            "state='closed', closed_at=opened_at, closed_seq=opened_seq, close_reason='session_sealed'",
            "episodes_close_reason_listed",
        ),
    ],
)
def test_path_61_state_and_close_fields_agree(world, update, constraint):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        episode = _episode(
            conn, _scope(conn, derivation, f"p61-{constraint}"), event, outcomes["home"]
        )
        with pytest.raises(psycopg.errors.CheckViolation) as refused:
            conn.execute(f"UPDATE episodes SET {update} WHERE id=%s", (episode,))
        assert refused.value.diag.constraint_name == constraint
        _close(conn, episode, reason="below_threshold_three_cycles")
        assert conn.execute("SELECT state FROM episodes WHERE id=%s", (episode,)).fetchone() == (
            "closed",
        )


@pytest.mark.path("62", "rejection")
def test_path_62_episode_mode_follows_its_scope(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        replay = _scope(conn, derivation, "p62", run_id=7)
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as refused:
            _episode(conn, replay, event, outcomes["home"], is_live=True)
        assert refused.value.diag.constraint_name == "episodes_scope_id_is_live_fkey"
        assert _episode(conn, replay, event, outcomes["home"], is_live=False)


@pytest.mark.path("65", "rejection")
def test_path_65_revisions_and_finalizations_are_append_only(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "p65")
        episode = _episode(conn, scope, event, outcomes["home"])
        conn.execute("INSERT INTO detector_scope_finalizations VALUES (%s, now(), 0, 0)", (scope,))
        for sql, args in (
            ("UPDATE episode_revisions SET statistic=.9 WHERE episode_id=%s", (episode,)),
            ("DELETE FROM episode_revisions WHERE episode_id=%s", (episode,)),
            (
                "UPDATE detector_scope_finalizations SET episodes_closed=1 WHERE scope_id=%s",
                (scope,),
            ),
            ("DELETE FROM detector_scope_finalizations WHERE scope_id=%s", (scope,)),
        ):
            with pytest.raises(IMMUTABLE, match="append-only"):
                conn.execute(sql, args)
        assert conn.execute(
            "SELECT count(*) FROM episode_revisions WHERE episode_id=%s", (episode,)
        ).fetchone() == (1,)


@pytest.mark.path("66", "rejection")
def test_path_66_revision_one_is_the_opening_and_only_it(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "p66")
        bare = conn.execute(
            "INSERT INTO episodes(scope_id,event_id,canonical_outcome_id,is_live,state,opened_at,"
            "opened_seq,threshold_ref,screening_label) VALUES (%s,%s,%s,true,'open',now(),1,'t',"
            "'experimental') RETURNING id",
            (scope, event, outcomes["home"]),
        ).fetchone()[0]
        for revision, reason in ((1, "material_change"), (2, "episode_opened")):
            with pytest.raises(psycopg.errors.CheckViolation) as refused:
                conn.execute(
                    "INSERT INTO episode_revisions VALUES (%s,%s,now(),1,%s,'p',.1)",
                    (bare, revision, reason),
                )
            assert refused.value.diag.constraint_name == "episode_revisions_first_is_opening"
        conn.execute(
            "INSERT INTO episode_revisions VALUES (%s,1,now(),1,'episode_opened','p',.1)", (bare,)
        )
        conn.execute(
            "INSERT INTO episode_revisions VALUES (%s,2,now(),2,'material_change','p',.1)", (bare,)
        )


@pytest.mark.path("70", "rejection")
def test_e14_path_70_an_episode_outcome_must_belong_to_its_event(database_at):
    url = database_at("head")
    derivation, snapshots = _backlog_history(url)
    _, other_snapshots = _backlog_history(url)
    with connect(url, autocommit=True) as conn:
        event, outcomes = _event_outcomes(conn, snapshots[0])
        other_event, other_outcomes = _event_outcomes(conn, other_snapshots[0])
        assert event != other_event
        scope = _scope(conn, derivation, "p70")
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as refused:
            _episode(conn, scope, event, other_outcomes["home"])
        assert refused.value.diag.constraint_name == "episodes_canonical_outcome_id_event_id_fkey"
        assert _episode(conn, scope, event, outcomes["home"])


# --- E-9 and E-10: finalization ----------------------------------------------------------------------------


def test_e9_finalization_closes_residual_episodes_after_the_drain_assertion(database_at):
    url = database_at("head")
    quotes = [(0, Decimal(".70"), None, _at(0)), (1, Decimal(".50"), None, _at(1))]
    derivation, _ = _backlog_history(url, quotes)
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "e9")
    # Refused while a snapshot is unprocessed.
    with connect(url) as conn, pytest.raises(ScopeNotDrained), conn.transaction():
        finalize_scope(conn, scope_id=scope, stamp=_at(10))
    result = consume_batch(url, DetectorConfig("e9", derivation, batch_size=10))
    assert result["scope_id"] == scope
    with connect(url) as conn, conn.transaction():
        assert finalize_scope(conn, scope_id=scope, stamp=_at(10)) == 1
    with connect(url, autocommit=True) as conn:
        assert conn.execute(
            "SELECT state, close_reason, closed_seq FROM episodes WHERE scope_id=%s", (scope,)
        ).fetchone() == ("closed", "scope_finalized", 2)
        assert conn.execute(
            "SELECT last_seq_at_finalize, episodes_closed FROM detector_scope_finalizations "
            "WHERE scope_id=%s",
            (scope,),
        ).fetchone() == (2, 1)


@pytest.mark.path("64", "rejection")
def test_path_64_no_detector_input_after_finalization(world):
    url, derivation, snapshots, _, _ = world
    with connect(url, autocommit=True) as conn:
        scope = _scope(conn, derivation, "p64")
        _input(conn, scope, 1, snapshots[0], derivation)  # accepted before finalization
        conn.execute("INSERT INTO detector_scope_finalizations VALUES (%s, now(), 1, 0)", (scope,))
        with pytest.raises(CLOSED, match="is finalized"):
            _input(conn, scope, 2, snapshots[1], derivation)
        assert conn.execute(
            "SELECT count(*) FROM detector_inputs WHERE scope_id=%s", (scope,)
        ).fetchone() == (1,)


def _race_once(url, derivation, scope):
    barrier = Barrier(2)

    def finalizer():
        barrier.wait(timeout=10)
        try:
            with connect(url) as conn, conn.transaction():
                finalize_scope(conn, scope_id=scope, stamp=datetime.now(UTC))
            return "finalized"
        except ScopeNotDrained:
            return "refused"

    def detector():
        barrier.wait(timeout=10)
        try:
            return consume_batch(url, DetectorConfig("e10", derivation, batch_size=10))["claimed"]
        except CLOSED:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f, d = pool.submit(finalizer), pool.submit(detector)
        return f.result(timeout=30), d.result(timeout=30)


@pytest.mark.path("64", "race")
def test_e10_finalizer_and_detector_race_yields_one_consistent_outcome(database_at):
    for attempt in range(3):
        url = database_at("head")
        derivation, snapshots = _backlog_history(url)
        with connect(url, autocommit=True) as conn:
            scope = _scope(conn, derivation, "e10")
        outcome = _race_once(url, derivation, scope)
        with connect(url, autocommit=True) as conn:
            finalized = conn.execute(
                "SELECT count(*) FROM detector_scope_finalizations WHERE scope_id=%s", (scope,)
            ).fetchone()[0]
            inputs = conn.execute(
                "SELECT count(*) FROM detector_inputs WHERE scope_id=%s", (scope,)
            ).fetchone()[0]
        # One outcome either way: the finalizer won the checkpoint lock, saw unprocessed
        # snapshots and refused; or the detector claimed everything first and the finalizer
        # then finalized a drained scope. Never a finalized scope with unclaimed snapshots.
        assert outcome in {("refused", len(snapshots)), ("finalized", len(snapshots))}, (
            attempt,
            outcome,
        )
        assert inputs == len(snapshots)
        assert finalized == (1 if outcome[0] == "finalized" else 0)
        if not finalized:
            with connect(url) as conn, conn.transaction():
                finalize_scope(conn, scope_id=scope, stamp=datetime.now(UTC))
        with connect(url, autocommit=True) as conn, pytest.raises(CLOSED, match="is finalized"):
            _input(conn, scope, len(snapshots) + 1, snapshots[0], derivation)


# --- Outcome-specific closure (follow-up) -------------------------------------------------------------------


def test_comparable_below_outcomes_needs_two_venues_and_a_below_threshold_range():
    from app.detector.episodes import comparable_below_outcomes

    rows = _rows(7, {1: (".50",), 2: (".50", ".52"), 3: (".40", ".60")})
    assert comparable_below_outcomes(rows, THRESHOLD) == {2}  # 1: one venue; 3: above threshold
    # The same venue twice is still one venue.
    same = [(4, 7, 1, 1, Decimal(".5"), None, T0), (4, 7, 1, 2, Decimal(".5"), None, T0)]
    assert comparable_below_outcomes(same, THRESHOLD) == set()


def _two_open_episodes(conn, derivation, event, outcomes, key):
    scope = _scope(conn, derivation, key)
    kwargs = {"scope_id": scope, "is_live": True, "snapshot_event_id": event, "threshold_ref": "t"}
    for seq, outcome in ((1, outcomes["home"]), (2, outcomes["away"])):
        apply_episode_decision(
            conn,
            decision="qualifying",
            seq=seq,
            best=(Decimal(".2"), outcome, event, []),
            stamp=_at(seq),
            **kwargs,
        )
    return scope, kwargs


def _episode_state(conn, scope, outcome):
    return conn.execute(
        "SELECT state, consecutive_below FROM episodes WHERE scope_id=%s AND canonical_outcome_id=%s",
        (scope, outcome),
    ).fetchone()


def test_an_outcome_without_its_own_coverage_does_not_advance_on_another_outcomes_evidence(world):
    """P0 regression: A has one eligible venue; B, in the same event, is comparable and below
    threshold. The event-level decision may be no_discrepancy, but A's counter must not move."""
    url, derivation, _, event, outcomes = world
    a, b = outcomes["home"], outcomes["away"]
    with connect(url, autocommit=True) as conn:
        scope, kwargs = _two_open_episodes(conn, derivation, event, outcomes, "p0-regression")
        rows = _rows(event, {a: (".50",), b: (".50", ".51")})
        for seq in (3, 4, 5):  # three cycles: enough to close A if it were (wrongly) advanced
            apply_episode_decision(
                conn,
                decision="no_discrepancy",
                seq=seq,
                best=None,
                stamp=_at(seq),
                comparison_rows=rows,
                threshold=THRESHOLD,
                **kwargs,
            )
        assert _episode_state(conn, scope, a) == ("open", 0)  # insufficient for A: unchanged
        assert _episode_state(conn, scope, b) == ("closed", 3)  # B's own evidence closed B


def test_a_comparable_below_threshold_outcome_advances_its_own_episode(world):
    url, derivation, _, event, outcomes = world
    a, b = outcomes["home"], outcomes["away"]
    with connect(url, autocommit=True) as conn:
        scope, kwargs = _two_open_episodes(conn, derivation, event, outcomes, "p0-positive")
        apply_episode_decision(
            conn,
            decision="no_discrepancy",
            seq=3,
            best=None,
            stamp=_at(3),
            comparison_rows=_rows(event, {a: (".50", ".52"), b: (".50",)}),
            threshold=THRESHOLD,
            **kwargs,
        )
        assert _episode_state(conn, scope, a) == ("open", 1)
        assert _episode_state(conn, scope, b) == ("open", 0)
        # A qualifying decision resets its own outcome and advances nothing else.
        apply_episode_decision(
            conn,
            decision="qualifying",
            seq=4,
            best=(Decimal(".2"), b, event, []),
            stamp=_at(4),
            **kwargs,
        )
        assert _episode_state(conn, scope, a) == ("open", 1)


def test_no_discrepancy_without_its_threshold_is_refused(world):
    url, derivation, _, event, outcomes = world
    with connect(url, autocommit=True) as conn, pytest.raises(ValueError, match="threshold"):
        apply_episode_decision(
            conn,
            decision="no_discrepancy",
            scope_id=_scope(conn, derivation, "no-threshold"),
            is_live=True,
            seq=1,
            snapshot_event_id=event,
            best=None,
            stamp=_at(1),
            threshold_ref="t",
            comparison_rows=_rows(event, {outcomes["home"]: (".5", ".5")}),
        )


# --- Idempotent finalization (follow-up) --------------------------------------------------------------------


def test_finalizing_twice_is_safe_and_changes_nothing(database_at):
    url = database_at("head")
    quotes = [(0, Decimal(".70"), None, _at(0)), (1, Decimal(".50"), None, _at(1))]
    derivation, snapshots = _backlog_history(url, quotes)
    result = consume_batch(url, DetectorConfig("twice", derivation, batch_size=10))
    scope = result["scope_id"]

    def snapshot_of_state():
        with connect(url, autocommit=True) as conn:
            return (
                conn.execute(
                    "SELECT id, state, closed_at, closed_seq, close_reason, consecutive_below "
                    "FROM episodes WHERE scope_id=%s ORDER BY id",
                    (scope,),
                ).fetchall(),
                conn.execute(
                    "SELECT scope_id, finalized_at, last_seq_at_finalize, episodes_closed "
                    "FROM detector_scope_finalizations WHERE scope_id=%s",
                    (scope,),
                ).fetchall(),
                conn.execute(
                    "SELECT count(*), max(episode_id) FROM discrepancies WHERE scope_id=%s",
                    (scope,),
                ).fetchone(),
            )

    with connect(url) as conn, conn.transaction():
        first = finalize_scope(conn, scope_id=scope, stamp=_at(10))
    after_first = snapshot_of_state()
    with connect(url) as conn, conn.transaction():
        second = finalize_scope(conn, scope_id=scope, stamp=_at(20))  # no exception
    assert first == second == 1
    assert snapshot_of_state() == after_first  # one row, episodes and provenance unchanged
    episodes, finalizations, discrepancies = after_first
    assert len(finalizations) == 1 and finalizations[0][1] == _at(10)
    assert [e[1:5] for e in episodes] == [("closed", episodes[0][2], 2, "scope_finalized")]
    assert discrepancies[0] == 1 and discrepancies[1] == episodes[0][0]
    # Still no detector input after finalization.
    with connect(url, autocommit=True) as conn, pytest.raises(CLOSED, match="is finalized"):
        _input(conn, scope, 3, snapshots[0], derivation)
