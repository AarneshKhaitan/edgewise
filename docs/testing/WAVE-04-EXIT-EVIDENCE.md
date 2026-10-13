# Wave 4 exit evidence — MR-D integration exit (offline)

Branch `chore/wave4-integration-exit`, **local and unpushed**, branched from MR-C's local tip and
**dependent on MR-C** (`feat/wave4-evaluation-and-analytics`, also unpushed). Record revision **2.13**.

This is **implementation evidence from the offline gate** (decision 2.13-2). It is not the §15 exit on
the merge commit of MR-D, which needs MR-C and MR-D reviewed, approved and merged first; and it does
not prove the live path, which is a separately approved demonstration (`WAVE-04-DEMO-SCRIPT.md`).

## The gate

`scripts/check --with-services --with-linux-shutdown` at **`4bc8a7b`**, 13 Oct 2026 10:10 UTC, on
the author's machine (Windows 11, Docker Desktop, PostgreSQL 16, Redis 7). Log kept outside the
repository: `wave4-mrd-gate-4bc8a7b.log`.

| Stage | Result |
| --- | --- |
| Ruff lint and format | passed |
| Backend tests (services) | **1400 passed**, 0 failed, 0 skipped, 10 min 14 s |
| Traceability matrix | **full** (not PARTIAL); all 39 registered requirements have collected, passing tests at their declared level |
| Contract | 22 operations on 18 paths, 45 fixtures valid, 41 states, 12 metadata carriers, 10 error codes |
| Frontend | 66 tests passed; production build |
| Linux SIGTERM shutdown (`python:3.11-slim`) | 5 passed |
| Summary line | `ALL CHECKS RAN AND PASSED (local run, not a pipeline)` |

Two earlier full runs on this branch failed only in nine subprocess-launching tests, each with Windows
`0xC0000142` (a child process could not initialise under memory pressure), and skipped the restore
drill for the same reason; every one of those tests passed in isolation. `4bc8a7b` capped the Docker VM
(a machine setting, outside the repository), cloned disposable databases with `FILE_COPY` and
unsynchronised commits, and limited vitest to two workers; the gate above is the first clean run.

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
| A-44 | `test_payload_store_lifecycle.py`: a refusal per liveness condition, the age guard, the privilege refusal (paths 193, 195, 198) |
| A-45 | rollback leaves an age-protected orphan; lints: only the store builds a reference, every writer uses `put()` |
| A-46 | `test_restore_drill.py`: per-source counts over all five sources; missing and corrupt named separately |
| G-1 | the gate above, **on this branch** — G-1 proper is re-run on the merge commit |
| 2.13 decisions 1–5 | `test_automatic_explanation.py` (18), `test_integration_exit.py` (live path offline) |

## Not claimed

- **The live path.** No external provider was called on this branch. The bounded live session awaits
  explicit approval (`WAVE-04-DEMO-SCRIPT.md`, live checklist).
- **Cross-worker concurrency.** One worker, one job at a time, process-local (2.13-1).
- **PROC-08, PERF-06** — not registered (2.12 row 16). **IN-04, BR-09, EVAL-04** stay `foundation`:
  no frozen held-out dataset exists. No accuracy, significance or calibration is claimed (C-10).
- **Auth.** MR-E (Clerk) is not started; required auth stays fail-closed `501`.
- **Liveness gate:** approved by the owner on 13 Oct 2026 and recorded as 2.13 row 6 (corrected: a
  terminal run holds no current lease, so the lease condition is not a narrowing). The regression tests
  for it postdate the gate above and ran as focused tests only.
