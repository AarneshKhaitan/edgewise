"""Tests-first evidence for the MR-A identity and cutoff foundations."""

from __future__ import annotations

import psycopg
import pytest

from tests.support import explain as x

pytestmark = pytest.mark.requires_services


@pytest.mark.req("IN-05", "BR-07", level="foundation")
@pytest.mark.path("80", "rejection")
def test_snapshot_refuses_an_item_available_after_its_cutoff_and_keeps_in_cutoff_item(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        in_cutoff, _ = x.evidence_item(conn, observed=x.BEFORE)
        snapshot = x.snapshot(conn, [in_cutoff])
        assert (
            conn.execute(
                "SELECT count(*) FROM evidence_snapshot_items WHERE snapshot_id = %s", (snapshot,)
            ).fetchone()[0]
            == 1
        )

        late, available_at = x.evidence_item(conn, observed=x.AFTER)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="evidence_snapshot_items_within_cutoff"
        ):
            conn.execute(
                "INSERT INTO evidence_snapshot_items "
                "(snapshot_id, evidence_item_id, cutoff_at, available_at) "
                "VALUES (%s, %s, %s, %s)",
                (snapshot, late, x.CUTOFF, available_at),
            )


@pytest.mark.req("IN-05", "BR-07", level="foundation")
@pytest.mark.path("81", "rejection")
def test_snapshot_refuses_a_backdated_item_availability(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        item, _ = x.evidence_item(conn, observed=x.BEFORE)
        snapshot = x.snapshot(conn, [item])
        assert (
            conn.execute(
                "SELECT count(*) FROM evidence_snapshot_items WHERE snapshot_id = %s", (snapshot,)
            ).fetchone()[0]
            == 1
        )

        another, _ = x.evidence_item(conn, observed=x.AFTER)
        with pytest.raises(
            psycopg.errors.ForeignKeyViolation,
            match="evidence_snapshot_items_evidence_item_id_available_at_fkey",
        ):
            conn.execute(
                "INSERT INTO evidence_snapshot_items "
                "(snapshot_id, evidence_item_id, cutoff_at, available_at) "
                "VALUES (%s, %s, %s, %s)",
                (snapshot, another, x.CUTOFF, x.BEFORE),
            )


@pytest.mark.req("RES-01", "REP-03", level="foundation")
@pytest.mark.path("206", "rejection")
@pytest.mark.path("207", "rejection")
def test_analyst_identity_is_seeded_valid_and_immutable(fresh_db):
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        system = x.system_analyst(conn)
        assert conn.execute("SELECT count(*) FROM analysts").fetchone()[0] == 1
        assert conn.execute(
            "SELECT analyst_kind, system_key, clerk_user_id FROM analysts WHERE id = %s", (system,)
        ).fetchone() == ("system", "system", None)

        human = x.human(conn)
        assert conn.execute("SELECT count(*) FROM analysts").fetchone()[0] == 2
        with (
            conn.transaction(),
            pytest.raises(psycopg.errors.CheckViolation, match="analysts_kind_identity"),
        ):
            conn.execute(
                "INSERT INTO analysts (analyst_kind, clerk_user_id, system_key, state, created_at, activated_at) "
                "VALUES ('human', NULL, 'not-allowed', 'active', now(), now())"
            )
        with (
            conn.transaction(),
            pytest.raises(psycopg.errors.RestrictViolation, match="identity is immutable"),
        ):
            conn.execute(
                "UPDATE analysts SET clerk_user_id = 'user_changed' WHERE id = %s", (human,)
            )
        with (
            conn.transaction(),
            pytest.raises(psycopg.errors.RestrictViolation, match="may not be deleted"),
        ):
            conn.execute("DELETE FROM analysts WHERE id = %s", (human,))
