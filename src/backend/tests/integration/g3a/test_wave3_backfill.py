"""Wave 3 §3.8 backfill: E-11 parity, E-15 preflight P1-P4, E-16 / path 73 advisory lock."""

import importlib
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.detector.episodes import DETECTOR_ADVISORY_KEY, finalize_scope
from app.detector.worker import DetectorConfig, consume_batch
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.integration.g3a.test_wave3_episodes import E1_HISTORY, _at
from tests.support.db import connect, run_alembic

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DET-02", "DATA-01", "PROC-03", level="foundation"),
]

BEFORE = "0014_b1_venues_fomc_mapping_v1"
AFTER = "0015_episodes_and_finalization"
ALIGN = Decimal(15)
HISTORY = [
    *E1_HISTORY,
    (0, Decimal(".80"), None, _at(3602)),  # qualifying: a new episode, left open
    (1, Decimal(".50"), None, _at(3603)),  # qualifying: same episode, same revision
]
COPIED = (
    "detector_scopes",
    "detector_inputs",
    "detector_input_quotes",
    "discrepancies",
    "discrepancy_quotes",
)


def _columns(conn, table):
    return [
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name=%s "
            "AND table_schema='public' AND is_generated='NEVER' ORDER BY ordinal_position",
            (table,),
        ).fetchall()
    ]


def _copy_recorded_history(source, target, *, scope_key, upto_seq=None):
    """Write the Wave 2-level detector record of one scope into a database at 0014."""
    with connect(source, autocommit=True) as src, connect(target, autocommit=True) as dst:
        scope = src.execute(
            "SELECT id FROM detector_scopes WHERE scope_key=%s", (scope_key,)
        ).fetchone()[0]
        limit = (
            upto_seq
            or src.execute(
                "SELECT max(seq) FROM detector_inputs WHERE scope_id=%s", (scope,)
            ).fetchone()[0]
        )

        def rows(table, where, args):
            cols = _columns(dst, table)  # the 0014 shape: no episode columns
            data = src.execute(
                f"SELECT {','.join(cols)} FROM {table} WHERE {where} ORDER BY 1, 2", args
            ).fetchall()
            return cols, data

        cols, data = rows("detector_scopes", "id=%s", (scope,))
        for row in data:
            dst.execute(
                f"INSERT INTO detector_scopes({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                row,
            )
        dst.execute(
            "INSERT INTO detector_checkpoints(scope_id,last_seq,epoch,updated_at) VALUES (%s,0,0,now())",
            (scope,),
        )
        icols, inputs = rows("detector_inputs", "scope_id=%s AND seq<=%s", (scope, limit))
        qcols, quotes = rows("detector_input_quotes", "scope_id=%s AND seq<=%s", (scope, limit))
        for row in sorted(inputs, key=lambda r: r[icols.index("seq")]):
            seq = row[icols.index("seq")]
            dst.execute(
                f"INSERT INTO detector_inputs({','.join(icols)}) VALUES ({','.join(['%s'] * len(icols))})",
                row,
            )
            for quote in (q for q in quotes if q[qcols.index("seq")] == seq):
                dst.execute(
                    f"INSERT INTO detector_input_quotes({','.join(qcols)}) VALUES ({','.join(['%s'] * len(qcols))})",
                    quote,
                )
            dst.execute(
                "UPDATE detector_checkpoints SET last_seq=%s, epoch=epoch+1 WHERE scope_id=%s",
                (seq, scope),
            )
        dcols, discrepancies = rows("discrepancies", "scope_id=%s AND seq<=%s", (scope, limit))
        for row in discrepancies:
            dst.execute(
                f"INSERT INTO discrepancies({','.join(dcols)}) VALUES ({','.join(['%s'] * len(dcols))})",
                row,
            )
            did = row[dcols.index("id")]
            pcols, quote_rows = rows("discrepancy_quotes", "discrepancy_id=%s", (did,))
            for quote in quote_rows:
                dst.execute(
                    f"INSERT INTO discrepancy_quotes({','.join(pcols)}) VALUES ({','.join(['%s'] * len(pcols))})",
                    quote,
                )
    return scope


def _episodes(url, scope):
    with connect(url, autocommit=True) as conn:
        return conn.execute(
            "SELECT e.event_id, e.canonical_outcome_id, e.is_live, e.opened_seq, e.state, "
            "e.closed_seq, e.close_reason, e.consecutive_below, "
            "(SELECT array_agg((r.revision, r.reason, r.created_seq)::text ORDER BY r.revision) "
            " FROM episode_revisions r WHERE r.episode_id = e.id), "
            "(SELECT array_agg((d.seq, d.episode_revision)::text ORDER BY d.seq) "
            " FROM discrepancies d WHERE d.episode_id = e.id) "
            "FROM episodes e WHERE e.scope_id=%s ORDER BY e.opened_seq, e.canonical_outcome_id",
            (scope,),
        ).fetchall()


def _online_and_recorded(database_at, *, upto_seq=None):
    online = database_at("head")
    derivation, _ = _backlog_history(online, HISTORY)
    config = DetectorConfig("parity", derivation, batch_size=50, alignment_seconds=ALIGN)
    consume_batch(online, config)
    recorded = database_at(BEFORE)
    assert _backlog_history(recorded, HISTORY)[0] == derivation  # identical fresh sequences
    scope = _copy_recorded_history(online, recorded, scope_key="parity", upto_seq=upto_seq)
    return online, recorded, scope


def test_e11_backfill_reproduces_online_episodes_revisions_and_close_reasons(database_at):
    online, recorded, scope = _online_and_recorded(database_at)
    with connect(online) as conn, conn.transaction():
        finalize_scope(conn, scope_id=scope, stamp=datetime.now(UTC))
    run_alembic(recorded, "upgrade", AFTER)
    online_episodes, backfilled = _episodes(online, scope), _episodes(recorded, scope)
    assert backfilled == online_episodes
    assert [(e[3], e[4], e[6]) for e in backfilled] == [
        (2, "closed", "below_threshold_three_cycles"),
        (7, "closed", "scope_finalized"),
    ]
    with connect(recorded, autocommit=True) as conn:
        assert conn.execute(
            "SELECT count(*) FROM discrepancies WHERE episode_id IS NULL"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM detector_scope_finalizations WHERE scope_id=%s", (scope,)
        ).fetchone() == (1,)


def _version(url):
    with connect(url, autocommit=True) as conn:
        return conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]


def _seed_bad_discrepancy(database_at, *, decision, event_from_other_history):
    url = database_at(BEFORE)
    derivation, snapshots = _backlog_history(url)
    _, other = _backlog_history(url)
    with connect(url, autocommit=True) as conn:
        source = other[0] if event_from_other_history else snapshots[0]
        event, outcome = conn.execute(
            "SELECT ms.event_id, oq.canonical_outcome_id FROM market_snapshots ms "
            "JOIN outcome_quotes oq ON oq.market_snapshot_id=ms.id WHERE ms.id=%s "
            "AND oq.provider_outcome_key='H'",
            (source,),
        ).fetchone()
        scope = conn.execute(
            "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) "
            "VALUES ('bad',%s,NULL,now()) RETURNING id",
            (derivation,),
        ).fetchone()[0]
        conn.execute("INSERT INTO detector_checkpoints VALUES (%s,0,0,now())", (scope,))
        reason = None if decision in ("qualifying", "no_discrepancy") else "x"
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,"
            "decision_reason,claimed_at) VALUES (%s,1,%s,%s,%s,%s,now())",
            (scope, snapshots[0], derivation, decision, reason),
        )
        conn.execute(
            "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,"
            "detector_method,threshold_ref,screening_label,detected_at,is_live) "
            "VALUES (%s,1,%s,%s,.2,'m','t','experimental',now(),true)",
            (scope, event, outcome),
        )
    return url


def test_e15_p1_a_discrepancy_without_a_qualifying_input_aborts(database_at):
    url = _seed_bad_discrepancy(
        database_at, decision="no_discrepancy", event_from_other_history=False
    )
    with pytest.raises(Exception, match="P1"):
        run_alembic(url, "upgrade", AFTER)
    assert _version(url) == BEFORE


def test_e15_p2_a_discrepancy_disagreeing_with_its_evidence_aborts(database_at):
    url = _seed_bad_discrepancy(database_at, decision="qualifying", event_from_other_history=True)
    with pytest.raises(Exception, match="P2"):
        run_alembic(url, "upgrade", AFTER)
    assert _version(url) == BEFORE


def test_e15_p3_a_detector_holding_the_lock_aborts_the_backfill(database_at):
    url = database_at(BEFORE)
    with connect(url) as worker, worker.transaction():
        worker.execute("SELECT pg_advisory_xact_lock_shared(%s)", (DETECTOR_ADVISORY_KEY,))
        with pytest.raises(Exception, match="P3"):
            run_alembic(url, "upgrade", AFTER)
    assert _version(url) == BEFORE


def test_e15_p4_a_scope_with_unprocessed_snapshots_is_left_unfinalized_and_open(database_at):
    _, recorded, scope = _online_and_recorded(database_at, upto_seq=7)
    run_alembic(recorded, "upgrade", AFTER)  # proceeds
    with connect(recorded, autocommit=True) as conn:
        assert conn.execute(
            "SELECT count(*) FROM detector_scope_finalizations WHERE scope_id=%s", (scope,)
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT opened_seq, state FROM episodes WHERE scope_id=%s ORDER BY opened_seq", (scope,)
        ).fetchall() == [(2, "closed"), (7, "open")]


def test_e15_all_preflights_hold_and_the_migration_proceeds(database_at):
    _, recorded, scope = _online_and_recorded(database_at)
    run_alembic(recorded, "upgrade", AFTER)
    assert _version(recorded) == AFTER
    with connect(recorded, autocommit=True) as conn:
        assert conn.execute(
            "SELECT episodes_closed FROM detector_scope_finalizations WHERE scope_id=%s", (scope,)
        ).fetchone() == (1,)


# --- E-16 / path 73 ------------------------------------------------------------------------------------------


def test_the_worker_and_the_migration_share_one_advisory_key():
    migration = importlib.import_module(f"app.models.alembic.versions.{AFTER}")
    assert migration.DETECTOR_ADVISORY_KEY == DETECTOR_ADVISORY_KEY


def _scopes(url):
    with connect(url, autocommit=True) as conn:
        return conn.execute("SELECT count(*) FROM detector_scopes").fetchone()[0]


@pytest.mark.path("73", "rejection")
def test_e16_no_new_scope_appears_while_the_backfill_holds_the_lock(database_at):
    url = database_at("head")
    derivation, _ = _backlog_history(url)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect(url) as migration, migration.transaction():
            migration.execute("SELECT pg_advisory_xact_lock(%s)", (DETECTOR_ADVISORY_KEY,))
            worker = pool.submit(consume_batch, url, DetectorConfig("blocked", derivation))
            time.sleep(1.5)
            assert not worker.done()  # blocked before creating a scope
            assert _scopes(url) == 0
        result = worker.result(timeout=30)  # released: proceeds
    assert result["claimed"] == 4 and _scopes(url) == 1


@pytest.mark.path("73", "race")
def test_e16_workers_share_the_lock_and_exclude_only_the_migration(database_at):
    url = database_at("head")
    derivation, _ = _backlog_history(url)
    with connect(url) as holder, holder.transaction():
        holder.execute("SELECT pg_advisory_xact_lock_shared(%s)", (DETECTOR_ADVISORY_KEY,))
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(consume_batch, url, DetectorConfig("shared", derivation)).result(
                timeout=30
            )
        assert result["claimed"] == 4  # one worker does not block another
        with connect(url) as migration, migration.transaction():
            acquired = migration.execute(
                "SELECT pg_try_advisory_xact_lock(%s)", (DETECTOR_ADVISORY_KEY,)
            ).fetchone()[0]
        assert acquired is False  # the migration is excluded while any worker holds it
