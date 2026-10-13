"""The payload-reference inventory cannot silently shrink or grow (record §8.2; A-43; paths 196, 197).

`PAYLOAD_REF_SOURCES` is what the sweep protects and the restore drill re-hashes. It is reconciled
against the migrated catalog in both directions: a new reference-shaped column fails until it is
registered (196), and a registered column the schema no longer has fails too (197). The negative
cases prove the reconciliation can fail.
"""

from __future__ import annotations

import pytest

from app.ingest.payload_store import PAYLOAD_REF_SOURCES
from tests.support.db import connect

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("RES-01", level="foundation"),
]


def catalog_reference_columns(conn) -> set[tuple[str, str]]:
    """Every base-table column shaped like a blob reference: `payload_ref` or `*_payload_ref`."""
    return {
        (table, column)
        for table, column in conn.execute(
            "SELECT c.table_name, c.column_name FROM information_schema.columns c "
            "JOIN information_schema.tables t ON t.table_schema = c.table_schema "
            "AND t.table_name = c.table_name "
            "WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' "
            "AND (c.column_name = 'payload_ref' OR c.column_name LIKE '%\\_payload\\_ref')"
        ).fetchall()
    }


def inventory_problems(catalog: set[tuple[str, str]], registered) -> list[str]:
    registered = set(registered)
    return [
        f"{t}.{c} references blobs but is not in PAYLOAD_REF_SOURCES"
        for t, c in sorted(catalog - registered)
    ] + [
        f"{t}.{c} is registered in PAYLOAD_REF_SOURCES but is not in the schema"
        for t, c in sorted(registered - catalog)
    ]


@pytest.fixture(scope="module")
def catalog(database_at) -> set[tuple[str, str]]:
    with connect(database_at("head"), autocommit=True) as conn:
        return catalog_reference_columns(conn)


@pytest.mark.path("196", "rejection")
@pytest.mark.path("197", "rejection")
def test_the_inventory_equals_the_catalog_in_both_directions(catalog):
    assert inventory_problems(catalog, PAYLOAD_REF_SOURCES) == []
    assert len(PAYLOAD_REF_SOURCES) == 5


@pytest.mark.path("196", "rejection")
def test_196_an_unregistered_reference_column_fails(catalog):
    grown = catalog | {("future_table", "attachment_payload_ref")}
    assert inventory_problems(grown, PAYLOAD_REF_SOURCES) == [
        "future_table.attachment_payload_ref references blobs but is not in PAYLOAD_REF_SOURCES"
    ]


@pytest.mark.path("197", "rejection")
def test_197_a_registered_column_missing_from_the_schema_fails(catalog):
    shrunk = catalog - {("poll_attempt_results", "response_payload_ref")}
    assert inventory_problems(shrunk, PAYLOAD_REF_SOURCES) == [
        (
            "poll_attempt_results.response_payload_ref is registered in PAYLOAD_REF_SOURCES "
            "but is not in the schema"
        )
    ]


def test_the_catalog_query_sees_a_real_new_column(database_at):
    """The query, not just the set arithmetic: a column added to a live schema is found."""
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        conn.execute("CREATE TABLE meta_probe (id int, probe_payload_ref text)")
        assert ("meta_probe", "probe_payload_ref") in catalog_reference_columns(conn)
