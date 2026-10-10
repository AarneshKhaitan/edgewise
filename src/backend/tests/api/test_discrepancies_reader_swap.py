"""Fixture and Postgres discrepancy readers share the unchanged API contract."""

import pytest

from app.api.fixture_readers import DiscrepancyRecord, FixtureDiscrepancyReader
from app.api.postgres_readers import PostgresDiscrepancyReader
from app.detector.worker import DetectorConfig, consume_batch
from tests.api.conftest import make_client
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support.contract import assert_conforms
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DET-05", level="foundation")]


@pytest.fixture(scope="module")
def reader_clients(database_at):
    url = database_at("head")
    derivation, _ = _backlog_history(url)
    result = consume_batch(url, DetectorConfig("reader-parity", derivation, batch_size=10))
    with connect(url) as conn:
        did = conn.execute(
            "SELECT id FROM discrepancies WHERE scope_id=%s ORDER BY seq LIMIT 1",
            (result["scope_id"],),
        ).fetchone()[0]
        venue_count = conn.execute(
            "SELECT count(*) FROM discrepancy_quotes WHERE discrepancy_id=%s", (did,)
        ).fetchone()[0]
    return make_client(discrepancies=PostgresDiscrepancyReader(url)), did, venue_count


def test_postgres_and_fixture_discrepancy_readers_have_page_and_detail_parity(reader_clients):
    postgres_client, did, venue_count = reader_clients
    postgres_page = postgres_client.get("/api/discrepancies?limit=10").json()
    assert venue_count == len(postgres_page["items"][0]["venues"]) == 2
    assert postgres_page["items"][0]["explanation_state"] == "not_requested"
    detail = postgres_client.get(f"/api/discrepancies/{did}")
    assert_conforms("get", "/api/discrepancies", postgres_client.get("/api/discrepancies?limit=10"))
    assert_conforms("get", "/api/discrepancies/{id}", detail)
    summary = postgres_page["items"][0]
    fixture = make_client(
        discrepancies=FixtureDiscrepancyReader([DiscrepancyRecord(summary, is_live=True)])
    )
    fixture_page = fixture.get("/api/discrepancies?limit=10")
    assert fixture_page.json()["items"] == postgres_page["items"]
    assert_conforms("get", "/api/discrepancies", fixture_page)
    assert fixture.get(f"/api/discrepancies/{did}").json() == detail.json()
    assert_conforms("get", "/api/discrepancies/{id}", fixture.get(f"/api/discrepancies/{did}"))


def test_postgres_discrepancy_reader_only_reads_source():
    import inspect

    source = inspect.getsource(PostgresDiscrepancyReader)
    for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        assert verb not in source
