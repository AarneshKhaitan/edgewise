# Wave 2 local implementation and verification evidence

Updated 11 Oct 2026 on `chore/wave-2-exit`. This records local implementation and tests only. No
remote state changed and no provider API, paid API, or live venue data was accessed. Passing local
tests do not approve or pass an external gate.

## Implemented locally

- Synthetic ingest worker execution runs fixture-only raw capture, retained-payload parsing,
  normalization and derivation. The detect worker consumes the resulting derivation; live polling
  remains disabled. A process-level integration test starts the workers and verifies a persisted
  discrepancy through the Postgres-backed API.
- D-7 exposes one pure statistic/decision function to both live and batch paths with shared-fixture
  parity. D-8 stores inputs and decisions atomically for all outcomes and proves injected rollback
  and reclaim. D-9 backlog ordering and D-10 late arrival regressions pass.
- Requirement collection rejects unknown IDs; the generated matrix contains Wave 2 requirements.
- Migration 0011 ties transform versions and first-seen response provenance structurally; refusal
  and positive controls pass. Blank threshold references are rejected. Detector evidence records
  comparison quotes for all processed snapshots.
- The API parity case uses two comparison venues and validates the response against OpenAPI. The
  committed ERD has been regenerated from the migrated PostgreSQL schema.
- C-6 checks the codebase for fabricated explanation states; API/frontend behavior remains
  `explanation_state: not_requested` without creating explanation jobs.

## Full local verification

Executed from the repository root through Git Bash on Windows with PostgreSQL 16 and Redis 7 local
Compose services, then the cached `python:3.11-slim` image for Linux shutdown verification:

```text
POSTGRES_PASSWORD=edgewise_local_dev scripts/check --with-services --with-linux-shutdown
```

Result: `scripts/check: ALL CHECKS RAN AND PASSED (local run, not a pipeline)`.

The output included:

| Check | Result |
| --- | --- |
| Ruff lint | Passed |
| Ruff format | Passed; 131 files |
| Unfiltered backend suite with PostgreSQL and Redis | 782 passed in 411.42s; 0 skipped |
| Restore-drill cases | Passed using the locally available service/container path |
| Traceability matrix | Generated; all declared IDs had 0 skipped and 0 failed tests |
| OpenAPI/fixture contract | Passed: 22 operations, 18 paths, 40 fixtures, 32 states, 12 metadata carriers, 10 error codes |
| Frontend tests | 45 passed across 9 files |
| Frontend production build | Passed (`tsc --noEmit` and Vite build) |
| Linux worker shutdown | 5 passed in 20.10s in `python:3.11-slim` |

Diagnostic reruns after the initial full-suite failures:

```text
pytest tests/integration/g3a/test_0010_detector.py \
  tests/integration/g3a/test_migration_chain.py \
  tests/integration/test_g1b_synthetic_capture.py \
  tests/meta/test_erd_matches_schema.py -q
```

The first diagnostic run exposed one stale expectation in the 0005 migration test; after correcting
it, migration-chain plus ERD-focused rerun passed: 7 passed. The final full run above then passed
the entire suite, including all previously failing cases. `git diff --check` passed.

The generated backend traceability matrix includes `PROC-05`, `PROC-04`, `DET-01`, `DET-03`,
`DET-05`, `VAL-02`, `VAL-04`, `DATA-04`, `IN-01`, and `VAL-01`; every listed test passed. These
remain `foundation` evidence, not a claim that acceptance gates are satisfied.

## External gates and deliberate limits

- G1, G1b-real, G2, B1, B11, B13, and B15 review/approval remain pending. B15 is a local contract
  proposal and cannot be treated as baselined before MR review/approval.
- No credential disclosed in chat was used or persisted. A later explicit G1 probe invocation read
  the local setting only through `EDGEWISE_ODDS_API_KEY`; it did not emit or report the value. The
  bounded five-attempt ceiling consumed three requests, all of which failed before an HTTP response;
  therefore there are no measured response fields, quota headers, Odds credits, overlap or settlement
  facts. See `g1-probe-report.json`. This does not pass G1 or approve B1/B11/B13. Real session capture
  remains gated on actual provider terms/scope and approved session/cadence values.
- The absolute-probability-range detector statistic is explicitly provisional under pending B7 and
  differs from Build Plan §13's clipped log-odds direction. No statistic or threshold approval is
  claimed.
- The older Build Plan B2 cadence wording remains a recorded controlled-cleanup discrepancy; the
  Wave 2 acceptance record governs raw-capture cadence.
- Feed-health state machine, episodes, third venue, LLM explanations, notifications, authentication,
  backtesting, and Redis detector projection remain later-wave scope.

## Local branch handoff

Keep the local stack boundaries: `feat/adapter-protocol` → `feat/live-raw-capture` →
`feat/mapping-and-normalisation` → `feat/derivation-layer` → `feat/thin-detector` →
`chore/wave-2-exit`. After Wave 1 is merged, rebase onto the then-current `main` before pushing or
opening MRs. Do not push, open MRs, or merge until the applicable approvals and review are obtained.
