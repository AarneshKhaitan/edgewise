# Wave 2 local exit evidence

Date: 11 Oct 2026. This is local implementation and test evidence only. No remote state
was changed, no live provider or paid API was called, and no external gate is represented
as approved or passed.

## Local implementation

- Adapter protocol, synthetic fixture adapters, retained-payload parsing/enumeration,
  session-safe collection worker, and configuration that leaves real polling disabled.
- PostgreSQL migrations `0006`–`0010`; raw capture, mapping/normalization, immutable
  derivation accounting, identity v2, and the durable anti-join detector with Postgres
  discrepancy reader.
- The API contract carries `screening_label`, `threshold_ref`, and
  `explanation_state: not_requested`; fixtures, readers, frontend rendering and tests
  use the same shape. B15 remains planned and unapproved pending MR review.
- D-9 backlog, D-10 late-arrival, live/replay create-then-lock races, dense sequence and
  provenance refusal/acceptance cases are covered with synthetic/database fixtures.

## Commands and results

All backend commands ran from `src/backend` with local PostgreSQL and Redis URLs pointed
to the local development services.

| Command | Result |
| --- | --- |
| `python -m ruff check .` | Passed |
| `python -m ruff format --check .` | Passed; 124 files formatted |
| `python -m pytest -ra` (unfiltered) | **764 passed, 3 skipped**, 767 collected, 431.75s; generated the complete traceability matrix |
| `python -m pytest tests/unit/test_wave2_adapters.py tests/unit/test_identity.py tests/integration/g3a/test_0008_derivation_layer.py -q` | 78 passed, 186.24s |
| MR11 integration/API/unit/migration/meta selection | 64 passed, 83.65s |
| `python -m pytest tests/meta/test_erd_matches_schema.py -q` | 3 passed |
| `python ..\..\scripts\check_contract.py` | Passed: 22 operations, 18 paths, 40 fixtures, 32 states, 12 metadata carriers, 10 error codes |
| `npm test -- --reporter=dot` | 45 passed across 9 files |
| `npm run build` | Passed: TypeScript check and Vite production build |
| Linux container `tests/integration/test_workers_shutdown.py -ra` (Python 3.11 image, `--pull=never`) | 5 passed in 19.42s |
| `git diff --check` | Passed |

The full backend run skipped three restore-drill cases because the test environment could
not access host `pg_dump`/`psql` or its required running-container probe. DATA-02 therefore
remains `foundation`; this run is not restore-drill evidence.

The repository wrapper `bash scripts/check --with-services --with-linux-shutdown` was
attempted but could not start because Windows resolved `bash` to WSL and `/bin/bash` is
not installed. The component checks above were run directly, including local PostgreSQL/
Redis-backed tests and the Linux shutdown container test. The wrapper itself is not
claimed to have passed.

## Gates and follow-up

- **Pending external approval/evidence:** G1, G1b-real, G2, B1, B11, B13, and B15 MR
  review/approval. B1/B11/B13/G1/G2 were not executed or inferred from synthetic tests.
- Real provider polling remains disabled and is not implemented as an active runtime path;
  it requires approved terms and venue scope (G1/B1), cadence/quota (B13), session operating
  baseline (B11), and locally supplied credentials. No live data was fetched.
- B15 is implemented locally as a proposed contract change but is not baselined until its
  MR review/approval. Identity v1 remains unchanged; Wave 2 observations use v2.
- The old Build Plan B2 cadence wording conflicts with this Wave 2 acceptance record.
  Acceptance governs this implementation; controlled Build Plan cleanup/G2 confirmation
  remains pending.
- Episodes, feed-health state machine, third venue, explanation jobs, notifications, auth,
  backtesting, and Redis detector projection remain later-wave scope.

## Local handoff order

Keep the local commit boundaries in this order: `feat/adapter-protocol` →
`feat/live-raw-capture` → `feat/mapping-and-normalisation` → `feat/derivation-layer` →
`feat/thin-detector` → `chore/wave-2-exit`. When Wave 1 is merged, rebase the stack onto
the then-current `main`, preserving one intended future MR per branch. Do not push or
open MRs until the applicable gates and reviews are ready.

The workspace task tracker and lessons are recorded in `../tasks/todo.md` and
`../tasks/lessons.md`; those files live outside this GitLab repository and are not part of
the branch commit.
