"""The whole migration chain: round trip twice and each revision reverses independently."""

import pytest
from alembic.script import ScriptDirectory

from tests.support.db import _config, connect, run_alembic, tables

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DATA-01", level="foundation")]

CHAIN = [
    "0001_baseline",
    "0002_collection_sessions",
    "0003_raw_capture",
    "0004_integrity_guards",
    "0005_privilege_separation",
    "0006_venues_and_seed",
    "0007_mapping_layer",
    "0008_derivation_layer",
    "0009_derivation_guards",
    "0010_detector_state",
    "0011_wave2_integrity_followups",
    "0012_http_response_evidence",
    "0013_empty_order_book_exclusion",
    "0014_b1_venues_fomc_mapping_v1",
    "0015_episodes_and_finalization",
    "0016_feed_health",
    "0017_explanation_layer",
    "0018_evaluation_layer",
    "0019_local_call_cap",
    "0020_discrepancy_observed_at",
    "0021_capture_requests",
    "0022_venue_probes",
]
APP_TABLES = {
    "collection_sessions",
    "providers",
    "poll_attempts",
    "poll_attempt_results",
    "poll_responses",
    "venues",
    "events",
    "canonical_outcomes",
    "provider_markets",
    "venue_outcome_map",
    "session_derivations",
    "response_derivations",
    "response_markets",
    "market_derivations",
    "market_snapshots",
    "venue_observations",
    "outcome_quotes",
    "derived_quotes",
    "quote_confirmations",
    "detector_scopes",
    "detector_inputs",
    "detector_checkpoints",
    "detector_input_quotes",
    "discrepancies",
    "discrepancy_quotes",
}
# What `downgrade base` must leave behind: Alembic's own bookkeeping and nothing else.
EMPTY_SCHEMA = (
    {"alembic_version"},
    set(),
    0,
    0,
    0,
    {("alembic_version", "version_num", "character varying")},
    {("alembic_version", "alembic_version_pkc", "PRIMARY KEY (version_num)")},
    {},
)
CONTROLLED_SEED_TABLES = ("providers", "venues", "events", "provider_markets", "venue_outcome_map")


def _objects(url):
    with connect(url, autocommit=True) as c:
        fns = {
            r[0]
            for r in c.execute(
                "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace"
            ).fetchall()
        }
        trig = c.execute("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal").fetchone()[0]
        views = c.execute(
            "SELECT count(*) FROM information_schema.views WHERE table_schema = 'public'"
        ).fetchone()[0]
        grants = c.execute(
            "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = 'edgewise_app'"
        ).fetchone()[0]
        columns = set(
            c.execute(
                "SELECT table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema='public'"
            ).fetchall()
        )
        constraints = set(
            c.execute(
                "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) "
                "FROM pg_constraint WHERE connamespace = 'public'::regnamespace"
            ).fetchall()
        )
        # Controlled seed content (B1 venues, G2 mappings) is a migration's output too.
        seeded = {
            table: c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in CONTROLLED_SEED_TABLES
            if c.execute("SELECT to_regclass(%s)", (f"public.{table}",)).fetchone()[0]
        }
    return tables(url), fns, trig, views, grants, columns, constraints, seeded


def test_the_revision_chain_is_linear_and_in_the_agreed_order():
    script = ScriptDirectory.from_config(_config())
    revisions = [r.revision for r in reversed(list(script.walk_revisions()))]
    assert revisions[: len(CHAIN)] == CHAIN  # later revisions may extend it; these never move
    assert len(script.get_heads()) == 1


def test_full_round_trip_twice_leaves_nothing_behind(database_at):
    url = database_at("base")
    for _ in range(2):
        run_alembic(url, "upgrade", "head")
        assert APP_TABLES <= tables(url)
        run_alembic(url, "downgrade", "base")
        assert _objects(url) == EMPTY_SCHEMA


def test_every_step_reverses_on_its_own(database_at):
    """Every revision reverses independently, preserving the agreed implementation boundaries."""
    url = database_at("head")
    for revision in reversed(CHAIN[1:]):
        before = _objects(url)
        run_alembic(url, "downgrade", "-1")
        assert _objects(url) != before, f"downgrading {revision} changed nothing"
    assert _objects(url) == EMPTY_SCHEMA


def test_schema_at_0005_is_the_0004_schema_plus_grants_only(database_at):
    at_4 = _objects(database_at("0004_integrity_guards"))
    at_5 = _objects(database_at("0005_privilege_separation"))
    assert at_4[:4] == at_5[:4], "0005 changes privileges, not objects"
    assert at_4[4] == 0 < at_5[4]
    assert at_5[0] == {
        "alembic_version",
        *(
            APP_TABLES
            - {
                "venues",
                "events",
                "canonical_outcomes",
                "provider_markets",
                "venue_outcome_map",
                "session_derivations",
                "response_derivations",
                "response_markets",
                "market_derivations",
                "market_snapshots",
                "venue_observations",
                "outcome_quotes",
                "derived_quotes",
                "quote_confirmations",
                "detector_scopes",
                "detector_inputs",
                "detector_input_quotes",
                "detector_checkpoints",
                "discrepancies",
                "discrepancy_quotes",
            }
        ),
    }
