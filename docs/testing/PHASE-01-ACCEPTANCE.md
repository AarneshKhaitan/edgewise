# Phase 1 — acceptance record

**Scope, exit criteria and evidence for the bootstrap phase.** Tracked, reviewable, and binding.

Phase plans themselves are working documents and are not committed (`.gitignore`). That policy only holds if nothing binding lives solely in an untracked file, so this record carries the part that governs: what Phase 1 was and was not meant to deliver, the criteria it exits on, and the evidence for each. Decisions sit in `docs/quality/DECISIONS.md`; the design they implement is `docs/design/EDGEWISE_Build_Plan.md`.

---

## Goal

A runnable skeleton: process topology, configuration, logging, health and readiness, the migration toolchain, a published API contract with fixtures, and a frontend rendering from those fixtures. **It implements no use case.**

## Requirements, and at what level

Phase 1 is foundation *for* requirements rather than satisfaction *of* them, and the generated matrix enforces the distinction — `@pytest.mark.req` requires `level="foundation"` or `level="covered"`, and the run fails when a declared level is not evidenced.

| ID | Level | What Phase 1 does |
| --- | --- | --- |
| **OPS-01** | foundation | The structured logger and correlation-id propagation exist. No failures to log yet |
| **SEC-07** | foundation | `.env.example` only; `.env` ignored; redaction in the logger; no credential in a response body; no provider credential where the checks run |
| **DATA-01** | foundation | Postgres reachable; migration toolchain proven while creating no application table |
| **PERF-08** | foundation | The `@timed` decorator and correlation-id logs the later measurement needs. **No auth path exists to measure** |
| **MON-01** | foundation | `/ready` reports per-dependency status — the shape `unknown` and `unavailable` later need. No venue health |

**Not addressed:** SEC-01, SEC-02, SEC-03, SEC-08, PROC-04, CFG-01, RES-01, and every FR/DET/EVAL/REP id.

## Exclusions

No provider contact, no adapter, no HTTP call to any venue. No model call, no prompt, no call site. No normalisation, de-vig, detection, episode, explanation, notification or evaluation logic. **No application schema** — no table, column, trigger, lock, generated column or privilege split; all of Build Plan §§07–11 is G3a and later. No route beyond `/health` and `/ready`. No authentication, authorization, Clerk integration or profile provisioning. No Redis Streams use. No deployment, hosting or TLS. No `perf_samples` persistence.

Dependencies for later phases **are** installed and locked, under phase-grouped extras, per **B14** — but nothing imports them.

---

## Exit criteria and evidence

Evidence for checks requiring services or a Linux container comes only from:

```
scripts/check --with-services --with-linux-shutdown
```

A run without those flags reports **"PASSED WITH CHECKS NOT RUN"** and lists what it skipped; it does not evidence this gate.

| # | Criterion | Evidence | Status |
| --- | --- | --- | --- |
| 1 | Clean-clone bootstrap by someone other than the author: README followed as written, green gate, **≤ 15 min**, zero undocumented steps | Fresh clone into an empty directory, README followed, gate green in **86 s** | **Met, with a caveat** — the author performed it. Independent repetition is still outstanding and is the one part that cannot be self-served |
| 2 | `GET /health` — 200, exact body keys, touches no dependency | `test_health.py`, asserted with both services stopped | Met |
| 3 | `GET /ready` — all up `ok`/200; Redis down `degraded`/200 (optional); Postgres down `unavailable`/503 (required); no host, port or error text in the body | `test_readiness.py` | Met |
| 3b | `/ready` **endpoint** bound: ≤ 750 ms with both dependencies wedged, asserted on the endpoint so sequential probes fail it | `test_endpoint_bounded_when_both_dependencies_wedged` | Met |
| 3c | The Postgres probe's work is bounded **in the driver**, since cancelling the task does not stop the thread | `test_postgres_probe_work_is_bounded_in_the_driver` — drives `pg_sleep(30)` through the probe's own connection options and asserts the driver aborts it | Met |
| 4 | Migration round-trip twice | `test_round_trip_twice`, against a **disposable database** | Met |
| 5 | The baseline revision creates nothing: at `0001_baseline` the application schema holds exactly `alembic_version`. **Pinned to that revision, not `head`** | `test_baseline_creates_only_alembic_version` | Met |
| 5b | Migration tests cannot target a shared or development database | `_guard_disposable_target` refuses any target whose name lacks the `edgewise_test_` prefix; `test_guard_rejects_a_non_disposable_target` exercises the guard | Met |
| 6 | Workers start and stop: **Linux SIGTERM** graceful, exit 0 — the production path under Compose. **Windows** `CTRL_BREAK_EVENT` plus a direct `ShutdownSignal` unit test. API shutdown is **Uvicorn's**, not reimplemented | `test_workers_shutdown.py` — 5 workers on Windows, and 5 again in `python:3.11-slim` via `--with-linux-shutdown` | Met |
| 7 | Logging redaction over the named cases | `test_logging_redaction.py` | Met |
| 8 | The network guard fires on a non-loopback connection | `test_network_guard.py`. **Defence in depth, not a proof** — a subprocess or C-level resolver would evade it | Met |
| 9 | No provider credential where the checks run; the committed template carries no credential **value** | `test_no_paid_credentials.py`, both directions verified | Met |
| 10 | Interim gate green, identified as a **local run on a named machine**, never called a pipeline | `scripts/check --with-services --with-linux-shutdown` output attached to the MR. **Run deliberately: there is no push hook and no runner** (B3.3, amended), so the merge-request review is the only thing that enforces it | Met |
| 10b | CI pipeline green | — | **Not met: no registered runner.** Phase 1 exits without it, with the gap carried as a risk (B3.3). Later phases may not |
| 11 | The frontend renders the `ok` and degraded states **from the contract fixtures**, with no API involved | `App.test.tsx`, 2 tests | Met |
| 12 | Toolchain pinned; the gate refuses a different interpreter | `.python-version` = 3.11.0; `scripts/check` asserts `python -V` | Met |
| 13 | Contract usable: `openapi.yaml` validates, every fixture validates against its schema, and each required state has one | `check_contract.py` — 13 fixtures, 7 states | Met |
| 14 | **API-to-frontend smoke**, a phase-exit check: the frontend served against a running API shows `ok`, and degraded with Redis stopped | Manual browser run | Met |

## Current result

**13 of 14 criteria met.** The exceptions:

- **10b** cannot be met until a runner exists (B3.3).
- **Check 1** is met in substance but was performed by the author, which is weaker evidence than an independent run.

**The honest residual for the whole phase:** a local run proves the author's machine passed, not that a clean checkout does. An uncommitted file or a stale virtualenv can hide a broken branch. That is why a runner is still worth having, and why this record states who ran what.

## Changes to the plan during the phase

Recorded here because the plan they amended is not tracked. Each is in `docs/quality/DECISIONS.md` with its reasoning.

| Change | Effect |
| --- | --- |
| **B3** | Python 3.11 rather than 3.12; plain PostgreSQL where DATA-01 permits; interim local gate instead of CI. Propagated into Build Plan §05 |
| **B14** | Every dependency installed and locked up front in phase-grouped extras; `.env.example` lists every variable with credentials named but empty; happy-dom replaces jsdom. Propagated into Build Plan §05 and §06 |
| **D-01** | `PyJWT` removed, `httpx` demoted to dev — superseded in part by B14, which installs the rest |
| **D-02** | Superseded by B14. The template is documentation, not a control; the guard now asserts credentials are **empty** rather than absent |
| **D-03** | Traceability records a level, not just a link |
| **D5** | Open. The account, provider-side cap and keys required before any paid call |

## What Phase 2 inherits

The published contract and its fixtures (`docs/api/`), which Phase 2 implements routes against; the migration toolchain with a disposable-database harness ready for G3a's first real schema; and the gate, which CI will invoke unchanged when a runner appears.
