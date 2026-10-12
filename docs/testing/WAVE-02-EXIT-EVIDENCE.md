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

## Bounded live-capture implementation update (11 Oct 2026)

Local code now includes provider-specific public GET adapters, explicit development-only bounded
capture runtime with independent provider loops, response/quota metadata and exact HTTP response
body references, and an opt-in five-request G1 probe command. The provider parsers have unit tests
for the documented Polymarket CLOB, Kalshi `orderbook_fp`, and Odds API bookmaker `last_update`
formats. Service-backed capture tests cover retry/429, provider isolation, HTTP error body
retention, attempt ceiling and drain/seal. This does not imply live derivation or detection.

The one explicit G1 probe invocation used a configured ceiling of five and consumed three
attempts. Polymarket, Kalshi and Odds API each failed before an HTTP response; no raw body, response
header or quota/credit value was available. The redacted result is in
[`g1-probe-report.json`](g1-probe-report.json). No provider response fixture was retained because
there were no responses. The probe is a transport-failure record, not G1 acceptance evidence.

Final local gate command, run after the final code commit:

```text
scripts/check --with-services --with-linux-shutdown
```

Result: `scripts/check: ALL CHECKS RAN AND PASSED (local run, not a pipeline)`. The backend suite
reported 799 passed, 0 skipped; traceability listed 22 IDs, all at `foundation`; contract validation
reported 22 operations, 18 paths, 40 fixtures, 32 states, 12 metadata carriers and 10 error codes;
frontend tests reported 45 passed across 9 files; the production build passed; Linux shutdown
reported 5 passed. Ruff lint and formatting passed for 141 files. Raw console output is retained at
[`local-g1b-final-check.log`](local-g1b-final-check.log). A first run stopped on one test that
incorrectly loaded ignored local `.env` while asserting model defaults; after isolating that test
from `.env`, the complete wrapper passed. No CI run or provider gate is claimed.

The local implementation is therefore **not Wave 2 complete** under the stated completion
standard: a successful live response, measured Odds credit cost, comparable events, approved B1/B11/B13,
versioned evidence-derived G2/B2 policy, and live derivation/detection/API output remain absent.

## Local branch handoff

Keep the local stack boundaries: `feat/adapter-protocol` → `feat/live-raw-capture` →
`feat/mapping-and-normalisation` → `feat/derivation-layer` → `feat/thin-detector` →
`chore/wave-2-exit`. After Wave 1 is merged, rebase onto the then-current `main` before pushing or
opening MRs. Do not push, open MRs, or merge until the applicable approvals and review are obtained.

## Technical-readiness follow-up — 2026-10-11

This follow-up implements event-scoped Odds API market/outcome keys, guarded atomic session activation,
explicit complete/incomplete drain outcomes, a development-only live detector entrypoint that reuses
`consume_batch`, and a manual host-only connectivity comparison command. Probe request metadata is now
selected from explicit allowlists. These code paths have mocked/unit coverage; the new Postgres
concurrency, derivation and lifecycle regressions could not execute without services.

The non-service `scripts/check` run completed backend lint/format and contract validation, with 415
backend tests passed and 422 service-dependent tests skipped. The wrapper then failed before frontend
tests because Node could not traverse the restricted parent path `C:\Users\HP` (`EPERM`); the frontend
test/build results are therefore unavailable. A subsequent `scripts/check --with-services
--with-linux-shutdown` attempt failed before tests because Docker could not access
`npipe:////./pipe/docker_engine` (permission denied). Neither invocation is a full-gate pass.

The new connectivity comparison and any fresh G1 probe were intentionally not run: the requested
service-backed prerequisite did not pass. The separately retained
[`g1-probe-report-20261011T080300Z.json`](g1-probe-report-20261011T080300Z.json) is a prior bounded
smoke result with three `connect_failure` outcomes and zero HTTP responses; it establishes no provider
format, quota, overlap, settlement equivalence, policy value or approval. G1, B1, B11, B13, B2/G2 and
Wave 2 completion remain unclaimed.

## Readiness follow-up — 2026-10-11, successful local gate and bounded probe

The Vite config import now includes its `.ts` extension, with `allowImportingTsExtensions` enabled
for the no-emit frontend typecheck. The complete local command
`bash scripts/check --with-services --with-linux-shutdown` passed: 837 backend tests, 45 frontend
tests, frontend production build, contract and traceability checks, and five Linux SIGTERM shutdown
tests; no service tests were skipped. Exact output is preserved outside the repository at
`C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T172234.log` (exit code 0). The earlier
failed full run is preserved separately at `C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T171053.log`.

The key-free connectivity comparison returned HTTP 200 via `curl.exe` and both httpx
`trust_env=true` and `trust_env=false` for Polymarket, Kalshi, and the neutral control. The
`Test-NetConnection` subprocess timed out for those hosts, so that individual TCP diagnostic is
inconclusive. Its redacted report is
[`connectivity-diagnostic-20261011T093340Z.json`](connectivity-diagnostic-20261011T093340Z.json).

After public HTTP connectivity succeeded, one explicit G1 probe ran with a 3-attempt ceiling. All
three requests returned HTTP 200; The Odds API reported `x-requests-last=1`,
`x-requests-used=1`, and `x-requests-remaining=499` (one credit consumed). The report observed
zero candidate participant-name overlaps; one sample does not establish settlement equivalence,
inter-update cadence, a two-venue mapping, or policy values. The redacted report is
[`g1-probe-report-20261011T093506Z.json`](g1-probe-report-20261011T093506Z.json). G1/G2, B1/B2/B11/B13
and Wave 2 completion remain unapproved and unclaimed.

## Bounded candidate-discovery follow-up — 2026-10-11

Added a manual-only `--g1-discovery` command for a capped Polymarket/Kalshi candidate list and
separate public order-book samples. It makes no Odds API calls and never writes response bodies.
Mocked discovery, overlap categorisation, attempt-cap and opt-in tests pass. The full local gate
`bash scripts/check --with-services --with-linux-shutdown` then passed after these code changes:
841 backend tests, traceability, contract validation, 45 frontend tests, production build and all
five Linux shutdown tests; zero skips. Raw output is retained outside the repository at
`C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T180048.log` (wrapper and Bash exit code 0).

The explicitly invoked public discovery used a 12-request ceiling, with up to five candidates per
venue. It stopped after the two discovery requests because both returned the safe transport
category `connect_failure` before an HTTP response. The redacted report is
[`g1-candidate-overlap-20261011T101230Z.json`](g1-candidate-overlap-20261011T101230Z.json). It
contains zero obtained candidates; consequently exact, possible, and no-match overlap counts are
not assessable (they are not zero-overlap findings). No order books were requested, no source
timestamps or latency measurements were available, and the Odds API was not called. The earlier
one-request Odds API observation cost one credit (`x-requests-last=1`); this follow-up added zero
credits. Its earlier zero participant-name overlap is not evidence about the new candidate set.

The earlier connectivity report did record HTTP 200 from both providers, so this run does not
establish a persistent device/network outage or a platform comparability failure; it only records
that this bounded discovery attempt could not connect. No mapping or policy values are proposed
from this failed measurement. B1/B11/B13 and B2/G2 remain pending measured evidence and review;
Wave 2 is not complete and cannot proceed to G2 approval from these results.

## Connectivity re-check — 2026-10-11T10:21Z

One key-free connectivity diagnostic ran outside the tool sandbox with TLS verification enabled
and no proxy bypass (the `trust_env=false` comparison ran only because no environment, WinHTTP or
Internet Settings proxy/PAC/auto-detection was found). Redacted report:
[`connectivity-diagnostic-20261011T102139Z.json`](connectivity-diagnostic-20261011T102139Z.json).

| Host | `curl.exe` | httpx `trust_env=true` / `false` |
| --- | --- | --- |
| `gamma-api.polymarket.com` | exit 35 (TLS connect error), no HTTP | `ConnectError` ← `ConnectionResetError`, errno 22 / winerror 64, no HTTP |
| `external-api.kalshi.com` | exit 35, no HTTP | same as Polymarket |
| `www.example.com` (control) | HTTP 200 | HTTP 200 / HTTP 200 |

`Test-NetConnection` hit its 9-second subprocess timeout for all three hosts, including the
control that succeeded over HTTPS, so it is again inconclusive. Both provider hosts fail during
connection/TLS setup for native curl and Python alike while general HTTPS succeeds; this is not a
project Python/httpx configuration defect and no code was changed. Because the same hosts returned
HTTP 200 at 09:33Z, the cause is an environmental/network-path condition affecting these provider
hosts in this window, not evidence about the providers or market overlap.

Per the stopping rule, no candidate discovery, order-book read or Odds API request was made after
this diagnostic (zero provider attempts, zero credits). G1 overlap remains unestablished; B1, B11,
B13 and B2/G2 have no proposals derived from it; Wave 2 is **not complete**.

## Connectivity restored and bounded discovery — 2026-10-11T12:56Z

The 10:21Z failure coincided with the NTU campus network, which the operator reports blocks these
venues. On a different network the same key-free diagnostic returned HTTP 200 from Polymarket,
Kalshi and the control under `curl.exe` and both httpx modes, and `Test-NetConnection` succeeded:
[`connectivity-diagnostic-20261011T125649Z.json`](connectivity-diagnostic-20261011T125649Z.json).
No security control was bypassed; using the campus network for live capture would require the
access question to be settled, not worked around.

One bounded discovery then ran (`--max-attempts 12 --candidates 5`, no Odds API):
[`g1-candidate-overlap-20261011T125724Z.json`](g1-candidate-overlap-20261011T125724Z.json).

- 12 of 12 attempts returned HTTP 200 (two discovery reads, ten order-book samples). Latency:
  Polymarket discovery 590 ms, books 201–338 ms; Kalshi discovery 1044 ms, books 255–260 ms.
- Polymarket: five recently updated binary markets (soccer awards, manager sacking, player
  shot props); all five books parsed with provider timestamps and ask/depth; bids were present
  for some sampled outcomes only.
- Kalshi: all five open markets returned first were multivariate cross-category parlays
  (`KXMVECROSSCATEGORY-*`). Their order-book responses had the expected `orderbook_fp` root but the
  parser classified them `malformed_response` — consistent with empty books raising "no usable
  price", not a format change; this needs one confirming read before the classification is fixed.
- No allow-listed rate-limit headers (`x-ratelimit-*`, `retry-after`) were present on either
  venue, so no quota evidence was observed.
- Overlap: 0 exact, 1 lexical suggestion, 8 no-match. The suggestion (shared token `samuel`:
  a Polymarket shot prop for one player vs a Kalshi NFL parlay naming a different player) is
  rejected on review. No mapping was created.

This sample does not show absence of overlap: unfiltered recency ordering surfaces parlays and
props that the other venue does not list. Establishing overlap needs a targeted discovery (Kalshi
`mve_filter=exclude` plus a chosen series; Polymarket by event/tag) over a human-chosen shared
topic. G1 overlap, settlement equivalence, B1/B11/B13 and B2/G2 remain open; Wave 2 is not
complete.

## Targeted FOMC discovery and G1 evidence pack — 2026-10-11T13:18Z

Provider access for Singapore-based, non-trading academic collection of public data was confirmed
permitted by the project lead and is recorded with its scope in
[`G1-EVIDENCE-FOMC-2026-10.md`](G1-EVIDENCE-FOMC-2026-10.md). Bounded targeted discovery of the
28 Oct 2026 FOMC decision (Kalshi `KXFEDDECISION-26OCT`, Polymarket event `606422`) returned 14/14
HTTP 200 and five matching brackets on each venue: 3 exact-bracket and 2 possible candidate pairs for
settlement review, 20 rejected. A proposed (unapproved) mapping is in
[`g1-proposed-mapping-fomc-2026-10.json`](g1-proposed-mapping-fomc-2026-10.json).

Valid empty order books are now the response exclusion `empty_order_book` (migration 0013; acceptance
record revision 3.5 proposed). The pack records two code prerequisites found while preparing the
mapping: derivation accepts only decimal odds, so probability quotes from both venues would be
excluded, and Polymarket single-token books yield incomplete outcome sets. Inter-update intervals and
published quota limits are not yet measured. B1, B2/G2, B11, B13 and the mapping are unapproved;
Wave 2 is not complete.

Full local gate after these changes, at `797abfa`:
`POSTGRES_PASSWORD=… bash scripts/check --with-services --with-linux-shutdown` — **ALL CHECKS RAN AND
PASSED** (exit 0): Ruff lint/format, 875 backend tests passed with 0 skipped, traceability, contract
validation (22 operations, 18 paths, 40 fixtures), 45 frontend tests, production build, 5 Linux
SIGTERM shutdown tests. Raw output is retained outside the repository at
`C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T212247.log`. Local run, not a CI pipeline.

## Wave 2 live path — real bounded session and exit (2026-10-11)

Decisions: B1, B11, B13 and G2/B2 signed off by the team for the FOMC exact-pair scope
(`docs/quality/DECISIONS.md`, "Wave 2 live decisions"). Measurement and policy derivation:
`G1-EVIDENCE-FOMC-2026-10.md` §10. Branches: `feat/polymarket-batch-books` →
`feat/g1-fomc-measurement` → `feat/probability-transform` → `feat/fomc-live-policy` →
`chore/wave2-live-exit` (local only).

**Real session** — [`wave2-live-session-20261011T142949Z.json`](wave2-live-session-20261011T142949Z.json),
one command (`--wave2-live-session --minutes 5`), development database, mapping v1, transform v2,
policy `wave2-live-policy-v1@b08569f62242`:

| Stage | Result |
| --- | --- |
| Live raw capture | Session 2, 14:29:56–14:34:56 UTC; Polymarket 10 batch reads, Kalshi 28 book reads; 38/38 HTTP 200, 0 failed, 0 without result; raw bodies retained in the local content-addressed store outside Git |
| Seal | `sealed`, drain `complete`; both venues `healthy` (max gap 31.3 s vs 140 s deadline) |
| Derivation | Batch, complete; 38/38 responses derived; 48 market snapshots (Polymarket 30, Kalshi 18), 96 derived quotes; 10 markets excluded `incomplete_outcome_set` — all Kalshi `C25` (cut 25), whose YES side had no resting bid, so no YES quote was synthesised |
| Detector | Live scope, contiguous seq 1–48, checkpoint 48; 18 `no_discrepancy`, 27 `insufficient_coverage` outside the 15 s alignment window (Polymarket snapshots evaluated against the previous cycle's Kalshi quote), 3 `insufficient_coverage` before both venues were seen; 0 qualifying |
| API | `GET /api/sessions/2` → sealed, 38 attempts/results/responses; `GET /api/discrepancies` → empty, contract-conformant (Postgres readers) |
| Dashboard | Sessions list and session #2 detail render the sealed session and counts; feed renders the honest empty state |

**No real discrepancy is claimed.** The largest cross-venue implied-probability difference in the
session was 0.0101 (e.g. hold YES: Kalshi 0.8485 vs Polymarket 0.8384), below the provisional 0.05
screening reference. The qualifying path is demonstrated only by the clearly labelled SYNTHETIC
replay test `tests/integration/test_wave2_live_session.py`, which runs the same capture → seal →
derive → detect → API code with synthetic books and asserts `screening_label = experimental`.

A first session attempt (session 1) stopped before any provider request on a defect — a direct
caller passed no stop hook; it is fixed with a regression test (`a45dc9f`) and session 1 remains an
unused `planned` row. The dashboard previously labelled Postgres-backed pages as fixture data; the
label is now scoped to fixture-backed feed health (`a7dac75`), which remains fixture-backed.

**Final gate**, at `a7dac75`:
`POSTGRES_PASSWORD=… bash scripts/check --with-services --with-linux-shutdown` — **ALL CHECKS RAN
AND PASSED** (exit 0): Ruff lint/format (163 files), 940 backend tests passed with 0 skipped,
traceability (every listed requirement 0 skipped, 0 failed), contract validation, 46 frontend tests,
production build, 5 Linux SIGTERM shutdown tests. Raw output:
`C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T223835.log`. Local run, not a CI pipeline.

**Status.** The Wave 2 completion criteria in this record are met locally: two comparable venues
(Polymarket + Kalshi) through live raw capture → sealed session → derivation → detector → Postgres
API → dashboard, with approved decisions and a passing gate. Limits that remain true: all flags are
`experimental` and no statistical validation is claimed (B7 pending); SCAL-01/PERF-02 stay
`foundation` (two venues, B13); acceptance-record revision 3.5 (`empty_order_book`) is a proposal;
feed health is fixture-backed; nothing is merged until peer review and Kelvin's approval.

## Detector ordering repair — 2026-10-11 (`fix/wave2-detector-ordering`)

Commit `19d453e`: the detector's latest-per-venue comparison quote was ranked by claim order
(`ORDER BY c.seq DESC`), so a delayed quote with an older provider timestamp, claimed later, could
displace a venue's newer quote. It now ranks by the approved quote-order key
`has_provider_ts DESC, provider_ts_or_epoch DESC, received_ts DESC, snapshot_id DESC`.

Regression `test_delayed_older_provider_quote_is_processed_but_newer_quote_stays_the_comparison`
(`tests/integration/g3a/test_0010_detector.py`): venue A at .70 (provider 09:00:10), venue B at .70,
then a delayed venue A quote at .50 with provider time 09:00:00 received last. Before the fix the
delayed snapshot's seq 3 compared .50 vs .70 and was a spurious `qualifying`; after it, the
delayed snapshot is still claimed (seq 3, durable input), the comparison uses venue A's newer
snapshot, and no discrepancy is recorded. Focused detector tests (`test_0010_detector.py`,
`test_wave2_live_session.py`, `test_synthetic_worker_processes.py`,
`test_discrepancies_reader_swap.py`, `test_detector_statistic.py`): 26 passed.

Re-evaluating the stored real-session derivation in a separate replay scope under the new key gave
identical decisions (18 `no_discrepancy`, 30 `insufficient_coverage`, 0 discrepancies): in that
session Polymarket provider times rose with receipt and Kalshi books carry none, so claim order
and the order key agreed. No provider call was made.

Full gate at `19d453e`: `POSTGRES_PASSWORD=… bash scripts/check --with-services
--with-linux-shutdown` — **ALL CHECKS RAN AND PASSED** (exit 0): 941 backend tests passed, 0
skipped; traceability, contract validation, 46 frontend tests, production build, 5 Linux shutdown
tests. Raw output: `C:\Users\HP\Desktop\sc3040\wave2-full-check-20261011T232259.log`. No
live-provider calls.
