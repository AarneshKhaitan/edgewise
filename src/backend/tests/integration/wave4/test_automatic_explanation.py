"""Automatic explanation: the live detector queues, one worker drains (record revision 2.13).

Decisions 1, 3, 4 and 5: a job is queued in the transaction that produces a new live episode
revision and never for an older one; the worker drains queued jobs serially, recovering any queued
while it was down; evidence is first-party market data only, against the versioned 70 s freshness
reference; `information_driven` is refused on first-party-only evidence; a budget stop defers; a
disabled model path sends nothing and leaves jobs queued. Every provider is a FakeClient.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from app.core.config import Settings
from app.detector.worker import DetectorConfig, _queue_if_new, consume_batch
from app.explain.budget import configure_budgets, record_price
from app.explain.client import ProviderResponse
from app.explain.demo_news import DemoNewsEvidenceSource
from app.explain.first_party import (
    FIRST_PARTY_SOURCES,
    LIQUIDITY_NOTE,
    FirstPartyEvidenceSource,
    live_policy,
)
from app.explain.g5a import DEFAULT_PACE_SECONDS, PacedClient
from app.explain.orchestration import queued_live_jobs
from app.explain.pipeline import ExplanationPipeline
from app.explain.validator import Rejected, validate
from app.explain.worker import (
    WorkerRefused,
    check_startup,
    live_job_refs,
    pace_seconds_from,
    pipeline_config,
    run_explain_worker,
    run_pass,
)
from app.ingest.payload_store import PayloadStore
from tests.integration.g3a.test_0010_detector import _backlog_history
from tests.support import evaluation as ev
from tests.support import explain as x
from tests.support.contract import assert_conforms
from tests.support.explain_fakes import FakeClient, attribution, completion, ok

pytestmark = [
    pytest.mark.requires_services,
    pytest.mark.req("FR-16", "VAL-03", "VAL-05", "RES-01", level="foundation"),
]


def _settings(url: str, blob: str, **over) -> Settings:
    return Settings(
        _env_file=None,
        environment="development",
        database_url=url,
        redis_url="redis://unused:6379/0",
        blob_uri=blob,
        llm_price_ref="groq-test-p1",
        **over,
    )


@pytest.fixture
def world(fresh_db, tmp_path):
    settings = _settings(fresh_db, (tmp_path / "payloads").as_uri())
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        configure_budgets(conn, cap_cents=1000, daily_calls=25)
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=75,
            source="placeholder rates from the acceptance record, not a quoted price",
        )
        yield conn, PayloadStore(tmp_path / "payloads"), settings


def _detect(url: str, *, refs, scope: str, repeats: int = 2) -> int:
    """A live scope whose same gap qualifies `repeats` times: one episode, one revision."""
    quotes = []
    for i in range(repeats):
        at = ev.T_EARLY + timedelta(seconds=30 * i)
        quotes += [(0, Decimal(".70"), None, at), (1, Decimal(".50"), None, at)]
    derivation, _ = _backlog_history(url, quotes)
    return consume_batch(url, DetectorConfig(scope, derivation, batch_size=20, explain=refs))[
        "scope_id"
    ]


def _jobs(conn, scope: int) -> list[tuple]:
    return conn.execute(
        "SELECT j.episode_id, j.episode_revision, j.state, j.run_id, j.cutoff_at = r.created_at, "
        "j.requested_by FROM explanation_jobs j JOIN episodes e ON e.id = j.episode_id "
        "JOIN episode_revisions r ON r.episode_id = j.episode_id AND r.revision = j.episode_revision "
        "WHERE e.scope_id = %s ORDER BY j.id",
        (scope,),
    ).fetchall()


# --- the detector queues (decision 5) ----------------------------------------------------------------


def test_the_live_detector_queues_one_job_per_new_episode_revision(world):
    conn, _, settings = world
    url = settings.database_url
    scope = _detect(url, refs=live_job_refs(settings), scope="auto-live")
    revisions = conn.execute(
        "SELECT DISTINCT d.episode_id, d.episode_revision FROM discrepancies d WHERE d.scope_id = %s",
        (scope,),
    ).fetchall()
    assert x.count(conn, "discrepancies", "scope_id = %s", (scope,)) >= 2  # qualified repeatedly
    jobs = _jobs(conn, scope)
    system = x.system_analyst(conn)
    assert [(e, r) for e, r, *_ in jobs] == sorted(revisions)  # exactly one per revision
    assert all(j[2:] == ("queued", None, True, system) for j in jobs)  # cutoff = the revision's
    assert queued_live_jobs(conn) == [
        r[0] for r in conn.execute("SELECT id FROM explanation_jobs ORDER BY id").fetchall()
    ]


def test_without_orchestration_the_detector_queues_nothing(world):
    conn, _, settings = world
    scope = _detect(settings.database_url, refs=None, scope="auto-off")
    assert x.count(conn, "discrepancies", "scope_id = %s", (scope,)) >= 1
    assert _jobs(conn, scope) == []


def test_an_existing_revision_is_never_backfilled(world):
    conn, _, settings = world
    scope = _detect(settings.database_url, refs=None, scope="auto-old")
    episode, revision, created_seq = conn.execute(
        "SELECT r.episode_id, r.revision, r.created_seq FROM episode_revisions r "
        "JOIN episodes e ON e.id = r.episode_id WHERE e.scope_id = %s",
        (scope,),
    ).fetchone()
    with conn.transaction():  # a later input of the same revision: not the one that produced it
        _queue_if_new(conn, episode, revision, created_seq + 1, live_job_refs(settings))
    assert _jobs(conn, scope) == []
    with conn.transaction():
        _queue_if_new(conn, episode, revision, created_seq, live_job_refs(settings))
        _queue_if_new(conn, episode, revision, created_seq, live_job_refs(settings))
    assert len(_jobs(conn, scope)) == 1  # the one-job-per-live-revision key: idempotent


# --- first-party evidence (decisions 3 and 4) -----------------------------------------------------------


def test_first_party_evidence_is_deterministic_market_data_with_the_policy_reference(world):
    conn, _, settings = world
    scope = _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-evidence")
    episode, cutoff = conn.execute(
        "SELECT j.episode_id, j.cutoff_at FROM explanation_jobs j JOIN episodes e "
        "ON e.id = j.episode_id WHERE e.scope_id = %s",
        (scope,),
    ).fetchone()
    source = FirstPartyEvidenceSource(conn)
    items = source.candidates(episode_id=episode, cutoff=cutoff)
    assert items == source.candidates(episode_id=episode, cutoff=cutoff)  # deterministic
    assert {i.source_id for i in items} == FIRST_PARTY_SOURCES
    assert all(i.available_at <= cutoff for i in items)
    facts = [json.loads(i.body) for i in items]
    ref, freshness = live_policy()
    assert (ref, freshness) == ("wave2-live-policy-v2", Decimal(70))
    ages = [f for f in facts if f["kind"] == "quote_age"]
    books = [f for f in facts if f["kind"] == "liquidity_context"]
    assert len(ages) == len(books) == 2  # one of each per compared venue
    assert {f["policy_ref"] for f in ages} == {ref}
    assert {f["freshness_seconds"] for f in ages} == {"70"}
    assert all(f["beyond_freshness"] == (Decimal(f["age_seconds"]) > 70) for f in ages)
    assert {f["note"] for f in books} == {LIQUIDITY_NOTE}  # context, never a cause
    assert all(f["book_state"] in ("two_sided", "one_sided", "empty") for f in books)
    # revision 2.14 row 7: each age against the freshest compared quote, and the ask's basis
    gaps = [Decimal(f["older_than_freshest_quote_by_seconds"]) for f in ages]
    assert min(gaps) == 0 and all(g >= 0 for g in gaps)
    assert all(f["ask_basis"] in ("direct", "implied_from_opposite_bid", None) for f in books)
    assert all((f["ask_basis"] is None) == (f["ask"] is None) for f in books)
    assert all(i.source_ref.startswith("observed-age-v4:") for i in items)
    assert all(f["alignment_seconds"] == "15" for f in ages)  # the live policy's own window
    assert all(
        f["lags_freshest_beyond_alignment"]
        == (Decimal(f["older_than_freshest_quote_by_seconds"]) > 15)
        for f in ages
    )
    # revision 2.14 row 8: a live episode never receives simulated news
    assert DemoNewsEvidenceSource(conn).candidates(episode_id=episode, cutoff=cutoff) == []
    assert source.candidates(episode_id=episode, cutoff=cutoff - timedelta(days=1)) == []


def test_information_driven_is_refused_on_first_party_only_evidence():
    snapshot = {1: ev.T_EARLY}
    content = json.dumps(attribution([1], classification="information_driven"))
    with pytest.raises(Rejected) as refused:
        validate(content, snapshot=snapshot, cutoff=ev.T_LATE, first_party_only=True)
    assert refused.value.outcome == "citation_invalid" and "news evidence" in refused.value.reason
    # the contract keeps the category: with news-capable evidence it still validates
    assert validate(content, snapshot=snapshot, cutoff=ev.T_LATE).classification == (
        "information_driven"
    )
    for allowed in ("stale_pricing", "liquidity_driven"):
        body = json.dumps(attribution([1], classification=allowed))
        assert validate(body, snapshot=snapshot, cutoff=ev.T_LATE, first_party_only=True)


def test_the_pipeline_refuses_information_driven_on_first_party_evidence(world):
    conn, store, settings = world
    scope = _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-info")
    (job,) = [
        r[0]
        for r in conn.execute(
            "SELECT j.id FROM explanation_jobs j JOIN episodes e ON e.id = j.episode_id "
            "WHERE e.scope_id = %s",
            (scope,),
        ).fetchall()
    ]
    client = FakeClient()
    pipeline = ExplanationPipeline(
        conn=conn,
        payload_store=store,
        evidence_source=FirstPartyEvidenceSource(conn),
        client=client,
        config=pipeline_config(settings),
    )
    pipeline.bind(job)
    cited = [
        r[0]
        for r in conn.execute(
            "SELECT s.evidence_item_id FROM explanation_job_evidence b JOIN evidence_snapshot_items s "
            "ON s.snapshot_id = b.evidence_snapshot_id WHERE b.job_id = %s ORDER BY 1 LIMIT 1",
            (job,),
        ).fetchall()
    ]
    client.responses += [
        ok(completion(attribution(cited, classification="information_driven")))
    ] * 4
    assert pipeline.run(job) == "failed"
    outcomes = [
        r[0]
        for r in conn.execute(
            "SELECT outcome FROM explanation_attempt_results WHERE job_id = %s ORDER BY attempt_no",
            (job,),
        ).fetchall()
    ]
    assert outcomes == ["citation_invalid"] * 4  # every retry re-sent the same bound packet
    assert len(set(client.calls)) == 1
    assert x.count(conn, "explanations", "job_id = %s", (job,)) == 0


# --- the worker drains (decisions 1 and 5) ----------------------------------------------------------------


def test_the_worker_drains_queued_jobs_serially_with_first_party_evidence(world):
    conn, store, settings = world
    scope = _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-drain")
    (job,) = queued_live_jobs(conn)
    fake = FakeClient([ok(completion(attribution([], classification="unresolved")))])
    states = run_pass(conn, store, PacedClient(fake, pace=0, max_calls=4), settings)
    assert states == {job: "done"}
    assert conn.execute(
        "SELECT classification FROM explanations WHERE job_id = %s", (job,)
    ).fetchone() == ("unresolved",)
    sources = {
        r[0]
        for r in conn.execute(
            "SELECT i.source_id FROM explanation_job_evidence b JOIN evidence_snapshot_items s "
            "ON s.snapshot_id = b.evidence_snapshot_id JOIN evidence_items i ON i.id = s.evidence_item_id "
            "WHERE b.job_id = %s",
            (job,),
        ).fetchall()
    }
    assert sources == FIRST_PARTY_SOURCES  # bound before inference, first-party only
    assert len(fake.calls) == 1
    assert run_pass(conn, store, PacedClient(fake, pace=0, max_calls=4), settings) == {}
    assert _jobs(conn, scope)[0][2] == "done"


def test_a_spent_call_cap_leaves_jobs_queued_for_a_later_approved_run(world):
    conn, store, settings = world
    _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-cap")
    (job,) = queued_live_jobs(conn)
    fake = FakeClient()
    assert run_pass(conn, store, PacedClient(fake, pace=0, max_calls=0), settings) == {
        job: "queued"
    }
    assert fake.calls == [] and queued_live_jobs(conn) == [job]


def test_a_budget_stop_defers_never_resolves(world):
    conn, store, settings = world
    conn.execute("UPDATE budget_ledger SET cap_cents = 0")
    _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-budget")
    (job,) = queued_live_jobs(conn)
    fake = FakeClient()
    assert run_pass(conn, store, PacedClient(fake, pace=0, max_calls=4), settings) == {
        job: "deferred"
    }
    assert conn.execute(
        "SELECT defer_reason FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("budget_exhausted",)
    assert fake.calls == [] and x.count(conn, "explanations") == 0


def test_with_the_model_disabled_the_worker_sends_nothing_and_jobs_stay_queued(world):
    conn, _, settings = world
    _detect(settings.database_url, refs=live_job_refs(settings), scope="auto-disabled")
    queued = queued_live_jobs(conn)
    fake = FakeClient()
    run_explain_worker(settings, max_calls=4, stop_requested=lambda: True, log=_Log(), client=fake)
    assert fake.calls == [] and queued_live_jobs(conn) == queued


@pytest.mark.parametrize(
    ("over", "cap", "message"),
    [
        ({"llm_max_concurrency": 2}, 4, "one job at a time"),
        ({}, None, "EDGEWISE_EXPLAIN_MAX_CALLS"),
        ({}, 0, "EDGEWISE_EXPLAIN_MAX_CALLS"),
        ({"blob_uri": None}, 4, "EDGEWISE_BLOB_URI"),
    ],
)
def test_the_worker_refuses_to_start_outside_its_process_local_limits(tmp_path, over, cap, message):
    base = {"blob_uri": (tmp_path / "p").as_uri()} | over
    settings = _settings("postgresql://u:p@db/x", base.pop("blob_uri"), **base)
    with pytest.raises(WorkerRefused, match=message):
        check_startup(settings, cap)


@pytest.mark.parametrize(
    ("raw", "pace"), [(None, DEFAULT_PACE_SECONDS), ("", DEFAULT_PACE_SECONDS), ("15", 15.0)]
)
def test_the_operator_may_shorten_the_pace_down_to_its_floor(raw, pace):
    assert pace_seconds_from(raw) == pace


@pytest.mark.parametrize("raw", ["9.9", "0", "-5", "fast", "nan"])
def test_a_pace_below_the_floor_refuses_to_start(raw):
    with pytest.raises(WorkerRefused, match="EDGEWISE_EXPLAIN_PACE_SECONDS"):
        pace_seconds_from(raw)


class _Log:
    def info(self, *_args, **_kw) -> None:
        pass


@pytest.mark.parametrize(("flag", "queues"), [(None, False), ("0", False), ("1", True)])
def test_both_live_detection_paths_queue_only_when_the_operator_opts_in(
    monkeypatch, tmp_path, flag, queues
):
    from app.explain.worker import detector_explain_refs
    from app.ingest.live_session import detector_config

    if flag is None:
        monkeypatch.delenv("EDGEWISE_DETECT_QUEUE_EXPLANATIONS", raising=False)
    else:
        monkeypatch.setenv("EDGEWISE_DETECT_QUEUE_EXPLANATIONS", flag)
    settings = _settings("postgresql://u:p@db/x", (tmp_path / "p").as_uri())
    refs = detector_explain_refs(settings)
    assert (refs == live_job_refs(settings)) if queues else refs is None
    policy = json.loads(
        (
            Path(__file__).resolve().parents[5] / "config" / "wave4" / "live-policy-v2.json"
        ).read_text()
    )
    assert detector_config(policy, 1, refs).explain == refs  # the bounded live session's detector


def test_spend_needs_a_real_price_and_operator_configured_ledgers(fresh_db, tmp_path):
    from app.explain.g5a import G5aRefused
    from app.explain.worker import check_spend_preconditions

    settings = _settings(fresh_db, (tmp_path / "p").as_uri())
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        with pytest.raises(G5aRefused, match="no llm_prices row"):
            check_spend_preconditions(conn, settings)
        record_price(
            conn,
            price_ref="groq-test-p1",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=60,
            source="placeholder",
        )
        with pytest.raises(G5aRefused, match="placeholder"):
            check_spend_preconditions(conn, settings)
        real = settings.model_copy(update={"llm_price_ref": "groq-test-real"})
        record_price(
            conn,
            price_ref="groq-test-real",
            provider="groq",
            model_id="openai/gpt-oss-120b",
            input_cents_per_mtok=15,
            output_cents_per_mtok=60,
            source="a recorded rate for this test",
        )
        with pytest.raises(WorkerRefused, match="ledgers"):
            check_spend_preconditions(conn, real)
        configure_budgets(conn, cap_cents=10, daily_calls=2)
        check_spend_preconditions(conn, real)


# --- the process-level call cap stops locally, before any reservation (revision 2.13, row 8) ----------


def _ledgers(url: str) -> dict:
    with psycopg.connect(url, autocommit=True) as c:
        return {
            ref: (reserved, spent)
            for ref, reserved, spent in c.execute(
                "SELECT budget_ref, reserved_cents, spent_cents FROM budget_ledger "
                "WHERE budget_ref IN ('system', 'account:system') ORDER BY budget_ref"
            ).fetchall()
        }


class _WatchedCap(PacedClient):
    """Records both ledgers the moment the cap first refuses, i.e. just before the local stop."""

    def __init__(self, inner, *, max_calls: int, url: str):
        super().__init__(inner, pace=0, max_calls=max_calls)
        self.url, self.at_block = url, None

    def has_capacity(self) -> bool:
        free = super().has_capacity()
        if not free and self.at_block is None:
            self.at_block = _ledgers(self.url)
        return free


def _money(conn, job: int) -> tuple[int, int, list]:
    reservations = x.count(conn, "budget_reservations", "job_id = %s", (job,))
    settlements = conn.execute(
        "SELECT disposition, amount_cents, ledger_charge_cents FROM budget_reservation_settlements "
        "WHERE job_id = %s ORDER BY attempt_no",
        (job,),
    ).fetchall()
    return reservations, len(settlements), settlements


BUSY = ProviderResponse(503, b'{"error": "busy"}', 900, "provider_error")


def test_two_calls_reach_the_provider_and_a_third_is_stopped_locally_without_money(world):
    conn, store, settings = world
    _detect(settings.database_url, refs=live_job_refs(settings), scope="cap-two")
    (job,) = queued_live_jobs(conn)
    fake = FakeClient([BUSY, BUSY])  # two handed-off attempts, each answered with an error
    cap = _WatchedCap(fake, max_calls=2, url=settings.database_url)
    assert run_pass(conn, store, cap, settings) == {job: "deferred"}
    assert len(fake.calls) == 2 and cap.calls == 2  # exactly the first two reached the provider
    assert conn.execute(
        "SELECT state, defer_reason FROM explanation_jobs WHERE id = %s", (job,)
    ).fetchone() == ("deferred", "local_call_cap")
    assert x.count(conn, "explanation_attempts", "job_id = %s", (job,)) == 2  # none for the third
    reservations, settled, _ = _money(conn, job)
    assert (reservations, settled) == (2, 2)  # the blocked attempt reserved and settled nothing
    assert cap.at_block is not None and _ledgers(settings.database_url) == cap.at_block
    assert x.count(conn, "explanations", "job_id = %s", (job,)) == 0  # never a result


def test_the_local_stop_is_visible_as_a_deferral_with_its_reason(world):
    from app.api.postgres_readers import PostgresDiscrepancyReader
    from app.explain import live_preflight
    from tests.api.conftest import make_client

    conn, store, settings = world
    scope = _detect(settings.database_url, refs=live_job_refs(settings), scope="cap-visible")
    assert len(queued_live_jobs(conn)) == 1
    run_pass(conn, store, PacedClient(FakeClient([BUSY]), pace=0, max_calls=1), settings)
    status = live_preflight.status(conn)
    assert status["live_defer_reasons"] == {"local_call_cap": 1}
    assert status["live_provider_attempts"] == 1
    discrepancy = conn.execute(
        "SELECT id FROM discrepancies WHERE scope_id = %s ORDER BY id LIMIT 1", (scope,)
    ).fetchone()[0]
    detail = (
        make_client(discrepancies=PostgresDiscrepancyReader(settings.database_url))
        .get(f"/api/discrepancies/{discrepancy}")
        .json()
    )
    assert detail["explanation_state"] == "deferred" and detail["attribution"] is None


def test_a_post_handoff_timeout_keeps_the_conservative_charge(world):
    conn, store, settings = world
    _detect(settings.database_url, refs=live_job_refs(settings), scope="cap-timeout")
    (job,) = queued_live_jobs(conn)
    before = _ledgers(settings.database_url)
    fake = FakeClient([ProviderResponse(None, None, 60000, "timeout")])  # sent; answer unknown
    cap = _WatchedCap(fake, max_calls=1, url=settings.database_url)
    assert run_pass(conn, store, cap, settings) == {job: "deferred"}
    assert len(fake.calls) == 1
    reservations, settled, rows = _money(conn, job)
    assert (reservations, settled) == (1, 1)
    ((disposition, amount, charge),) = rows
    assert disposition == "reclaimed" and charge == amount > 0  # charged in full: it may have run
    after = _ledgers(settings.database_url)
    for ref in after:
        assert after[ref][0] == before[ref][0]  # nothing left reserved
        assert after[ref][1] - before[ref][1] == charge  # the full reservation, on each ledger
    assert after == cap.at_block  # and the local stop that followed added nothing


def test_the_pacer_reports_its_capacity():
    paced = PacedClient(FakeClient([ok(b"a")]), pace=0, max_calls=1)
    assert paced.has_capacity()
    paced.complete(b"x")
    assert not paced.has_capacity()


def test_a_spent_cap_defers_the_job_in_progress_and_leaves_an_unstarted_job_queued(world):
    """Both outcomes of a spent cap in one drain (revision 2.13, row 8): the job in progress is
    deferred `local_call_cap` with nothing further reserved or charged; the next queued job is
    never started and stays queued for a future approved run."""
    conn, store, settings = world
    _detect(settings.database_url, refs=live_job_refs(settings), scope="cap-first")
    _detect(settings.database_url, refs=live_job_refs(settings), scope="cap-second")
    first, second = queued_live_jobs(conn)  # oldest first
    fake = FakeClient([BUSY, BUSY])  # the first job's two attempts reach the provider and fail
    cap = _WatchedCap(fake, max_calls=2, url=settings.database_url)
    assert run_pass(conn, store, cap, settings) == {first: "deferred", second: "queued"}
    assert len(fake.calls) == 2  # no third request, for either job
    assert conn.execute(
        "SELECT state, defer_reason FROM explanation_jobs WHERE id = %s", (first,)
    ).fetchone() == ("deferred", "local_call_cap")
    assert _money(conn, first)[:2] == (2, 2)  # two handed-off attempts, nothing for the stop
    assert conn.execute(
        "SELECT state, defer_reason, retry_count FROM explanation_jobs WHERE id = %s", (second,)
    ).fetchone() == ("queued", None, 0)
    untouched = {
        table: x.count(conn, table, "job_id = %s", (second,))
        for table in ("explanation_attempts", "budget_reservations", "explanation_job_evidence")
    }
    assert untouched == dict.fromkeys(untouched, 0)  # never bound, reserved or attempted
    assert _ledgers(settings.database_url) == cap.at_block  # the cap stop moved no money
    assert queued_live_jobs(conn) == [second]  # a later approved run will find it


# --- backtests started from the dashboard, drained by the same worker (revision 2.14, row 2) ---------


def _queued_backtest(conn, url: str) -> int:
    """A frozen dataset over two real discrepancies and a run queued exactly as the API creates it."""
    from app.evaluation.runner import account_budget_ref

    ids = ev.discrepancies(url)
    analyst = x.human(conn, privileged=True)
    conn.execute(
        "INSERT INTO budget_ledger (budget_ref, scope, account_id, cap_cents, daily_calls_cap, "
        "updated_at) VALUES (%s, 'account', %s, 1000, 25, now())",
        (account_budget_ref(analyst), analyst),
    )
    dataset = ev.dataset(
        conn, analyst, [ev.case(ids[0], "stale_pricing"), ev.case(ids[1], "liquidity_driven")]
    )
    return ev.run(conn, analyst, dataset)


def test_with_the_model_off_a_queued_backtest_runs_and_every_case_is_deferred(world):
    from app.explain.worker import run_backtests

    conn, store, settings = world
    run = _queued_backtest(conn, settings.database_url)
    assert run_backtests(conn, store, None, settings) == {run: "completed"}
    outcomes = [
        r[0]
        for r in conn.execute(
            "SELECT outcome_class FROM run_case_results WHERE run_id = %s", (run,)
        ).fetchall()
    ]
    assert outcomes == ["deferred", "deferred"]  # settled as deferred, never classified
    assert x.count(conn, "explanation_attempts") == 0  # nothing reserved, nothing sent
    defer = {
        r[0]
        for r in conn.execute(
            "SELECT defer_reason FROM explanation_jobs WHERE run_id = %s", (run,)
        ).fetchall()
    }
    assert defer == {"provider_unavailable"}


def test_a_spent_cap_leaves_a_queued_backtest_queued(world):
    from app.explain.worker import run_backtests

    conn, store, settings = world
    run = _queued_backtest(conn, settings.database_url)
    fake = FakeClient()
    assert run_backtests(conn, store, PacedClient(fake, pace=0, max_calls=0), settings) == {
        run: "queued"
    }
    assert fake.calls == []
    assert conn.execute("SELECT state FROM backtest_runs WHERE id = %s", (run,)).fetchone() == (
        "queued",
    )


def test_with_the_model_on_a_backtest_explains_its_cases_from_first_party_evidence(world):
    from app.explain.worker import run_backtests
    from tests.integration.wave4.test_integration_exit import CitingClient

    conn, store, settings = world
    run = _queued_backtest(conn, settings.database_url)
    client = CitingClient("stale_pricing")
    assert run_backtests(conn, store, PacedClient(client, pace=0, max_calls=4), settings) == {
        run: "completed"
    }
    assert len(client.calls) == 2  # one call per case, within the cap
    outcomes = sorted(
        r[0]
        for r in conn.execute(
            "SELECT outcome_class FROM run_case_results WHERE run_id = %s", (run,)
        ).fetchall()
    )
    assert outcomes == ["stale_pricing", "stale_pricing"]
    figures = {
        m: (n, d)
        for m, n, d in conn.execute(
            "SELECT metric, numerator, denominator FROM backtest_results WHERE run_id = %s", (run,)
        ).fetchall()
    }
    assert figures["coverage"] == (2, 2) and figures["accuracy"] == (1, 2)


def test_a_run_detail_serves_each_cases_explanation_and_never_its_label(world):
    from app.api.postgres_readers import PostgresEvaluationReader
    from app.explain.worker import run_backtests
    from tests.api.conftest import make_client
    from tests.integration.wave4.test_integration_exit import CitingClient

    conn, store, settings = world
    run = _queued_backtest(conn, settings.database_url)
    run_backtests(
        conn, store, PacedClient(CitingClient("stale_pricing"), pace=0, max_calls=4), settings
    )
    client = make_client(evaluation=PostgresEvaluationReader(settings.database_url))
    response = client.get(f"/api/backtests/{run}")
    assert_conforms("get", "/api/backtests/{id}", response)
    cases = response.json()["cases"]
    assert len(cases) == 2
    for case in cases:
        assert set(case) == {
            "case_id",
            "event",
            "explanation_state",
            "outcome",
            "defer_reason",
            "attribution",
        }
        assert case["explanation_state"] == "done" and case["outcome"] == "stale_pricing"
        assert case["attribution"]["classification"] == "stale_pricing"
        assert {e["source_id"] for e in case["attribution"]["evidence"]} == FIRST_PARTY_SOURCES
        assert all(e["title"] for e in case["attribution"]["evidence"])
    assert (
        "liquidity_driven" not in response.text
    )  # the second case's reference label never appears
