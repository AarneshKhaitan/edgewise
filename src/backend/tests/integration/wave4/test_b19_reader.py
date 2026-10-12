"""B19 through the API: the explanation state and the evidence panel come from the database.

WAVE-04-ACCEPTANCE §8, criteria A-33 and D-1. A real detector decision opens the episode; the
pipeline explains it against a fake provider; the Postgres reader serves the result, and the
response conforms to the contract.
"""

from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest

from app.api.postgres_readers import PostgresDiscrepancyReader
from app.detector.worker import DetectorConfig, consume_batch
from app.explain.budget import configure_budgets, record_price
from app.explain.evidence import EvidenceCandidate, FixtureEvidenceSource
from app.explain.pipeline import ExplanationPipeline, PipelineConfig
from app.ingest.payload_store import PayloadStore
from tests.api.conftest import make_client
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support.contract import assert_conforms
from tests.support.explain_fakes import FakeClient, attribution, completion, ok

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("OUT-05", "REP-03", level="foundation"),
]


def test_the_report_serves_state_and_cited_evidence_from_the_database(fresh_db, tmp_path):
    derivation, _ = _backlog_history(fresh_db)
    scope = consume_batch(fresh_db, DetectorConfig("b19", derivation, batch_size=10))["scope_id"]
    client = make_client(discrepancies=PostgresDiscrepancyReader(fresh_db))
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        did, episode, revision, detected = conn.execute(
            "SELECT id, episode_id, episode_revision, detected_at FROM discrepancies "
            "WHERE scope_id = %s ORDER BY seq LIMIT 1",
            (scope,),
        ).fetchone()
        assert (
            client.get(f"/api/discrepancies/{did}").json()["explanation_state"] == "not_requested"
        )

        configure_budgets(conn, cap_cents=1000, daily_calls=25)
        record_price(
            conn,
            price_ref="p",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder",
        )
        fake = FakeClient()
        evidence = [
            EvidenceCandidate(
                "fixture-news",
                f"item-{n}",
                f"Item {n}",
                f"body {n}".encode(),
                None,
                datetime(2000, 1, n, tzinfo=UTC),
            )
            for n in (1, 2)
        ]
        pipeline = ExplanationPipeline(
            conn=conn,
            payload_store=PayloadStore(tmp_path / "p"),
            evidence_source=FixtureEvidenceSource(evidence),
            client=fake,
            config=PipelineConfig(price_ref="p"),
        )
        job = pipeline.create_live_job(episode, revision, detected)
        page = client.get("/api/discrepancies?limit=10")
        assert page.json()["items"][0]["explanation_state"] == "queued"
        assert_conforms("get", "/api/discrepancies", page)

        pipeline._bind_if_needed(job)
        ids = [r[0] for r in conn.execute("SELECT id FROM evidence_items ORDER BY id DESC")]
        fake.responses.append(ok(completion(attribution(ids))))  # cited in reverse id order
        assert pipeline.run(job) == "done"

    detail = client.get(f"/api/discrepancies/{did}")
    assert_conforms("get", "/api/discrepancies/{id}", detail)
    body = detail.json()
    assert body["explanation_state"] == "done"
    assert body["attribution"]["classification"] == "information_driven"
    assert [e["source_ref"] for e in body["attribution"]["evidence"]] == ["item-2", "item-1"]
    assert all(e["source_id"] == "fixture-news" for e in body["attribution"]["evidence"])
