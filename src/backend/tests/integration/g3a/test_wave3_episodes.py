"""Wave 3 episodes (WAVE-03-ACCEPTANCE §3). E-1 and E-7 are the specification and were written
before the detector integration; the remaining criteria follow in this module."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.detector.worker import DetectorConfig, consume_batch
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DET-01", "DET-02", "VAL-02", "BR-05", "PROC-03", level="foundation"),
]

T0 = datetime(2026, 10, 9, 9, 0, tzinfo=UTC)
ALIGN = Decimal(15)


def _at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# Venue A/B home probabilities and receipt times. The decision each snapshot produces under a
# 15 s alignment window is noted; the sequence is the E-1 shape.
E1_HISTORY = [
    (0, Decimal(".70"), None, _at(0)),  # 1 insufficient: only A seen
    (1, Decimal(".50"), None, _at(1)),  # 2 qualifying (.20): opens the episode
    (0, Decimal(".50"), None, _at(2)),  # 3 no_discrepancy: below 1
    (1, Decimal(".50"), None, _at(3)),  # 4 no_discrepancy: below 2
    (0, Decimal(".50"), None, _at(3600)),  # 5 insufficient: B is outside the window
    (1, Decimal(".50"), None, _at(3601)),  # 6 no_discrepancy: below 3 -> closes here
]


def _transitions(url: str, scope_key: str, derivation: int) -> list[tuple]:
    """The ordered episode transitions of a scope, independent of database identifiers."""
    with connect(url, autocommit=True) as conn:
        return conn.execute(
            "SELECT e.opened_seq, co.slug, e.state, e.closed_seq, e.close_reason, "
            "(SELECT array_agg(r.revision ORDER BY r.revision) FROM episode_revisions r "
            " WHERE r.episode_id = e.id), "
            "(SELECT array_agg(d.seq ORDER BY d.seq) FROM discrepancies d WHERE d.episode_id = e.id) "
            "FROM episodes e JOIN detector_scopes s ON s.id = e.scope_id "
            "JOIN canonical_outcomes co ON co.id = e.canonical_outcome_id "
            "WHERE s.scope_key = %s AND s.derivation_id = %s ORDER BY e.opened_seq, co.slug",
            (scope_key, derivation),
        ).fetchall()


def test_e1_insufficient_coverage_never_advances_the_close_counter(database_at):
    url = database_at("head")
    derivation, _ = _backlog_history(url, E1_HISTORY)
    consume_batch(url, DetectorConfig("e1", derivation, batch_size=10, alignment_seconds=ALIGN))
    with connect(url, autocommit=True) as conn:
        decisions = [
            row[0]
            for row in conn.execute(
                "SELECT di.decision FROM detector_inputs di JOIN detector_scopes s "
                "ON s.id = di.scope_id WHERE s.scope_key = 'e1' ORDER BY di.seq"
            ).fetchall()
        ]
    assert decisions == [
        "insufficient_coverage",
        "qualifying",
        "no_discrepancy",
        "no_discrepancy",
        "insufficient_coverage",
        "no_discrepancy",
    ]
    transitions = _transitions(url, "e1", derivation)
    assert len(transitions) == 1
    opened, _, state, closed, reason, revisions, discrepancies = transitions[0]
    # Closed on the third COMPARABLE below-threshold decision (seq 6), not the third decision (5).
    assert (opened, state, closed, reason) == (2, "closed", 6, "below_threshold_three_cycles")
    assert revisions == [1] and discrepancies == [2]


def test_e7_replay_and_live_produce_identical_episode_transitions(database_at):
    url = database_at("head")
    history = [
        *E1_HISTORY,
        (0, Decimal(".80"), None, _at(3602)),  # 7 qualifying again: a NEW episode
        (1, Decimal(".50"), None, _at(3603)),  # 8 qualifying: shares revision 1
    ]
    derivation, _ = _backlog_history(url, history)
    consume_batch(url, DetectorConfig("e7", derivation, batch_size=4, alignment_seconds=ALIGN))
    consume_batch(url, DetectorConfig("e7", derivation, batch_size=4, alignment_seconds=ALIGN))
    consume_batch(
        url, DetectorConfig("e7", derivation, run_id=1, batch_size=10, alignment_seconds=ALIGN)
    )
    with connect(url, autocommit=True) as conn:
        modes = conn.execute(
            "SELECT s.is_live, count(e.id) FROM detector_scopes s LEFT JOIN episodes e "
            "ON e.scope_id = s.id WHERE s.scope_key = 'e7' GROUP BY 1 ORDER BY 1"
        ).fetchall()
        live_flags = conn.execute(
            "SELECT DISTINCT e.is_live = s.is_live FROM episodes e "
            "JOIN detector_scopes s ON s.id = e.scope_id WHERE s.scope_key = 'e7'"
        ).fetchall()
    assert modes == [(False, 2), (True, 2)]
    assert live_flags == [(True,)]
    live = _transitions(url, "e7", derivation)
    # Both scopes share the key; split them by mode and compare the ordered transitions.
    with connect(url, autocommit=True) as conn:
        by_mode = {
            is_live: conn.execute(
                "SELECT e.opened_seq, e.state, e.closed_seq, e.close_reason, "
                "(SELECT count(*) FROM episode_revisions r WHERE r.episode_id = e.id), "
                "(SELECT array_agg(d.seq ORDER BY d.seq) FROM discrepancies d "
                " WHERE d.episode_id = e.id) "
                "FROM episodes e JOIN detector_scopes s ON s.id = e.scope_id "
                "WHERE s.scope_key = 'e7' AND s.is_live = %s ORDER BY e.opened_seq",
                (is_live,),
            ).fetchall()
            for is_live in (True, False)
        }
    assert by_mode[True] == by_mode[False]
    assert [row[:4] for row in by_mode[True]] == [
        (2, "closed", 6, "below_threshold_three_cycles"),
        (7, "open", None, None),
    ]
    assert by_mode[True][1][4:] == (1, [7, 8])  # two qualifying decisions, one revision
    assert len(live) == 4  # two episodes per scope


def test_b18_api_serves_episode_binding_and_never_presents_replay_as_live(database_at):
    from fastapi.testclient import TestClient

    from app.api.app import create_app
    from app.core.config import Settings
    from tests.support.contract import assert_conforms

    url = database_at("head")
    history = [
        *E1_HISTORY,
        (0, Decimal(".80"), None, _at(3602)),
        (1, Decimal(".50"), None, _at(3603)),
    ]
    derivation, _ = _backlog_history(url, history)
    consume_batch(url, DetectorConfig("b18", derivation, batch_size=10, alignment_seconds=ALIGN))
    consume_batch(
        url, DetectorConfig("b18", derivation, run_id=3, batch_size=10, alignment_seconds=ALIGN)
    )
    settings = Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        auth_mode="disabled",
        discrepancy_reader="postgres",
    )
    with TestClient(create_app(settings, probes=[])) as client:
        page = client.get("/api/discrepancies?limit=50")
        assert_conforms("get", "/api/discrepancies", page)
        items = page.json()["items"]
        detail = client.get(f"/api/discrepancies/{items[-1]['id']}")
        assert_conforms("get", "/api/discrepancies/{id}", detail)
    # Three qualifying decisions in the live scope only; the replay scope's three are not served.
    assert len(items) == 3 and {i["mode"] for i in items} == {"live"}
    by_state = sorted(
        (i["episode_state"], i["episode_close_reason"], i["revision_count"]) for i in items
    )
    assert by_state == [
        ("closed", "below_threshold_three_cycles", 1),
        ("open", None, 1),
        ("open", None, 1),
    ]
    assert len({i["episode_id"] for i in items}) == 2
    assert all(i["episode_revision"] == 1 for i in items)
    assert detail.json()["episode_state"] == "closed"
