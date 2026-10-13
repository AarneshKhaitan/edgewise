"""Wave 4 integration exit, offline (record §15, revision 2.13; criteria D-4, A-13).

The live path end to end with a fake provider: capture → detector → episode revision → queued job
→ one worker → first-party evidence bound before inference → committed explanation → the report
read path. And replay reproducibility: the same manifest, dataset and configuration produce the
same classifications and the same metric values. No provider is called; the live demonstration is
a separate, approved step (revision 2.13, decision 2).
"""

from __future__ import annotations

import json
import re

import pytest

from app.api.postgres_readers import PostgresDiscrepancyReader
from app.evaluation.runner import BacktestRunner, account_budget_ref
from app.explain.budget import configure_budgets, record_price
from app.explain.client import ProviderResponse
from app.explain.first_party import FIRST_PARTY_SOURCES, FirstPartyEvidenceSource
from app.explain.g5a import PacedClient
from app.explain.orchestration import queued_live_jobs
from app.explain.worker import live_job_refs, run_pass
from app.ingest.payload_store import PayloadStore
from tests.api.conftest import make_client
from tests.integration.wave4.test_automatic_explanation import _detect, _settings
from tests.integration.wave4.test_backtest_runner import CONFIG
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support.contract import assert_conforms
from tests.support.db import connect
from tests.support.explain_fakes import attribution, completion

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-02", "REP-03", "OUT-05", level="foundation"),
]


class CitingClient:
    """Cites the first evidence item of the packet it is sent, as `classification`."""

    def __init__(self, classification: str):
        self.classification = classification
        self.calls: list[bytes] = []

    def complete(self, request_body: bytes) -> ProviderResponse:
        self.calls.append(request_body)
        cited = [int(i) for i in re.findall(rb'evidence_id\\?"\s*:\s*(\d+)', request_body)][:1]
        return ProviderResponse(
            200, completion(attribution(cited, classification=self.classification)), 900
        )


def test_the_live_path_end_to_end_offline(fresh_db, tmp_path):
    settings = _settings(fresh_db, (tmp_path / "payloads").as_uri())
    store = PayloadStore(tmp_path / "payloads")
    with connect(fresh_db, autocommit=True) as conn:
        configure_budgets(conn, cap_cents=1000, daily_calls=25)  # the worker's own ledgers
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder rates from the acceptance record, not a quoted price",
        )
        scope = _detect(fresh_db, refs=live_job_refs(settings), scope="exit-live")
        (job,) = queued_live_jobs(conn)  # the detector queued it; nothing else did
        client = CitingClient("liquidity_driven")
        assert run_pass(conn, store, PacedClient(client, pace=0, max_calls=1), settings) == {
            job: "done"
        }
        discrepancy = conn.execute(
            "SELECT d.id FROM discrepancies d JOIN explanation_jobs j "
            "ON j.episode_id = d.episode_id AND j.episode_revision = d.episode_revision "
            "WHERE j.id = %s AND d.scope_id = %s ORDER BY d.id LIMIT 1",
            (job, scope),
        ).fetchone()[0]
    assert len(client.calls) == 1
    api = make_client(discrepancies=PostgresDiscrepancyReader(fresh_db))
    detail = api.get(f"/api/discrepancies/{discrepancy}")
    assert_conforms("get", "/api/discrepancies/{id}", detail)
    body = detail.json()
    assert body["explanation_state"] == "done"
    assert body["attribution"]["classification"] == "liquidity_driven"
    assert {e["source_id"] for e in body["attribution"]["evidence"]} == FIRST_PARTY_SOURCES
    assert body["screening_label"] == "experimental"


@pytest.mark.req("REP-03", level="foundation")
def test_d4_replay_is_reproducible_from_the_same_manifest_dataset_and_configuration(
    fresh_db, tmp_path
):
    ids = ev.discrepancies(fresh_db)
    store = PayloadStore(tmp_path / "payloads")
    with connect(fresh_db, autocommit=True) as conn:
        x.money_world(conn)
        analyst = x.human(conn, privileged=True)
        conn.execute(
            "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
            "updated_at) VALUES (%s, 'account', %s, 1000, 25, now())",
            (account_budget_ref(analyst), analyst),
        )
        dataset = ev.dataset(
            conn, analyst, [ev.case(ids[0], "stale_pricing"), ev.case(ids[1], "liquidity_driven")]
        )
        runs = [ev.run(conn, analyst, dataset) for _ in range(2)]
        outcomes, figures, manifests, packets = [], [], [], []
        for run in runs:
            runner = BacktestRunner(
                conn=conn,
                payload_store=store,
                evidence_source=FirstPartyEvidenceSource(conn),
                client=CitingClient("stale_pricing"),
                config=CONFIG,
            )
            assert runner.run(run) == "completed"
            outcomes.append(
                conn.execute(
                    "SELECT case_key, outcome_class FROM run_case_results WHERE run_id = %s "
                    "ORDER BY case_key",
                    (run,),
                ).fetchall()
            )
            figures.append(
                conn.execute(
                    "SELECT metric, numerator, denominator, value, method_version "
                    "FROM backtest_results WHERE run_id = %s ORDER BY metric",
                    (run,),
                ).fetchall()
            )
            manifests.append(
                conn.execute(
                    "SELECT manifest_sha256 FROM run_input_manifests WHERE run_id = %s", (run,)
                ).fetchone()[0]
            )
            packets.append(
                conn.execute(
                    "SELECT b.packet_sha256 FROM run_case_inputs i JOIN explanation_job_evidence b "
                    "ON b.job_id = i.explanation_job_id WHERE i.run_id = %s ORDER BY i.case_key",
                    (run,),
                ).fetchall()
            )
    assert bytes(manifests[0]) == bytes(manifests[1])  # the same pinned inputs
    assert packets[0] == packets[1]  # byte-identical requests: same evidence, same cutoffs
    assert outcomes[0] == outcomes[1] == [(str(i), "stale_pricing") for i in sorted(ids)]
    assert figures[0] == figures[1]
    assert json.dumps([list(map(str, f)) for f in figures[0]])  # the figures are concrete values
