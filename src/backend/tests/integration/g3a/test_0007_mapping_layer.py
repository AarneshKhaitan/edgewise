"""Mapping schema enforces event, outcome and version relationships in PostgreSQL."""

import psycopg
import pytest

from tests.support import rows
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "BR-03", level="foundation"),
]

REV = "0007_mapping_layer"


def _event(conn, slug):
    return conn.execute(
        "INSERT INTO events (slug, description, settlement_basis, created_at) "
        "VALUES (%s, %s, 'regulation_time', %s) RETURNING id",
        (slug, slug, rows.T0),
    ).fetchone()[0]


def _market(conn, venue_id, event_id, version, *, state="mapped", reason=None):
    return conn.execute(
        "INSERT INTO provider_markets "
        "(venue_id, provider_market_key, event_id, mapping_version, mapping_state, ambiguity_reason) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (venue_id, f"market-v{version}", event_id, version, state, reason),
    ).fetchone()[0]


def test_mapping_tables_start_empty_and_allow_versioned_mapping_to_stable_outcomes(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM canonical_outcomes").fetchone()[0] == 0
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_id,)
        ).fetchone()[0]
        event_id = _event(conn, "match-alpha")
        home = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (%s, 'home', 0) RETURNING id",
            (event_id,),
        ).fetchone()[0]
        away = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (%s, 'away', 1) RETURNING id",
            (event_id,),
        ).fetchone()[0]

        mapped_outcomes = []
        for version in (1, 2):
            market_id = _market(conn, venue_id, event_id, version)
            for provider_key, canonical_id in (("H", home), ("A", away)):
                mapped_outcomes.append(
                    conn.execute(
                        "INSERT INTO venue_outcome_map "
                        "(provider_market_id, provider_outcome_key, canonical_outcome_id, "
                        "event_id, mapping_version) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                        (market_id, provider_key, canonical_id, event_id, version),
                    ).fetchone()[0]
                )
        assert len(mapped_outcomes) == 4
        assert (
            conn.execute(
                "SELECT count(DISTINCT canonical_outcome_id) FROM venue_outcome_map"
            ).fetchone()[0]
            == 2
        )


@pytest.mark.path("25", "rejection")
@pytest.mark.path("39", "rejection")
def test_mapping_event_and_version_composite_fks_refuse_mismatch(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_id,)
        ).fetchone()[0]
        event_a = _event(conn, "match-a")
        event_b = _event(conn, "match-b")
        outcome_a = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (%s, 'home', 0) RETURNING id",
            (event_a,),
        ).fetchone()[0]
        outcome_b = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (%s, 'home', 0) RETURNING id",
            (event_b,),
        ).fetchone()[0]
        market_a = _market(conn, venue_id, event_a, 1)

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as wrong_event:
            conn.execute(
                "INSERT INTO venue_outcome_map "
                "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
                "VALUES (%s, 'H', %s, %s, 1)",
                (market_a, outcome_b, event_a),
            )
        assert wrong_event.value.diag.constraint_name == "fk_venue_outcome_map_outcome_event"

        with pytest.raises(psycopg.errors.ForeignKeyViolation) as wrong_version:
            conn.execute(
                "INSERT INTO venue_outcome_map "
                "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
                "VALUES (%s, 'H', %s, %s, 2)",
                (market_a, outcome_a, event_a),
            )
        assert wrong_version.value.diag.constraint_name == "fk_venue_outcome_map_market_version"

        # Fresh provider-market rows prove both correct composite pairs are accepted.
        good_market = _market(conn, venue_id, event_a, 2)
        assert conn.execute(
            "INSERT INTO venue_outcome_map "
            "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
            "VALUES (%s, 'H', %s, %s, 2) RETURNING id",
            (good_market, outcome_a, event_a),
        ).fetchone()[0]


def test_mapping_state_requires_an_explicit_event_or_ambiguity_reason(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_id,)
        ).fetchone()[0]
        event_id = _event(conn, "match-state")
        with pytest.raises(psycopg.errors.CheckViolation):
            _market(conn, venue_id, None, 1, state="mapped")
        with pytest.raises(psycopg.errors.CheckViolation):
            _market(conn, venue_id, event_id, 2, state="ambiguous")
        ambiguous = _market(
            conn,
            venue_id,
            None,
            3,
            state="ambiguous",
            reason="two plausible event candidates",
        )
        unmapped = _market(conn, venue_id, None, 4, state="unmapped")
        assert ambiguous and unmapped


@pytest.mark.path("31", "rejection")
def test_application_role_is_read_only_on_all_mapping_tables(database_at):
    url = database_at(REV)
    with connect(url, autocommit=True) as conn:
        event_id = _event(conn, "app-read-test")
        provider_id = rows.new_provider(conn)
        venue_id = conn.execute(
            "SELECT id FROM venues WHERE provider_id = %s", (provider_id,)
        ).fetchone()[0]
        outcome_id = conn.execute(
            "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (%s, 'home', 0) RETURNING id",
            (event_id,),
        ).fetchone()[0]
        market_id = _market(conn, venue_id, event_id, 1)
        conn.execute(
            "INSERT INTO venue_outcome_map "
            "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
            "VALUES (%s, 'H', %s, %s, 1)",
            (market_id, outcome_id, event_id),
        )

        conn.execute("SET ROLE edgewise_app")
        inserts = {
            "events": "INSERT INTO events (slug, description, settlement_basis, created_at) "
            "VALUES ('forbidden', 'x', 'x', now())",
            "canonical_outcomes": "INSERT INTO canonical_outcomes (event_id, slug, ordinal) "
            "VALUES (0, 'forbidden', 0)",
            "provider_markets": "INSERT INTO provider_markets "
            "(venue_id, provider_market_key, mapping_version, mapping_state) "
            "VALUES (0, 'forbidden', 1, 'unmapped')",
            "venue_outcome_map": "INSERT INTO venue_outcome_map "
            "(provider_market_id, provider_outcome_key, canonical_outcome_id, event_id, mapping_version) "
            "VALUES (0, 'forbidden', 0, 0, 1)",
        }
        for table, insert in inserts.items():
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(insert)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"UPDATE {table} SET id = id")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"DELETE FROM {table}")
