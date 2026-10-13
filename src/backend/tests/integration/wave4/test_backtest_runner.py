"""The backtest runner end to end against a fake provider (record §5.4, §7.1–§7.4; MR-A replay).

C-3, C-7, C-8, C-11, C-21, A-6. No real provider is called: the model path is either absent (the
job is deferred, never classified) or a FakeClient that reads the bound packet it was sent. Each
case is explained at its own cutoff, and recovery resumes a run under a new epoch while the lost
epoch's work stays as it was.
"""

from __future__ import annotations

import ast
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from app.evaluation import metrics
from app.evaluation.lease import Capability
from app.evaluation.runner import BacktestRunner, RunnerConfig, account_budget_ref, queued_runs
from app.explain.client import ProviderResponse
from app.explain.evidence import EvidenceCandidate, FixtureEvidenceSource
from app.explain.pipeline import PipelineConfig
from app.ingest.payload_store import PayloadStore
from tests.api.conftest import make_client
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support.db import connect
from tests.support.explain_fakes import attribution, completion

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("PROC-02", "REP-03", "OUT-03", "EVAL-04", level="foundation"),
]

APP = Path(__file__).resolve().parents[3] / "app"
CONFIG = RunnerConfig(
    lease_ttl="15 minutes",
    pipeline=PipelineConfig(price_ref=x.PRICE_REF, system_budget_ref=x.SYSTEM_REF),
)


class PacketClient:
    """Answers every request by citing the first evidence item of the packet it was sent."""

    def __init__(self, classification: str = "stale_pricing"):
        self.classification = classification
        self.calls: list[bytes] = []

    def complete(self, request_body: bytes) -> ProviderResponse:
        self.calls.append(request_body)
        cited = [int(i) for i in re.findall(rb'evidence_id\\?"\s*:\s*(\d+)', request_body)][:1]
        body = completion(attribution(cited, classification=self.classification))
        return ProviderResponse(200, body, 900)


def _candidates(w: dict) -> list[EvidenceCandidate]:
    first, second = w["cutoffs"]
    early = first - timedelta(hours=1)  # before both cases' cutoffs
    between = first + (second - first) / 2  # after the early case's cutoff, before the late one's
    return [
        EvidenceCandidate(
            "first-party", "quote-age-1", "stale quote", b"quote age 900s", None, early
        ),
        EvidenceCandidate("first-party", "spread-2", "wide spread", b"spread 0.2", None, between),
    ]


@pytest.fixture
def world(fresh_db, tmp_path):
    """Two cases (stale_pricing early, liquidity_driven late) in a frozen dataset, a queued run
    requested by an analyst who owns its account ledger."""
    ids = ev.discrepancies(fresh_db)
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
        run = ev.run(conn, analyst, dataset)
        cutoffs = [
            conn.execute("SELECT detected_at FROM discrepancies WHERE id = %s", (i,)).fetchone()[0]
            for i in ids
        ]
    assert cutoffs[0] < cutoffs[1]
    return fresh_db, {
        "cutoffs": cutoffs,
        "ids": ids,
        "analyst": analyst,
        "dataset": dataset,
        "run": run,
        "store": PayloadStore(tmp_path / "payloads"),
    }


def _runner(conn, w, client, source=None):
    return BacktestRunner(
        conn=conn,
        payload_store=w["store"],
        evidence_source=source or FixtureEvidenceSource(_candidates(w)),
        client=client,
        config=CONFIG,
    )


def _results(conn, run) -> dict[str, tuple]:
    return {
        key: (outcome, epoch)
        for key, outcome, epoch in conn.execute(
            "SELECT case_key, outcome_class, epoch FROM run_case_results WHERE run_id = %s",
            (run,),
        ).fetchall()
    }


# --- the run, start to finish -----------------------------------------------------------------------


@pytest.mark.req("PROC-02", "EVAL-04", level="foundation")
def test_a_run_explains_each_case_at_its_own_cutoff_and_completes_with_its_metrics(world):
    url, w = world
    client = PacketClient("stale_pricing")
    source = FixtureEvidenceSource(_candidates(w))
    with connect(url, autocommit=True) as conn:
        assert queued_runs(conn) == [w["run"]]
        assert _runner(conn, w, client, source).run(w["run"]) == "completed"
        early, late = (str(i) for i in w["ids"])
        assert _results(conn, w["run"]) == {
            early: ("stale_pricing", 1),
            late: ("stale_pricing", 1),
        }
        # C-21: each case's snapshot is at its own cutoff, and the early one never saw later evidence
        rows = conn.execute(
            "SELECT i.case_key, i.cutoff_at = d.detected_at, s.item_count FROM run_case_inputs i "
            "JOIN evidence_snapshots s ON s.id = i.evidence_snapshot_id "
            "JOIN discrepancies d ON d.id::text = i.case_key WHERE i.run_id = %s ORDER BY i.case_key",
            (w["run"],),
        ).fetchall()
        assert sorted(rows) == sorted([(early, True, 1), (late, True, 2)])
        assert len(client.calls) == 2 and source.queries == 2  # one bind per case, no re-query
        figures = {
            m: (n, d, v)
            for m, n, d, v in conn.execute(
                "SELECT metric, numerator, denominator, value FROM backtest_results "
                "WHERE run_id = %s",
                (w["run"],),
            ).fetchall()
        }
        assert {m: (n, d) for m, (n, d, _) in figures.items()} == {
            "coverage": (2, 2),
            "accuracy": (1, 2),
            "ambiguity": (0, 2),
            "model_unresolved": (0, 2),
        }
        assert queued_runs(conn) == []
    body = make_client_for(url).get(f"/api/backtests/{w['run']}").json()
    assert body["backtest"]["state"] == "completed"
    assert (body["backtest"]["bound_count"], body["backtest"]["attempted_count"]) == (2, 2)
    assert body["backtest"]["unfinished_count"] == 0
    analytics = make_client_for(url).get("/api/analytics").json()
    assert analytics["metadata"]["run_id"] == w["run"]
    assert analytics["figures"]["accuracy"]["value"] == 0.5
    assert analytics["figures"]["clv"]["state"] == "unavailable"


def make_client_for(url):
    from app.api.postgres_readers import PostgresEvaluationReader

    return make_client(evaluation=PostgresEvaluationReader(url))


def test_with_the_model_disabled_every_case_is_deferred_never_classified_or_sent(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        assert _runner(conn, w, None).run(w["run"]) == "completed"
        assert set(_results(conn, w["run"]).values()) == {("deferred", 1)}
        assert ev.count(conn, "explanation_attempts") == 0
        assert ev.count(conn, "budget_reservations") == 0
        assert conn.execute(
            "SELECT DISTINCT defer_reason FROM explanation_jobs WHERE run_id = %s", (w["run"],)
        ).fetchall() == [("provider_unavailable",)]
        coverage = conn.execute(
            "SELECT numerator, denominator FROM backtest_results WHERE run_id = %s "
            "AND metric = 'coverage'",
            (w["run"],),
        ).fetchone()
        assert coverage == (0, 2)  # deferred stays in the denominator (QP M3)


def test_c3_an_unsettled_case_makes_the_run_partial_and_keeps_it_out_of_analytics(world):
    url, w = world

    class Unreachable(PacketClient):
        def complete(self, request_body):
            raise RuntimeError("worker died mid-call")

    with connect(url, autocommit=True) as conn:
        with pytest.raises(RuntimeError):
            _runner(conn, w, Unreachable()).run(w["run"])
        state, reason = conn.execute(
            "SELECT state, failure_reason FROM backtest_runs WHERE id = %s", (w["run"],)
        ).fetchone()
        assert (state, reason) == ("failed", "RuntimeError")  # no case settled: failed, retained
        assert ev.count(conn, "run_case_inputs", "run_id = %s", (w["run"],)) == 1
        assert (
            ev.count(conn, "run_leases", "run_id = %s AND superseded_at IS NULL", (w["run"],)) == 0
        )
    figures = make_client_for(url).get("/api/analytics").json()["figures"]
    assert figures["coverage"]["reason"] == "no completed runs"


# --- recovery (C-11, A-30) ------------------------------------------------------------------------


@pytest.mark.req("PROC-02", level="foundation")
def test_c11_a_recovered_run_resumes_under_a_new_epoch_and_the_lost_work_is_scored(world):
    url, w = world
    early, late = (str(i) for i in w["ids"])
    with connect(url, autocommit=True) as conn:
        # a worker that bound the early case, then died with its 1-second lease
        conn.execute("SELECT start_backtest_run(%s)", (w["run"],))
        dead = conn.execute(
            "SELECT acquire_run_lease(%s, 'dead-worker', '1 second')", (w["run"],)
        ).fetchone()[0]
        lost = ev.case_job(
            conn,
            {**w, "capability": dead, "account_ref": account_budget_ref(w["analyst"])},
            early,
        )
        conn.execute("SELECT pg_sleep(1.1)")
        assert queued_runs(conn) == [w["run"]]
        client = PacketClient("liquidity_driven")
        assert _runner(conn, w, client).run(w["run"]) == "completed"
        assert _results(conn, w["run"]) == {
            early: ("failed", 2),  # the lost epoch's job can never finish: scored, not hidden
            late: ("liquidity_driven", 2),
        }
        assert conn.execute(
            "SELECT epoch, explanation_job_id FROM run_case_inputs WHERE run_id = %s "
            "AND case_key = %s",
            (w["run"], early),
        ).fetchone() == (1, lost["job"])  # the binding made under epoch 1 survives
        assert len(client.calls) == 1
        assert conn.execute(
            "SELECT array_agg(epoch ORDER BY epoch) FROM run_leases WHERE run_id = %s",
            (w["run"],),
        ).fetchone() == ([1, 2],)


def test_a_terminal_run_is_left_untouched(world):
    url, w = world
    with connect(url, autocommit=True) as conn:
        _runner(conn, w, None).run(w["run"])
        before = ev.count(conn, "run_leases", "run_id = %s", (w["run"],))
        assert _runner(conn, w, None).run(w["run"]) == "completed"
        assert ev.count(conn, "run_leases", "run_id = %s", (w["run"],)) == before


# --- structural checks ------------------------------------------------------------------------------


def test_the_capability_is_never_formatted():
    capability = Capability("f1" * 32)
    assert "f1" not in repr(capability) and "f1" not in str(capability)
    assert "f1" not in f"{capability}"
    with pytest.raises(TypeError):
        import pickle

        pickle.dumps(capability)


@pytest.mark.req("IN-04", "BR-09", level="foundation")
def test_c7_reference_labels_cannot_reach_explanation_input():
    """The modules that build the prompt never name the dataset tables or the label fields, the
    device of test_api_has_no_write_path applied to the pipeline (record §7.3)."""
    tables = re.compile(r"\b(eval_cases|eval_datasets|run_case_results)\b")
    labels = re.compile(r"\b(reference|rationale|evidence_ref|labeller_id)\b")
    sql = re.compile(r"\b(SELECT|FROM|JOIN)\b")

    def reaches_labels(s: str) -> bool:
        return bool(tables.search(s) or (sql.search(s) and labels.search(s)))

    assert reaches_labels("SELECT c.reference FROM eval_cases c")  # the check fires on a breach
    assert not reaches_labels("write-then-reference")  # and not on prose
    for name in ("canonical.py", "pipeline.py", "evidence.py", "validator.py", "schema.py"):
        tree = ast.parse((APP / "explain" / name).read_text(encoding="utf-8"))
        strings = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        imports = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + [
            a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
        ]
        assert not [s for s in strings if reaches_labels(s)], name
        # the lease's capability holder is the one evaluation type the pipeline may name
        reaching = [i for i in imports if i.startswith("app.evaluation")]
        assert reaching in ([], ["app.evaluation.lease"]), name


@pytest.mark.req("OUT-03", level="foundation")
def test_c8_metrics_report_their_denominators_and_an_empty_one_is_unavailable():
    computed = {m.name: m for m in metrics.compute([])}
    assert {n: (m.numerator, m.denominator, m.value) for n, m in computed.items()} == {
        "coverage": (0, 0, None),
        "accuracy": (0, 0, None),
        "ambiguity": (0, 0, None),
        "model_unresolved": (0, 0, None),
    }
    cases = [
        ("stale_pricing", "stale_pricing"),  # correct
        ("liquidity_driven", "unresolved"),  # an abstention scores incorrect (QP M4)
        ("ambiguous", "information_driven"),  # covered, but excluded from accuracy
        ("information_driven", None),  # unfinished: in both denominators, neither numerator
    ]
    got = {m.name: (m.numerator, m.denominator) for m in metrics.compute(cases)}
    assert got == {
        "coverage": (2, 4),
        "accuracy": (1, 3),
        "ambiguity": (1, 4),
        "model_unresolved": (1, 4),
    }


@pytest.mark.req("EVAL-04", level="foundation")
def test_c9_ambiguous_and_unresolved_references_are_distinct():
    got = {
        m.name: (m.numerator, m.denominator)
        for m in metrics.compute([("unresolved", "unresolved"), ("ambiguous", "unresolved")])
    }
    assert got["accuracy"] == (1, 1)  # an `unresolved` reference is scorable
    assert got["ambiguity"] == (1, 2)  # only `ambiguous` is excluded and counted as ambiguous
    assert got["model_unresolved"] == (2, 2)  # the model's abstentions, reported on their own


@pytest.mark.req("EVAL-04", level="foundation")
def test_model_unresolved_outcomes_are_their_own_rate_never_ambiguity():
    cases = [
        ("stale_pricing", "unresolved"),  # the model abstained on a labelled case
        ("unresolved", "unresolved"),  # a correct abstention
        ("unresolved", "stale_pricing"),  # a wrong attribution of an unresolved reference
        ("ambiguous", "liquidity_driven"),
    ]
    got = {m.name: (m.numerator, m.denominator) for m in metrics.compute(cases)}
    assert got["ambiguity"] == (1, 4)  # references only: an `unresolved` reference never counts
    assert got["model_unresolved"] == (2, 4)  # outcomes only, whatever the reference says
    assert got["accuracy"] == (1, 3)


CLAIMS = re.compile(
    r"\b(statistically significant|calibrated significance|final accuracy|PERF-06 (?:compliant|"
    r"passed|met)|meets PERF-06)\b",
    re.IGNORECASE,
)


def test_c10_nothing_claims_significance_final_accuracy_or_perf06():
    roots = [APP, APP.parents[2] / "frontend" / "src", APP.parents[3] / "docs" / "api"]
    hits = []
    for root in roots:
        for path in root.rglob("*"):
            if path.suffix in {".py", ".ts", ".tsx", ".json", ".yaml"} and path.is_file():
                text = path.read_text(encoding="utf-8", errors="ignore")
                hits += [f"{path.name}: {m.group(0)}" for m in CLAIMS.finditer(text)]
    assert hits == []
    assert CLAIMS.search("the run is PERF-06 compliant")  # the lint fires on a claim
    assert json.dumps(hits) == "[]"
