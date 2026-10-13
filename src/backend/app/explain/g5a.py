"""G5a: the bounded real structured-output spike (WAVE-04-ACCEPTANCE §3.1a, criterion A-10).

The only command in the repository that can call the model. It refuses — before touching the
database or the network — unless every D5 prerequisite holds:

* `--execute` is passed explicitly;
* settings enable the model, which itself needs the spend cap, a price reference, a tokenizer
  reference and `GROQ_API_KEY` from the ignored local `.env` (app.core.config);
* the referenced `llm_prices` row exists for this provider and model, with a source that is not a
  placeholder;
* the evidence file is development data explicitly marked `"held_out": false`;
* at most MAX_CASES episode revisions, and a report path that does not exist yet.

Calls are paced (Groq free tier: 8,000 tokens and 30 requests a minute) and hard-capped in number;
every attempt still goes through the transactional reservation ledger. The report carries figures,
never response bodies, prompts' evidence text or the key.

    python -m app.explain.g5a --execute --episode 12:1 --report ../../g5a-<utc>.json
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from app.core.config import Settings, load_settings
from app.explain import canonical
from app.explain.budget import SYSTEM_ACCOUNT_BUDGET_REF, SYSTEM_BUDGET_REF, configure_budgets
from app.explain.client import ExplanationClient, GroqClient, ProviderResponse
from app.explain.evidence import EvidenceCandidate, FixtureEvidenceSource
from app.explain.pipeline import MAX_RETRIES, ExplanationPipeline, PipelineConfig
from app.ingest.payload_store import PayloadStore

MAX_CASES = 3
MAX_CALLS = MAX_CASES * (1 + MAX_RETRIES)
DEFAULT_PACE_SECONDS = (
    65.0  # one call a minute keeps a <8k-token request inside the per-minute limit
)
DEFAULT_EVIDENCE = Path(__file__).resolve().parents[4] / "config" / "wave4" / "g5a-evidence-v1.json"


class G5aRefused(SystemExit):
    """A prerequisite is missing; nothing was written and nothing was sent."""


@dataclass(frozen=True)
class Evidence:
    dataset: str
    candidates: list[EvidenceCandidate]


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None  # 3.11 parses a trailing Z


def load_evidence(path: Path) -> Evidence:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("held_out") is not False:
        raise G5aRefused('G5a evidence must be development data marked "held_out": false')
    if not str(data.get("dataset", "")).strip():
        raise G5aRefused("G5a evidence must name its dataset")
    return Evidence(
        data["dataset"],
        [
            EvidenceCandidate(
                source_id=i["source_id"],
                source_ref=i["source_ref"],
                title=i.get("title"),
                body=i["body"].encode(),
                published_at=_dt(i.get("published_at")),
                first_observed_at=_dt(i["first_observed_at"]),
            )
            for i in data["items"]
        ],
    )


def parse_episode(value: str) -> tuple[int, int]:
    episode, _, revision = value.partition(":")
    if not (episode.isdigit() and revision.isdigit()):
        raise argparse.ArgumentTypeError("an episode revision is EPISODE_ID:REVISION")
    return int(episode), int(revision)


def preflight(settings: Settings, *, episodes: Sequence[tuple[int, int]], report: Path) -> None:
    """Everything checkable without a connection or a call."""
    if not settings.llm_enabled:
        raise G5aRefused("EDGEWISE_LLM_ENABLED is false: G5a needs D5 and an explicit enable")
    if settings.environment != "development":
        raise G5aRefused("G5a runs against a development database only")
    if settings.llm_tokenizer_ref != canonical.UPPER_BOUND_TOKENIZER:
        raise G5aRefused(f"EDGEWISE_LLM_TOKENIZER_REF must be {canonical.UPPER_BOUND_TOKENIZER}")
    if not settings.database_url or not settings.blob_uri:
        raise G5aRefused("G5a needs EDGEWISE_DATABASE_URL and EDGEWISE_BLOB_URI")
    if not 1 <= len(episodes) <= MAX_CASES:
        raise G5aRefused(f"G5a is bounded to 1..{MAX_CASES} episode revisions")
    if report.exists():
        raise G5aRefused("the report destination exists; choose a new timestamped path")


def check_price(conn: psycopg.Connection, settings: Settings) -> dict[str, Any]:
    row = conn.execute(
        "SELECT price_ref, input_cents_per_mtok, output_cents_per_mtok, source FROM llm_prices "
        "WHERE price_ref = %s AND provider = %s AND model_id = %s",
        (settings.llm_price_ref, settings.llm_provider, settings.llm_model),
    ).fetchone()
    if row is None:
        raise G5aRefused("no llm_prices row for this price_ref, provider and model (D5)")
    if "placeholder" in row[3].lower():
        raise G5aRefused("the price row is a placeholder; record the provider's figure and source")
    return {
        "price_ref": row[0],
        "input_cents_per_mtok": str(row[1]),
        "output_cents_per_mtok": str(row[2]),
        "source": row[3],
    }


class PacedClient:
    """At most `max_calls` provider calls, at least `pace` seconds apart. A call past the cap is
    answered locally as a provider_error, so the attempt settles and the job ends, unpaid."""

    def __init__(self, inner: ExplanationClient, *, pace: float, max_calls: int, clock=time):
        self.inner, self.pace, self.max_calls, self.clock = inner, pace, max_calls, clock
        self.calls = 0
        self._last: float | None = None

    def has_capacity(self) -> bool:
        """Whether another call may still reach the provider. The pipeline asks BEFORE reserving,
        so a spent cap defers the job locally with nothing reserved or charged (revision 2.13, 8)."""
        return self.calls < self.max_calls

    def complete(self, request_body: bytes) -> ProviderResponse:
        if self.calls >= self.max_calls:  # defence in depth: the pipeline should not get here
            return ProviderResponse(None, None, 0, "provider_error")
        if self._last is not None:
            wait = self.pace - (self.clock.monotonic() - self._last)
            if wait > 0:
                self.clock.sleep(wait)
        self.calls += 1
        self._last = self.clock.monotonic()
        return self.inner.complete(request_body)


def _case_report(conn: psycopg.Connection, job: int) -> dict[str, Any]:
    state, reason, episode, revision = conn.execute(
        "SELECT state, defer_reason, episode_id, episode_revision FROM explanation_jobs WHERE id = %s",
        (job,),
    ).fetchone()
    attempts = [
        {
            "attempt": n,
            "outcome": outcome,
            "http_status": status,
            "latency_ms": latency,
            "input_tokens": tin,
            "output_tokens": tout,
            "reasoning_tokens": reasoning,
            "reserved_cents": str(reserved),
            "provider_reported_cents": None if cost is None else str(cost),
            "exceeds_bound": exceeds,
            "stop_reason": stop,
        }
        for n, outcome, status, latency, tin, tout, reasoning, reserved, cost, exceeds, stop in conn.execute(
            "SELECT r.attempt_no, r.outcome, a.http_status, r.latency_ms, r.input_tokens, "
            "r.output_tokens, r.reasoning_tokens, r.reserved_cents, r.provider_reported_cents, "
            "r.exceeds_bound, r.stop_reason FROM explanation_attempt_results r "
            "LEFT JOIN llm_response_artifacts a ON a.response_sha256 = r.response_sha256 "
            "WHERE r.job_id = %s ORDER BY r.attempt_no",
            (job,),
        ).fetchall()
    ]
    explanation = conn.execute(
        "SELECT classification, confidence, citation_count FROM explanations WHERE job_id = %s",
        (job,),
    ).fetchone()
    return {
        "job_id": job,
        "episode_id": episode,
        "episode_revision": revision,
        "state": state,
        "defer_reason": reason,
        "attempts": attempts,
        "explanation": None
        if explanation is None
        else {
            "classification": explanation[0],
            "confidence": None if explanation[1] is None else str(explanation[1]),
            "citation_count": explanation[2],
        },
    }


def run_g5a(
    *,
    conn: psycopg.Connection,
    store: PayloadStore,
    client: ExplanationClient,
    settings: Settings,
    evidence: Evidence,
    episodes: Sequence[tuple[int, int]],
    pace_seconds: float = DEFAULT_PACE_SECONDS,
    clock=time,
) -> dict[str, Any]:
    """Run the bounded spike on an operator (owner) connection; return the redacted report."""
    price = check_price(conn, settings)
    configure_budgets(
        conn, cap_cents=settings.budget_cents_total, daily_calls=settings.llm_daily_calls
    )
    paced = PacedClient(client, pace=pace_seconds, max_calls=MAX_CALLS, clock=clock)
    pipeline = ExplanationPipeline(
        conn=conn,
        payload_store=store,
        evidence_source=FixtureEvidenceSource(evidence.candidates),
        client=paced,
        config=PipelineConfig(
            price_ref=settings.llm_price_ref,
            tokenizer_ref=settings.llm_tokenizer_ref,
            provider=settings.llm_provider,
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            input_margin_tokens=settings.llm_input_margin_tokens,
            system_budget_ref=SYSTEM_BUDGET_REF,
            account_budget_ref=SYSTEM_ACCOUNT_BUDGET_REF,
        ),
    )
    started = datetime.now(UTC)
    cases = []
    for episode, revision in episodes:
        job = pipeline.create_live_job(episode, revision, datetime.now(UTC))
        pipeline.run(job)
        cases.append(_case_report(conn, job))
    ledgers = {
        ref: dict(
            zip(
                ("reserved_cents", "spent_cents", "cap_cents", "fault_state"),
                (str(v) if not isinstance(v, str) else v for v in row),
                strict=True,
            )
        )
        for ref, *row in conn.execute(
            "SELECT budget_ref, reserved_cents, spent_cents, cap_cents, fault_state FROM budget_ledger "
            "WHERE budget_ref IN (%s, %s) ORDER BY budget_ref",
            (SYSTEM_BUDGET_REF, SYSTEM_ACCOUNT_BUDGET_REF),
        ).fetchall()
    }
    return {
        "report_type": "G5a bounded structured-output spike",
        "screening_label": "experimental",
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "max_tokens": settings.llm_max_tokens,
        "evidence_dataset": evidence.dataset,
        "held_out": False,
        "price": price,
        "provider_calls": paced.calls,
        "call_cap": MAX_CALLS,
        "cases": cases,
        "ledgers": ledgers,
        "notes": [
            "Figures only: no response body, evidence text or credential is in this report.",
            "Retained request and response bytes are in the local content-addressed store.",
            "Experimental screening; no accuracy or calibration is claimed (B7, B8).",
        ],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--execute", action="store_true", help="required: makes real provider calls"
    )
    parser.add_argument("--episode", action="append", type=parse_episode, default=[], required=True)
    parser.add_argument("--evidence", type=Path, default=DEFAULT_EVIDENCE)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--pace-seconds", type=float, default=DEFAULT_PACE_SECONDS)
    args = parser.parse_args(argv)
    if not args.execute:
        raise G5aRefused("G5a makes real provider calls; pass --execute explicitly")
    settings = load_settings()
    preflight(settings, episodes=args.episode, report=args.report)
    evidence = load_evidence(args.evidence)
    client = GroqClient(settings)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        report = run_g5a(
            conn=conn,
            store=PayloadStore.from_uri(settings.blob_uri),
            client=client,
            settings=settings,
            evidence=evidence,
            episodes=args.episode,
            pace_seconds=args.pace_seconds,
        )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(args.report),
                "provider_calls": report["provider_calls"],
                "states": [c["state"] for c in report["cases"]],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
