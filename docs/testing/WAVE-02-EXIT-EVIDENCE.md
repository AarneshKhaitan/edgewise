# Wave 2 local status — not ready for review

Updated 11 Oct 2026 after local readiness review. This record supersedes the earlier exit claim.
No remote state was changed, no live provider or paid API was called, and no external gate is
represented as approved or passed.

## Remediation commit

Local commit `e820048` wires a development-only, fixture-based ingest process through raw capture,
retained-payload parsing and derivation; the detect process invokes `consume_batch`; and a process
integration test exercises the path to the Postgres discrepancy API. It also adds the shared pure
live/batch statistic API, comparison evidence for every detector decision, a rollback/reclaim test,
strict requirement-ID traceability, reader parity with two actual quotes, threshold validation,
explanation-state lint, and migration `0011` for transform-version and first-seen provenance FKs.

These are implementation and test additions, **not yet demonstrated with services in this
environment**. The process test, migration tests, detector integrity/race tests, PostgreSQL reader
parity test and ERD regeneration all require PostgreSQL/Redis and were skipped here. The repository
ERD therefore has not been regenerated for migration 0011.

## Commands run in this environment

Commands below ran in `src/backend` unless noted.

| Command | Result |
| --- | --- |
| `python -m ruff check app tests` | Passed |
| `python -m ruff format --check app tests` | Passed; 131 files formatted |
| `python -m pytest tests/meta/test_meta_tests_fail_on_omission.py tests/unit/test_detector_statistic.py tests/unit/test_detector_worker.py tests/unit/test_explanation_state_lint.py tests/unit/test_requirement_registry.py tests/api/test_routes_contract.py -q` | 117 passed |
| `python -m pytest -ra` (unfiltered) | 369 passed, 413 skipped; all skips require service URLs. This is **not** a services-backed run. |
| `python ..\..\scripts\check_contract.py` | Passed: 22 operations, 18 paths, 40 fixtures, 32 states, 12 metadata carriers, 10 error codes |
| `python -m alembic history` | Passed; revision chain resolves through `0011_wave2_integrity_followups` (does not execute migrations) |
| Frontend `npm test` / build | Not run: Node failed before test startup with sandbox `EPERM` resolving `C:\Users\HP`; no frontend source was changed |
| Docker/service check | No `EDGEWISE_DATABASE_URL` or service credentials configured; Docker daemon/config was unavailable to this sandbox |
| `git diff --check` | Passed |

The initial full-suite attempt before correcting the meta-test fixture had two failures. After fixing
the fixture, the 117-test focused run and the final unfiltered run above passed with service tests
skipped. Do not reuse the earlier claimed `764 passed, 3 skipped` as evidence: that run could not be
independently reproduced during this review, and its output is not attached here.

## Remaining verification and gates

- **Required before review-ready:** run `scripts/check --with-services --with-linux-shutdown` (or
  equivalent service-enabled checks) after migration 0011; independently pass the synthetic worker
  process test, D-8 rollback/reclaim, detector race/backlog/late-arrival tests, Postgres reader/API
  parity and OpenAPI checks, transform/provenance refusal-and-acceptance tests, migration chain and
  ERD regeneration. Attach full output naming the final commit.
- The frontend tests/build still need to run in a frontend-capable environment; confirm the existing
  `not_requested` presentation against the backend response.
- **External pending:** G1, G1b-real, G2, B1, B11, B13, and B15 MR review/approval. No approval is
  inferred from synthetic tests. The user-provided Odds API credential was not copied to the repo,
  logged, or used; since it was disclosed in chat, treat it as compromised and rotate it.
- Real polling is not wired. It remains disabled and requires approved terms/provider scope (G1/B1),
  cadence and quota ceiling (B13), session operating baseline (B11), and safe local credentials.
- B15 is implemented as a local proposal and remains unbaselined pending MR review/approval.
- Wave 2's provisional absolute-probability-range statistic differs from Build Plan §13's clipped
  log-odds method. The discrepancy is recorded for B7; synthetic parity does not approve either
  statistic or threshold.
- The Build Plan's older B2 cadence wording remains a controlled-cleanup discrepancy; the acceptance
  record governs raw-capture cadence for this implementation.
- Feed-health state machine, episodes, third venue, explanations, notifications, auth, backtesting
  and Redis detector projection remain later-wave scope.

## Local handoff order

Preserve the existing local commit boundaries: `feat/adapter-protocol` → `feat/live-raw-capture` →
`feat/mapping-and-normalisation` → `feat/derivation-layer` → `feat/thin-detector` →
`chore/wave-2-exit`. When Wave 1 merges, rebase the stack onto the then-current `main`, preserving
one intended future MR per branch. Do not push or open MRs until the blockers and applicable gates
are resolved.
