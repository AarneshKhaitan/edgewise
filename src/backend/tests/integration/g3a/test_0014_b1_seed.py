"""0014 seeds exactly the B1 venues and the G2-approved exact FOMC mapping (version 1)."""

import json
from pathlib import Path

import psycopg
import pytest

from app.ingest.controlled_mapping import load_controlled_mapping
from tests.support.db import connect, run_alembic

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("DATA-01", "IN-01", level="foundation"),
]

REV = "0014_b1_venues_fomc_mapping_v1"
MAPPING = Path(__file__).resolve().parents[5] / "config" / "wave2" / "fomc-2026-10-mapping-v1.json"


def test_seed_matches_the_approved_mapping_artefact_exactly(database_at):
    mapping = load_controlled_mapping(MAPPING)
    with connect(database_at(REV), autocommit=True) as conn:
        venues = conn.execute(
            "SELECT p.slug, v.slug, v.failure_domain, v.b1_reference FROM venues v "
            "JOIN providers p ON p.id = v.provider_id ORDER BY v.slug"
        ).fetchall()
        assert [(p, v) for p, v, _, _ in venues] == [
            ("kalshi", "kalshi"),
            ("polymarket", "polymarket"),
        ]
        assert len({fd for _, _, fd, _ in venues}) == 2
        assert all("B1" in ref for *_, ref in venues)
        seeded = conn.execute(
            "SELECT v.slug, pm.provider_market_key, e.slug, pm.mapping_version, pm.mapping_state, "
            "array_agg(vom.provider_outcome_key || '=' || co.slug ORDER BY co.slug) "
            "FROM provider_markets pm JOIN venues v ON v.id = pm.venue_id "
            "JOIN events e ON e.id = pm.event_id "
            "JOIN venue_outcome_map vom ON vom.provider_market_id = pm.id "
            "JOIN canonical_outcomes co ON co.id = vom.canonical_outcome_id "
            "GROUP BY 1, 2, 3, 4, 5 ORDER BY 3, 1"
        ).fetchall()
        expected = sorted(
            (
                m["venue"],
                m["provider_market_key"],
                m["event_slug"],
                1,
                "mapped",
                sorted(
                    (
                        f"{r['provider_outcome_key']}={r['canonical_outcome']}"
                        for r in m["outcome_map"]
                    ),
                    key=lambda item: item.split("=")[1],
                ),
            )
            for m in mapping.document["provider_markets"]
        )
        assert sorted(seeded, key=lambda r: (r[2], r[0])) == sorted(
            [tuple(row) for row in expected], key=lambda r: (r[2], r[0])
        )
        assert len(seeded) == 6
        tickers = {row[1] for row in seeded}
        assert "KXFEDDECISION-26OCT-C26" not in tickers  # ambiguous by decision
        assert "KXFEDDECISION-26OCT-H26" not in tickers


def test_application_role_cannot_write_the_seed(database_at):
    with connect(database_at(REV), autocommit=True) as conn:
        conn.execute("SET ROLE edgewise_app")
        for statement in (
            "UPDATE venues SET failure_domain = 'x'",
            "DELETE FROM venue_outcome_map",
            "UPDATE provider_markets SET mapping_state = 'unmapped', event_id = NULL",
            "INSERT INTO providers (slug, display_name, domain) VALUES ('odds', 'Odds', 'odds')",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


def test_seed_reverses_cleanly_when_nothing_references_it(database_at):
    url = database_at(REV)
    run_alembic(url, "downgrade", "-1")
    with connect(url, autocommit=True) as conn:
        for table in ("providers", "venues", "events", "provider_markets", "venue_outcome_map"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    run_alembic(url, "upgrade", REV)


def test_migration_literals_match_the_artefact_file():
    from importlib import import_module

    module = import_module(f"app.models.alembic.versions.{REV}")
    document = json.loads(MAPPING.read_text(encoding="utf-8"))
    assert (
        module.MAPPING_SHA256
        == __import__("hashlib")
        .sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode())
        .hexdigest()
    )
