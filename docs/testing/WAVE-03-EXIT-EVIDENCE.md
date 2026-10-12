# Wave 3 exit evidence — local verification (12 Oct 2026)

Against `WAVE-03-ACCEPTANCE.md` revision 2.2. **Local only**: nothing pushed, no MR opened, nothing
merged to `main`. The gate below ran on the locally integrated branch `chore/wave3-demo-exit`, which
contains MR-A, MR-B and MR-C via two **local verification merges** — not the reviewed merges §15
requires. **Wave 3 is therefore not complete under §15**; what remains is listed at the end.

## Branches

| MR | Branch | Commits |
| --- | --- | --- |
| MR-A | `feat/wave3-episodes-and-contract` | `e09a2c0` record + requirement IDs · `a4d8200` E-1/E-7 written first (strict xfail) · `0add9af` episodes, finalization, backfill, advisory lock, driver registry · `47d56ce` B18 contract + B17 deferral |
| MR-B | `feat/wave3-feed-health` | `492411f` schema + H-1/H-1b/H-2 written first (strict xfail) · `460eca5` evaluator, reader, health view, fault injection · `18dc0f6` load-independent fault injection |
| MR-C | `feat/wave3-coverage-and-venue-decision` | `93daffd` coverage diagnosis, V-1 outcome B (proposed), V-2 lint, R-3 · `e2bb43c` bounded third-venue spike and its evidence |
| MR-D | `chore/wave3-demo-exit` | `b8c45b6`/`878a62c` local merges · `929cb91` chain 0016 after 0015 + registry repair the first merge dropped · `4ac05a2` episode feed · `2edd376` same-origin health page/API status · `dbc9a34` B7 record + record check + real-session check · `dfce584` demo script · `72f0730` exit evidence · `220220b` local merge of the spike · `e62de57` live-session scope finalization + Wave 3 report · `015f139` live evidence · `b3f82dc` local merge of the R-1b fix · this commit |

## G-1 — final full local gate at `b3f82dc`

`POSTGRES_PASSWORD=… bash scripts/check --with-services --with-linux-shutdown` →
**`== scripts/check: ALL CHECKS RAN AND PASSED (local run, not a pipeline)`**, exit 0. Raw output:
`C:\Users\HP\Desktop\sc3040\wave3-full-check-20261012T040021.log` (outside the repository).

| Check | Result |
| --- | --- |
| Ruff lint / format | passed / 181 files formatted |
| Backend, PostgreSQL 16 + Redis 7 | **1040 passed, 0 skipped** in 682 s |
| Traceability matrix | **full** (no PARTIAL); 25 requirements, every one 0 skipped / 0 failed, incl. DET-02, BR-05, PROC-03 — all `foundation` |
| Contract | ok: 22 operations, 18 paths, 40 fixtures, **34 states**, 12 metadata carriers, 10 error codes |
| Frontend | 54 passed (9 files); `tsc --noEmit` and production build passed |
| Linux SIGTERM shutdown | 5 passed |

History: the gate at `dfce584` passed (1035 tests). The gate at `015f139` **failed one test**, R-1b:
under heavy load a moved Polymarket quote landed inside the alignment window of Kalshi's last real
quote — a genuine two-venue comparison the test had assumed away. Fixed in the test (`18dc0f6`:
Polymarket moves only after Kalshi has been silent longer than the window; post-drop decisions are
selected by receipt offset), stable 5/5, then this gate passed. Not a CI pipeline; the branch still
contains local verification merges.

## Real-history evidence (no provider calls)

[`wave3-real-session-check-20261012.json`](wave3-real-session-check-20261012.json): a copy of the
sealed Wave 2 database (original left at 0014) migrated to 0016. Backfill P1–P4 passed; both existing
scopes finalized (last seq 48, 0 episodes — there were 0 discrepancies). A **new replay scope** over
the same stored derivation reproduced the live scope's 48 decisions **in identical order** (E-7 on
real data). Health: both venues `up` mid-session and at its end, `unknown`/`session_drained` after
seal; Kalshi's end-of-session window: 27 markets parsed, 9 rejected, rate 0.33333 (the cut-25
exclusions). Coverage numbers: `WAVE-03-COVERAGE-DIAGNOSIS.md`.

## Live checks on the personal network (12 Oct 2026, 03:21-03:34 SGT)

| Check | Result |
| --- | --- |
| Key-free connectivity | Polymarket and Kalshi HTTP 200 under curl and httpx (TLS on, no proxy bypass) |
| Third-venue spike | [`wave3-third-venue-spike-20261011T192407Z.json`](wave3-third-venue-spike-20261011T192407Z.json), [`wave3-third-venue-manifold-detail-20261011T192448Z.json`](wave3-third-venue-manifold-detail-20261011T192448Z.json): 3 GETs of a 4-request ceiling, honest user agent, 0 credentials. PredictIt **403** (not worked around); Manifold "Fed decision in October?" is `MANA`, answers "Decrease (25 bps or more)" / "No change" / "Increase (25 bps or more)", resolution text cites the wrong meetings. No valid third venue |
| Real bounded session on Wave 3 code | [`wave3-live-session-20261011T192803Z.json`](wave3-live-session-20261011T192803Z.json), fresh database at 0016: 5 min, **40/40 HTTP 200**, sealed complete; 50 snapshots, 10 Kalshi cut-25 one-sided exclusions; detector seq 1-50 contiguous, **18 no_discrepancy, 32 insufficient_coverage, 0 qualifying, 0 episodes**; scope **finalized** (last seq 50); feed health per venue `none → unknown (first_evaluation) → up (success_observed) → unknown (session_drained)`, evaluated at session start, every cycle tick and drain; largest cross-venue gap 0.0101 |
| Dashboard during the session | Feed health showed both venues **Up** with advancing last-success times, API status operational, `/feed-health` loads directly; the feed shows the honest empty state |

Provider calls in Wave 3: 12 connectivity probes (key-free), 3 spike GETs, 40 session requests. Odds API: 0.

## Criteria

| Criteria | Status | Evidence |
| --- | --- | --- |
| E-1 … E-16 | **pass** | `test_wave3_episodes.py`, `test_wave3_episode_paths.py`, `test_wave3_backfill.py`, meta-tests; E-1/E-7 committed before integration |
| Paths 51–55, 61, 62, 64–67, 70, 73 | **pass** (rejection + acceptance pairs naming the constraint; races for 52, 64, 73) | same; B-1/meta-test 3 green |
| B17-1 | **pass** — recorded as deferred; exactly one revision per episode | `DECISIONS.md` B17 |
| B18-1 | **pass locally** — one MR, all six artefacts; **approval pending** | `47d56ce`; `test_contract_b18.py` |
| H-1 … H-14, H-1b | **pass**; H-1/H-1b/H-2 committed before the evaluator | `test_wave3_feed_health*.py` |
| Paths 56–60, 63, 68, 69, 71, 72 | **pass** (63 race) | same |
| R-1a | **not applicable** (outcome A not reached) | V-1 |
| R-1b, R-2 | **pass** — live-loop fault injection: Kalshi `down`, 0 discrepancies, `insufficient_coverage` with the policy reason; visible through the API and dashboard | `test_r1b_…`, frontend test |
| R-3 | **pass** — isolation for both approved venues | `test_r3_…` |
| C-1, C-2 | **pass** — four numbers recorded, sweep reported, constants pinned unchanged | coverage report + tests |
| V-1 | **recorded as outcome B, PROPOSED** — not approved. The bounded spike ran (3 public GETs): PredictIt refused (403); Manifold is play money, matches only "No change" exactly, and its resolution wording is inconsistent | spike reports, `CR-WAVE3-SCAL-01-PERF-02.md`, `DECISIONS.md` |
| V-2 | **pass** — lint refuses any claim beyond the two approved venues | `test_v2_…` |
| B7-1 | **record exists with all five items — as a proposal**, not approved | `DECISIONS.md` B7 |
| B7-2 | **pass** — statistic SHA-256 pinned; `experimental` on every surface | `test_wave3_record_and_b7.py` |
| S-1 … S-4, S-7 | **pass** — tracked script with expected screens, budgets (18 min), drivers, fallbacks, labelled replay fallback, two-venue narrative | `WAVE-03-DEMO-SCRIPT.md` |
| **S-5, S-6** | **OUTSTANDING** — no dry run on another machine; none after the last code change | demo script dry-run table |
| G-1 | **pass on the local integration**; must be re-run on the reviewed merge commit of MR-D | above |
| Exit item 10 | **pass** — every §10 criterion id in exactly one §14 row, mechanically | `test_every_section_10_criterion_appears_in_exactly_one_mr_row` |

## Deviations recorded

- `fhs_rate_matches_counts` is written division-safe (`CASE WHEN markets_parsed = 0 THEN true …`):
  the verbatim §4.6a CHECK raised `DivisionByZero` for "zero parsed with a non-null rate", i.e. refused
  for the wrong reason. Meaning unchanged; the refusal now comes from the named unavailability rule.
- The evaluator treats an evaluation older than the projection's `evaluated_at` as a no-op (health
  history never runs backwards); tested.
- R-1b uses a compressed synthetic health policy (1 s / 2 s) so a drop is observable in seconds; the
  real 70/140 s boundaries are pinned by H-1b.
- Two demo-breaking defects found by an author-machine browser check were fixed (`2edd376`): the API
  status call was cross-origin, and the feed-health page shared the proxied `/health` path.

## Follow-up: two missed defects (`fix/wave3-episode-outcome-closure`, 12 Oct 2026)

A review after the exit record found two defects that the Wave 3 tests did not cover. This is a
correction of missed coverage, **not** a new approval or completion claim; nothing above changes
status because of it.

| # | Defect | Fix | Commit |
| --- | --- | --- | --- |
| P0 | `record_below_threshold()` advanced **every** open episode of an event on any `no_discrepancy`, so an outcome with a single eligible venue could close on another outcome's evidence (§3.3: insufficient coverage must not advance) | An episode advances only when **its own** outcome had at least two distinct venues in the decision's comparison set and a below-threshold range; a qualifying decision resets only its own outcome and advances nothing else. The 0015 backfill applies the same rule from `detector_input_quotes`, so E-11 parity holds. The public decision/provenance model is unchanged | `3193b4e` |
| P1 | `finalize_scope()` raised on a second call (duplicate finalization row) | Under the same checkpoint and advisory locks, an already finalized scope returns its recorded result and changes nothing; inputs stay refused (path 64) | `544bfe0` |

Note on P0: with today's derived layer every snapshot carries its event's complete outcome set,
so all outcomes of an event share coverage and the defect was latent; the detector no longer
relies on that invariant. The 0015 migration was edited in place because it is unmerged and
unreleased; databases already migrated locally held no discrepancies to backfill.

Tests added: the specified regression (A one venue, B two venues below threshold, three
`no_discrepancy` cycles → A stays open at 0, B closes), the positive case (comparable A advances;
a qualifying decision on B leaves A alone), selector cases, a missing-threshold refusal, and
finalize-twice (no exception, one finalization row, episodes and discrepancy provenance unchanged,
inputs still refused). Focused episode, backfill and detector suites with Postgres and Redis:
**56 passed**.

Full gate at `544bfe0`: `bash scripts/check --with-services --with-linux-shutdown` →
**`ALL CHECKS RAN AND PASSED`**, exit 0 — backend **1045 passed, 0 skipped**; traceability full,
25 requirements, 0 skipped / 0 failed; contract ok (34 states); frontend 54 passed; production
build passed; Linux shutdown 5 passed. Raw output:
`C:\Users\HP\Desktop\sc3040\wave3-followup-check-20261012T045013.log`. No contract or UI surface
changed. No live-provider call was made.

## Rebased onto `main` before push (12 Oct 2026)

Wave 2 reached `main` squashed (`d7affaf`, merged as `7622456`), so the Wave 2 commits under these
branches were not in `main`'s history and every branch conflicted with it. Before the first push the
Wave 3 commits were replayed onto `origin/main` with unchanged messages; no pushed or reviewed
history was rewritten. Hashes cited **above** are the pre-rebase commits the earlier gates actually
ran on. The rebuilt `chore/wave3-demo-exit` tree equals the pre-rebase follow-up tree plus exactly
`main`'s own additions.

| Branch | Base | Commits (old → new) |
| --- | --- | --- |
| MR-A `feat/wave3-episodes-and-contract` | `origin/main` | `e09a2c0`→`0aa95dd` · `a4d8200`→`dd9b6bc` · `0add9af`→`8f926fb` · `47d56ce`→`042b5ec` |
| `fix/wave3-episode-outcome-closure` | MR-A | `3193b4e`→`6fd3f2a` · `544bfe0`→`a2f7814` |
| MR-B `feat/wave3-feed-health` | MR-A | `492411f`→`5061a9c` · `460eca5`→`4973f13` · `18dc0f6`→`6e9a29d` · new `6cacc23` chains 0016 after 0015 and adds BR-05 (formerly `929cb91` in the integration branch) |
| MR-C `feat/wave3-coverage-and-venue-decision` | `origin/main` | `93daffd`→`4011952` · `e2bb43c`→`4213879` |
| MR-D `chore/wave3-demo-exit` | MR-B | merges MR-C (`89f82d3`) and the follow-up (`4dc9484`); `4ac05a2`→`558589c` · `2edd376`→`8642ed3` · `dbc9a34`→`0fcfed5` · `dfce584`→`83a8a6b` · `72f0730`→`5c0bc16` · `e62de57`→`727961d` · `015f139`→`f9a0b08` · `5cbfa6c`→`7f50645` · `645cebf`→`6e99ac7` |

`main` at `7622456` fails the gate on its own: an unused import in `g1_probe.py` (lint), six
fixtures missing from `x-fixtures` (contract) and `JobBadge.tsx` importing types that do not
exist (build). `fix/main-gate-baseline` (`d9563c2`, `50296e0`, `dab01d8`) removes the three and
merges first.

Gate on the expected final `main` — this branch at `6e99ac7` merged with `fix/main-gate-baseline`
(local trial merge, not pushed): `bash scripts/check --with-services --with-linux-shutdown` →
**`ALL CHECKS RAN AND PASSED`**, exit 0 — ruff passed, 181 files formatted; backend **1045 passed**;
contract ok (34 states); frontend 54 passed; production build passed; Linux shutdown 5 passed. Raw
output: `C:\Users\HP\Desktop\sc3040\wave3-final-main-check-20261012T135523.log`. Not a CI pipeline.
After the last merge, `git diff 6e99ac7 origin/main` should show only the three main fixes and
this note.

## What remains before Wave 3 can be called complete (§15)

1. Peer review and Kelvin's approval of MR-A, MR-B, MR-C, then MR-D; real merges in the order in
   `tasks/MR-TRACKER.md` (MR-B rebased onto MR-A so 0016 revises 0015).
2. Approval of **B18**, the **V-1 outcome B change request**, the **B7** proposal, and the health
   policy's provisional rejection window (Quality Plan, MON-01).
3. **S-5/S-6**: a dry run from a clean clone on a machine that is not the author's, after the last code
   change, recorded with date, machine and outcome.
4. G-1 re-run on the MR-D merge commit.
