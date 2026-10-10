"""Migration 0006 binds raw capture to a controlled venue without inventing a backfill."""

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect, run_alembic

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "SEC-07", level="foundation"),
]

REV = "0006_venues_and_seed"


def test_upgrade_adds_empty_venue_scope_and_composite_provenance(database_at):
    url = database_at("0005_privilege_separation")
    run_alembic(url, "upgrade", REV)
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM venues").fetchone()[0] == 0
        assert {
            row[0]
            for row in conn.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid = 'poll_attempts'::regclass"
            ).fetchall()
        } >= {"fk_poll_attempts_venue", "fk_poll_attempts_venue_provider"}
        assert "fk_poll_responses_attempt_venue" in {
            row[0]
            for row in conn.execute(
                "SELECT conname FROM pg_constraint WHERE conrelid = 'poll_responses'::regclass"
            ).fetchall()
        }

        provider_id = rows.new_provider(conn)
        session_id = rows.new_session(conn, "active")
        attempt_id = rows.new_attempt(conn, session_id, provider_id)
        assert conn.execute(
            "SELECT venue_id FROM poll_attempts WHERE id = %s", (attempt_id,)
        ).fetchone()[0]


def test_upgrade_refuses_unattributable_existing_attempts(database_at):
    url = database_at("0005_privilege_separation")
    with connect(url, autocommit=True) as conn:
        provider_id = rows.new_provider(conn)
        session_id = rows.new_session(conn, "active")
        rows.new_attempt(conn, session_id, provider_id)
    with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState, match="no venue backfill"):
        run_alembic(url, "upgrade", REV)
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == (
            "0005_privilege_separation"
        )
        assert conn.execute("SELECT count(*) FROM poll_attempts").fetchone()[0] == 1


def test_attempt_provider_and_venue_must_match(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        provider_a = rows.new_provider(conn)
        provider_b = rows.new_provider(conn)
        venue_b = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_b,)
        ).fetchone()[0]
        session_id = rows.new_session(conn, "active")
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc:
            conn.execute(
                "INSERT INTO poll_attempts "
                "(session_id, provider_id, venue_id, requested_at, request_digest) "
                "VALUES (%s, %s, %s, %s, %s)",
                (session_id, provider_a, venue_b, rows.T0, rows.sha(b"request")),
            )
        assert exc.value.diag.constraint_name == "fk_poll_attempts_venue_provider"

        # A fresh parent fixture demonstrates acceptance of a matching pair.
        session_id = rows.new_session(conn, "active")
        venue_a = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_a,)
        ).fetchone()[0]
        assert conn.execute(
            "INSERT INTO poll_attempts "
            "(session_id, provider_id, venue_id, requested_at, request_digest) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (session_id, provider_a, venue_a, rows.T0, rows.sha(b"request-ok")),
        ).fetchone()[0]


def test_response_venue_must_match_its_attempt(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        provider_a = rows.new_provider(conn)
        provider_b = rows.new_provider(conn)
        session_id = rows.new_session(conn, "active")
        attempt_id = rows.new_attempt(conn, session_id, provider_a)
        venue_b = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_b,)
        ).fetchone()[0]
        rows.new_result(conn, attempt_id, session_id, "ok")
        with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc:
            conn.execute(
                "INSERT INTO poll_responses "
                "(attempt_id, session_id, venue_id, received_at, body_sha256, payload_ref, content_encoding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    attempt_id,
                    session_id,
                    venue_b,
                    rows.T0,
                    rows.sha(b"body"),
                    rows.ref_of(rows.sha(b"body")),
                    "identity",
                ),
            )
        assert exc.value.diag.constraint_name == "fk_poll_responses_attempt_venue"

        # A fresh attempt/result demonstrates acceptance of matching provenance.
        session_id = rows.new_session(conn, "active")
        attempt_id = rows.new_attempt(conn, session_id, provider_a)
        rows.new_result(conn, attempt_id, session_id, "ok")
        rows.new_response(conn, attempt_id, session_id)


@pytest.mark.path("22d", "rejection")
def test_application_role_cannot_mutate_controlled_venue_configuration(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_id,)
        ).fetchone()[0]
        conn.execute("SET ROLE edgewise_app")
        assert (
            conn.execute("SELECT id FROM venues WHERE id = %s", (venue_id,)).fetchone()[0]
            == venue_id
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO venues "
                "(provider_id, slug, display_name, failure_domain, b1_reference, created_at) "
                "VALUES (%s, 'forbidden', 'Forbidden', 'test', 'none', %s)",
                (provider_id, rows.T0),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE venues SET display_name = 'mutated' WHERE id = %s", (venue_id,))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM venues WHERE id = %s", (venue_id,))
