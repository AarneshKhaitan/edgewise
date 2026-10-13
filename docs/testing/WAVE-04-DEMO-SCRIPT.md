# Wave 4 demo script — automatic explanation from first-party evidence, evaluation and analytics

Tracked deliverable for `WAVE-04-ACCEPTANCE.md` §15 (revision 2.13). The **offline** part runs on any
machine and calls no external service. The **live demonstration** is a separate acceptance step that
runs **only with the owner's explicit approval, on a personal network** (decision 2.13-2); until it has
run and succeeded, Wave 4's live path is **not** called proven.

Every flag and every explanation shown is **experimental**. Nothing claims statistical significance,
calibration, final accuracy or PERF-06 (B7, B8, C-10). Evidence is **first-party market data only**:
quote ages against the versioned 70 s freshness reference, and order-book facts labelled as
liquidity **context, not proof of a cause**. `information_driven` cannot be produced from it.

**Driver:** Aarnesh Khaitan. **Fallback driver:** Bernard.

## Preparation (not timed)

1. A clean clone of the merged branch; `scripts/bootstrap`; Docker Desktop running;
   `docker compose up -d --wait`; `cd src/backend && alembic upgrade head` against a demo database.
2. API with the Postgres readers, as Wave 3, plus `EDGEWISE_EVALUATION_READER=postgres`:
   `EDGEWISE_ENVIRONMENT=development EDGEWISE_AUTH_MODE=disabled EDGEWISE_DISCREPANCY_READER=postgres
   EDGEWISE_SESSION_READER=postgres EDGEWISE_FEED_HEALTH_READER=postgres EDGEWISE_EVALUATION_READER=postgres
   EDGEWISE_DATABASE_URL=<demo db> python -m uvicorn app.api.app:create_app --factory --port 8000`.
3. Dashboard: `VITE_DEMO_DATA=false VITE_FEED_HEALTH_SOURCE=postgres npm run dev`.

## Offline demonstration (no external call)

| # | Step | Expected | Budget |
| --- | --- | --- | --- |
| 1 | `pytest tests/integration/wave4/test_integration_exit.py -q` | `2 passed`: a live scope's detector queues one job, one worker binds first-party evidence **before** inference, a fake provider answers, the report read path serves `done` with first-party citations; and two replay runs over one frozen dataset produce identical packets, classifications and metric values (D-4) | 2 min |
| 2 | `pytest tests/integration/wave4/test_automatic_explanation.py -q` | Each rule of revision 2.13 as its own test: one job per new live revision and none backfilled; a restart recovers queued jobs; `information_driven` refused on first-party evidence; a budget stop **defers**; the model disabled sends nothing and leaves jobs queued; the worker refuses to start unless concurrency is 1 and a call cap is set | 2 min |
| 3 | Dashboard in fixture mode (no `VITE_DEMO_DATA=false`) → `/d/d-2001` and `/d/d-2003` | The **"Demonstration data"** banner; a cited explanation marked `(experimental)`; a **deferral shown as an operational state, never a result**. Say: *this is fixture data, not a live result* | 2 min |
| 4 | `pytest tests/integration/wave4/test_payload_store_lifecycle.py tests/integration/g3a/test_restore_drill.py -q` | The sweep refuses while anything could be writing, never deletes a referenced or young blob across all five sources, and the restore drill re-hashes every reference, naming a missing object and a corrupt one separately | 2 min |

## Live demonstration — approval-gated checklist (do NOT run without explicit approval)

Preconditions, each checked and recorded before step L1:

- [ ] The owner has approved this run in writing, including **N = the approved number of Groq calls**.
- [ ] A **personal network** (not NTU campus Wi-Fi, which blocks both venues); TLS verification on.
- [ ] `GROQ_API_KEY` only in the ignored `src/backend/.env`; never echoed, printed or pasted.
- [ ] The demo database holds the D5 price row (`EDGEWISE_LLM_PRICE_REF`, not a placeholder) and the
      operator-configured `system` and `account:system` ledgers with the approved cap — the worker
      refuses otherwise and never creates a cap for itself.
- [ ] The detector threshold is the versioned `0.05` of `config/wave2/live-policy-v1.json`. **It is
      never lowered to manufacture a discrepancy.**

| # | Step | Expected | If it does not happen |
| --- | --- | --- | --- |
| L1 | One bounded session with queueing on: `EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1 python -m app.workers.ingest --wave2-live-session --execute --policy config/wave2/live-policy-v1.json --mapping config/wave2/fomc-2026-10-mapping-v1.json --minutes 5 --report <new path outside the repo>` | Session sealed; the report's detector block shows `claimed` and `last_seq` | Network or provider down: stop; record it; no retry loop |
| L2 | Verify capture → detector → episode → job in the database: `SELECT count(*) FROM explanation_jobs WHERE run_id IS NULL AND state = 'queued'` | One queued job per **new** live episode revision of the session | **No qualifying discrepancy** (the Wave 2 session had none at 0.05): go to L5 |
| L3 | Start exactly one worker: `EDGEWISE_EXPLAIN_MODE=live EDGEWISE_LLM_ENABLED=true EDGEWISE_EXPLAIN_MAX_CALLS=<N> EDGEWISE_LLM_MAX_CONCURRENCY=1 python -m app.workers.explain`; stop it (Ctrl+C) after the drain logs `explain.pass` | At most **N** provider calls; each job `done`, `failed`, or `deferred` (`budget_exhausted` / `daily_call_limit`), never `unresolved` for a budget stop | Jobs left `queued` once the cap is spent: that is correct, not a fault |
| L4 | Open the report of a discrepancy in an explained episode | The explanation (`stale_pricing`, `liquidity_driven` or `unresolved`), `(experimental)`, the **first-party note**, and the cited quote-age / order-book items | Report a defect; do not re-run calls |
| L5 | **Fallback only if nothing qualified live:** offline steps 1 and 3 — the clearly labelled stored replay fixture | Say explicitly: *no live discrepancy qualified at the versioned threshold; this is replay/fixture data* | — |

Afterwards: record call count, outcomes, ledger totals and the session id in a dated evidence note
(figures only — no response body, evidence text, key or payload), as `WAVE-04-G5A-EVIDENCE.md` did.

## Dry runs

| Date | Machine | From a clean clone | Outcome |
| --- | --- | --- | --- |
| — | **not yet performed** | — | **OUTSTANDING** — the offline steps pass in the suite; the live checklist awaits approval |
