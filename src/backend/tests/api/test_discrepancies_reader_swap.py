"""Fixture and Postgres discrepancy readers share the unchanged API contract."""

import pytest

from app.api.fixture_readers import DiscrepancyRecord, FixtureDiscrepancyReader
from app.api.postgres_readers import PostgresDiscrepancyReader
from tests.api.conftest import FIXTURE_CLOCK, make_client
from tests.integration.g3a.test_0008_derivation_layer import _mapped_snapshot
from tests.support.db import connect

pytestmark = [pytest.mark.requires_services, pytest.mark.req("DET-05", "D-19", level="foundation")]


@pytest.fixture(scope="module")
def reader_clients(database_at):
    url = database_at("head")
    with connect(url, autocommit=True) as conn:
        data = _mapped_snapshot(conn)
        _, _, _, _, event, _, outcomes, _ = data
        input_id = conn.execute(
            "INSERT INTO detector_scopes(scope_key,derivation_id,run_id,created_at) VALUES('reader',%s,NULL,now()) RETURNING id",
            (data[3],),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO detector_checkpoints(scope_id,last_seq,epoch,updated_at) VALUES (%s,0,0,now())",
            (input_id,),
        )
        conn.execute(
            "INSERT INTO detector_inputs(scope_id,seq,market_snapshot_id,derivation_id,decision,claimed_at) "
            "VALUES (%s,1,%s,%s,'qualifying',now())",
            (input_id, data[7], data[3]),
        )
        did = conn.execute(
            "INSERT INTO discrepancies(scope_id,seq,event_id,canonical_outcome_id,statistic,detector_method,threshold_ref,screening_label,detected_at,is_live) "
            "VALUES (%s,1,%s,%s,.07,'test-range','threshold-test','experimental',%s,true) RETURNING id",
            (input_id, event, outcomes["home"], FIXTURE_CLOCK),
        ).fetchone()[0]
        event_name = conn.execute(
            "SELECT description FROM events WHERE id=%s", (event,)
        ).fetchone()[0]
        outcome_name = conn.execute(
            "SELECT slug FROM canonical_outcomes WHERE id=%s", (outcomes["home"],)
        ).fetchone()[0]

    summary = {
        "id": str(did),
        "event": event_name,
        "outcome": outcome_name,
        "venues": [],
        "divergence": 0.07,
        "observed_at": "2026-10-09T09:00:00.000000Z",
        "screening_label": "experimental",
        "threshold_ref": "threshold-test",
        "explanation_state": "not_requested",
    }
    fixture_reader = FixtureDiscrepancyReader([DiscrepancyRecord(summary, is_live=True)])
    return (
        make_client(discrepancies=fixture_reader),
        make_client(discrepancies=PostgresDiscrepancyReader(url)),
        did,
    )


def test_postgres_and_fixture_discrepancy_readers_have_page_and_detail_parity(reader_clients):
    fixture_client, postgres_client, did = reader_clients
    fixture_page = fixture_client.get("/api/discrepancies?limit=10").json()
    postgres_page = postgres_client.get("/api/discrepancies?limit=10").json()
    assert postgres_page["items"] == fixture_page["items"]
    assert postgres_page["items"][0]["explanation_state"] == "not_requested"
    assert (
        postgres_client.get(f"/api/discrepancies/{did}").json()
        == fixture_client.get(f"/api/discrepancies/{did}").json()
    )


def test_postgres_discrepancy_reader_only_reads_source():
    import inspect

    source = inspect.getsource(PostgresDiscrepancyReader)
    for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        assert verb not in source
