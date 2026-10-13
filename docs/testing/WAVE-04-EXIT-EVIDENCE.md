# Wave 4 exit evidence — MR-D integration exit

Branch `chore/wave4-integration-exit`, **local and unpushed**, branched from MR-C's local tip and
**dependent on MR-C** (`feat/wave4-evaluation-and-analytics`, also unpushed). Record revision **2.13**.

This is **implementation evidence from the offline gate** (decision 2.13-2) plus the approved live
runs recorded separately. It is not the §15 exit on the merge commit of MR-D, which needs MR-C and
MR-D reviewed, approved and merged first.

## The gate

`scripts/check --with-services --with-linux-shutdown` at **`7f98124`**, 13 Oct 2026 12:52 UTC, on
the author's machine (Windows 11, Docker Desktop, PostgreSQL 16, Redis 7). Log kept outside the
repository: `wave4-mrd-gate-7f98124.log`. Commits after `7f98124` are documentation only.

| Stage | Result |
| --- | --- |
| Ruff lint and format | passed |
| Backend tests (services) | **1431 passed**, 0 failed, 0 skipped, 15 min 34 s |
| Traceability matrix | **full** (not PARTIAL); all 39 registered requirements have collected, passing tests at their declared level |
| Contract | 22 operations on 18 paths, 45 fixtures valid, 41 states, 12 metadata carriers, 10 error codes |
| Frontend | 66 tests passed; production build |
| Linux SIGTERM shutdown (`python:3.11-slim`) | 5 passed |
| Summary line | `ALL CHECKS RAN AND PASSED (local run, not a pipeline)` |

It is the first full run to include migration `0019_local_call_cap`, the local call-cap stop, the
corrected live-report provenance and venue scoping, the approved sweep liveness gate's regression
tests, and `live-policy-v2`. The previous clean gate, at `4bc8a7b` (1400 passed), predates them.

Earlier full runs on this branch failed only in nine subprocess-launching tests, each with Windows
`0xC0000142` (a child process could not initialise under memory pressure), and skipped the restore
drill for the same reason; every one passed in isolation. `4bc8a7b` capped the Docker VM (a machine
setting, outside the repository), cloned disposable databases with `FILE_COPY` and unsynchronised
commits, and limited vitest to two workers; both gates since have run clean.

## Criteria this branch evidences (MR-D's row of §14)

| Criterion | Evidence |
| --- | --- |
| D-2 | `report.test.tsx`: every explanation state, both result cases, deferral never a result |
| D-3 | `test_routes_contract` / `test_api_has_no_write_path`: exactly five operations answer 501 |
| D-4 | `test_integration_exit.py::test_d4_…`: same manifest, packets, classifications and metric values |
| D-5 | drivers for `explanation_jobs`, `backtest_runs`, `eval_datasets`; the omission test fails without each |
| D-6 | the integrity meta-tests: every path paired with its rejection test, lock paths with race tests |
| D-7 | requirement IDs registered before use; the matrix is full |
| D-8 | `test_wave4_criteria_coverage.py`: every §10 criterion in exactly one MR row |
| A-43 | `test_payload_ref_catalog.py`: five sources reconciled against the catalog in both directions (paths 196, 197) |
| A-44 | `test_payload_store_lifecycle.py`: a refusal per liveness condition, the terminal-lease and sealed-session regressions, the age guard, the privilege refusal (paths 193, 195, 198) |
| A-45 | rollback leaves an age-protected orphan; lints: only the store builds a reference, every writer uses `put()` |
| A-46 | `test_restore_drill.py`: per-source counts over all five sources; missing and corrupt named separately |
| G-1 | the gate above, **on this branch** — G-1 proper is re-run on the merge commit |
| 2.13 rows 1–9 | `test_automatic_explanation.py` (18 test functions, incl. the call-cap cases), `test_live_report_provenance.py`, `test_live_preflight.py`, `test_wave4_demo_runbook.py`, `test_integration_exit.py` |

## Live runs (approved, recorded separately)

- [`WAVE-04-LIVE-RUN-20261013.md`](WAVE-04-LIVE-RUN-20261013.md): sessions 3 and 4 at the former 0.05
  policy (v1) — no qualifying discrepancy, no Groq request.
- [`WAVE-04-DEMO-RUN-20261013.md`](WAVE-04-DEMO-RUN-20261013.md): session 5 at 0.01 — one episode, one
  queued job, **one Groq request**, a validated `liquidity_driven` explanation from first-party
  evidence, settled and served on the report. That session ran under the separately versioned
  demo policy; the owner then adopted 0.01 as `live-policy-v2` (2.13 row 9).

## Not claimed

- **A run under `live-policy-v2` itself.** Session 5 used the demo file with the same threshold; no
  session has yet run under the v2 file.
- **Detection quality.** Flags at 0.01 may reflect the venues' standing ~1-point offset; everything is
  `experimental`, with no accuracy, significance or calibration claim (B7, C-10).
- **Cross-worker concurrency.** One worker, one job at a time, process-local (2.13 row 1).
- **PROC-08, PERF-06** — not registered (2.12 row 16). **IN-04, BR-09, EVAL-04** stay `foundation`:
  no frozen held-out dataset exists.
- **Auth.** MR-E (Clerk) is not started; required auth stays fail-closed `501`.
