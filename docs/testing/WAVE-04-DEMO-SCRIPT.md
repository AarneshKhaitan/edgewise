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

All commands are **Windows PowerShell**, one command per line. Environment variables are set with
`$env:NAME = "value"` on their own line and removed afterwards; nothing uses Unix inline
`NAME=value command` syntax. The database, payload store and provider key come from the ignored
`src\backend\.env` through the application's settings; no command prints a credential.

## The dashboard demo — what the audience sees (revision 2.14)

The audience sees **only the dashboard**. It is backed by the prepared development database: two
real live FOMC sessions with their explained episodes and the frozen live holdout; three **demo**
sessions over simulated politics and world-events markets, their six explained episodes and two frozen
demo datasets (each labelled *Demo* on every page); and feed health. From the dashboard an
administrator can start a bounded capture session (revision 2.14 row 5) and a backtest; the browser
only records the request, and the capture and explanation workers do the work under their caps. A
**demo** session simulates order books for the demo markets (politics & elections, geopolitics &
world events), with no network call, and is labelled *Demo* everywhere (row 6) — never present it as
live. The FOMC markets are never simulated. **Fixture mode is the labelled
emergency fallback.**

### Preparation (operator, before the audience arrives; not timed)

The one-page version is [WAVE-04-OPERATOR-CHECKLIST.md](WAVE-04-OPERATOR-CHECKLIST.md). Before each
rehearsal, restore the prepared database with `.\scripts\demo_reset.ps1` (from the repository root,
with windows 2 and 3 stopped).

Four PowerShell windows, all left open. The database target comes from the ignored `src\backend\.env`.

Window 1 — services, migrations, and the API as the development administrator (so datasets can be
created and frozen on screen):

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise
docker compose up -d --wait
Set-Location .\src\backend
$py = ".\.venv\Scripts\python.exe"
& $py -m alembic upgrade head
& $py -m app.explain.live_preflight --status
$env:EDGEWISE_AUTH_MODE = "disabled"
$env:EDGEWISE_DEV_IDENTITY = "privileged"
$env:EDGEWISE_DISCREPANCY_READER = "postgres"
$env:EDGEWISE_SESSION_READER = "postgres"
$env:EDGEWISE_FEED_HEALTH_READER = "postgres"
$env:EDGEWISE_EVALUATION_READER = "postgres"
& $py -m uvicorn app.api.app:create_app --factory --host 127.0.0.1 --port 8000
```

Window 2 — the controlled explanation worker. It explains each new episode a session produces and
executes backtests started on screen, with the model **on** under a hard call cap: a session that
finds one episode costs 1 request to Groq and a run of the 2-case holdout costs 2, so a cap of 15 allows
several sessions and backtests plus retries, and nothing more. `EDGEWISE_EXPLAIN_PACE_SECONDS = 15` shortens the
gap between requests from the default 65 s (the worker refuses anything under 10 s), so a run takes
about 25 s. The administrator's ledger allows 10 calls a day within its cent cap. If the network or the
budget is not available, start it with `EDGEWISE_LLM_ENABLED = "false"` instead: a run then completes
with every case deferred and the run page says so.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
$env:EDGEWISE_EXPLAIN_MODE = "live"
$env:EDGEWISE_LLM_ENABLED = "true"
$env:EDGEWISE_LLM_MAX_CONCURRENCY = "1"
$env:EDGEWISE_EXPLAIN_MAX_CALLS = "15"
$env:EDGEWISE_EXPLAIN_PACE_SECONDS = "15"
& .\.venv\Scripts\python.exe -m app.workers.explain
```

Window 3 — the capture worker, which runs the sessions requested on screen, one at a time, and has
the detector queue an explanation for each new episode. **Live** capture calls Polymarket and Kalshi,
which NTU Wi-Fi blocks: set `EDGEWISE_CAPTURE_ALLOW_LIVE` only on a network that reaches both venues (a
phone hotspot), and only with the owner's approval. Without it a *Live* request fails at once with
"Live capture is not enabled on the capture worker." and no call is made; *Demo* requests always run.

Only on a network that reaches both venues, and with the owner's approval, first run:

```powershell
$env:EDGEWISE_CAPTURE_ALLOW_LIVE = "1"
```

Then, in every case:

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
$env:EDGEWISE_INGEST_MODE = "requests"
$env:EDGEWISE_DETECT_QUEUE_EXPLANATIONS = "1"
& .\.venv\Scripts\python.exe -m app.workers.ingest
```

A 1-minute session takes about 90 s from the click to *Done* (capture, seal, derivation, screening);
its explanation follows about 15 s later.

Window 4 — the dashboard, then open `http://localhost:5173/` full screen:

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\frontend
$env:VITE_DEMO_DATA = "false"
$env:VITE_FEED_HEALTH_SOURCE = "postgres"
npm run dev
```

Check before starting: the feed shows the two live FOMC Hike episodes and six demo episodes tagged
*Demo* (US presidency, House control, UK Prime Minister; ceasefire, EU AI Act, US–Iran), each with its
explanation; Sessions shows the *Start a capture session* form and sessions 13–15 tagged *Demo*;
Datasets lists *FOMC hike holdout* (live) and *Politics & elections demo set* and *Geopolitics & world
events demo set* (tagged *Demo*), all frozen; Backtests lists the earlier model-on runs as *Completed*; the sidebar reads "Development Admin
(administrator)"; no demonstration banner is shown. The only spend possible during the demo is the
explanation worker's capped calls.

### The storyline (about 12 minutes)

| # | Page | Say | On screen |
| --- | --- | --- | --- |
| 1 | **Feed** (`/`) | EDGEWISE watches the same market on Polymarket and Kalshi, de-vigs both, and flags when they disagree — grouped into episodes so one disagreement is one card | Two FOMC Hike episodes from two live sessions, each card with its earlier observations, the probability ruler, `Experimental screening`, the threshold reference with its `Demo threshold` tag (the sessions ran under the demo policy) |
| 2 | **Report** (open the newest episode's card) | The market was observed at one time and the detector decided a few minutes later; both are kept, and quote ages are measured from the market time | Divergence, compared prices with ages, "market observed … · detector decided …" |
| 3 | Report → **Explanation** | The explanation was produced automatically: the detector queued it, one worker bound first-party evidence *before* calling the model, the model's answer was validated against that evidence | `Liquidity-driven · confidence 90% (experimental)`, the narrative, the first-party note, two cited order-book items by name |
| 4 | **Feed health** | During a session each venue's feed is judged on the data captured, against a 70 s freshness policy; between sessions the capture worker checks each venue's status endpoint every 30 s | Both venues *Up* (reachable · checked N s ago · not capturing) on a network that reaches them, *Down* with the failure kind on one that does not; last success and transition history |
| 5 | **Sessions** → *Start a capture session* | Capture happens only inside planned, bounded sessions, and an administrator can start one from here; the browser records the request and the capture worker runs it | Choose *Live* on a network that reaches the venues (window 3 started with live capture enabled), otherwise *Demo* and say it simulates the demo markets (one politics and one world-events market disagree by 4–6 points); 1 minute; *Start session*. The request moves *Waiting* → *Capturing and screening* → *Done* with its session link (about 90 s; talk through the sealed sessions and their attempted / recorded / stored counts meanwhile) |
| 5b | **Feed** → the new episode | The session's disagreement was screened as soon as it sealed and its explanation queued automatically | The new episode at the top (tagged *Demo* if it was a demo session); open it: the explanation goes from queued to done within about 15 s |
| 6 | **Datasets** | An administrator labels reference cases; freezing makes them immutable and digests them | The frozen *FOMC hike holdout* (2 live cases, one per episode) and the two demo sets — *Politics & elections* and *Geopolitics & world events*, 3 cases each, tagged *Demo* — with their manifest digests. To show the form, create a draft and leave it unfrozen |
| 7 | **Backtests** | Any analyst can replay a frozen dataset; the run is pinned to its inputs and executed by the controlled worker, which binds evidence and asks the model case by case under the call cap | Choose *FOMC hike holdout* (live) from the dropdown — a run on a demo set is tagged *Demo* and costs 3 calls and start: the run page shows Queued → Running → Completed in about 25 s (talk through the pinned inputs meanwhile). Each case then shows the model's explanation with its cited evidence; the reference label is never shown |
| 8 | **Analytics** | Each figure carries its numerator and denominator; a figure that cannot be computed says why instead of showing zero | The new run's figures: coverage, accuracy, reference ambiguity and model unresolved, each with its numerator and denominator |
| 9 | Close | Every write is one granted database procedure; the only spend is the worker's capped model calls; flags are experimental, uncalibrated, and never a trading recommendation | The footer and the rail note |

### If something goes wrong

| Problem | Do this | Say |
| --- | --- | --- |
| The venues are unreachable | Nothing: the demo never needs a live call | "This is the stored real session from 13 Oct." |
| A *Live* request fails or its session records only failed results | Start a *Demo* session instead | "The venues are blocked on this network; this is a simulated demo session, and it is labelled Demo." |
| A capture request stays *Waiting* | The page notes after 30 s that no capture worker has picked it up. Check window 3 is running | "Sessions are run by a separate capture worker." |
| A new episode's explanation stays queued | Check window 2 is running and its cap is not spent | "The explanation worker runs one job at a time under its call cap." |
| A backtest stays *Queued* | The run page warns after 30 s that no worker has picked it up. Check window 2 is running | "Runs are executed by a separate controlled worker." |
| A run completes with cases deferred | The model was unreachable or the cap was spent. Open the earlier completed model-on run instead | "The worker never retries past its cap; here is the run from before." |
| The API will not start or the database is down | Stop window 4 and start fixture mode: `npm run dev:fixtures` | "This is the labelled fixture fallback" — the yellow *Demonstration data* banner says so on every page |

## Offline demonstration (no external call)

| # | Step (from `src\backend`) | Expected | Budget |
| --- | --- | --- | --- |
| 1 | `& $py -m pytest tests/integration/wave4/test_integration_exit.py -q` | `2 passed`: a live scope's detector queues one job, one worker binds first-party evidence **before** inference, a fake provider answers, the report read path serves `done` with first-party citations; and two replay runs over one frozen dataset produce identical packets, classifications and metric values (D-4) | 2 min |
| 2 | `& $py -m pytest tests/integration/wave4/test_automatic_explanation.py -q` | Each rule of revision 2.13 as its own test: one job per new live revision and none backfilled; a restart recovers queued jobs; `information_driven` refused on first-party evidence; a budget stop **defers**; the model disabled sends nothing and leaves jobs queued; the worker refuses to start unless concurrency is 1 and a call cap is set | 2 min |
| 3 | Dashboard in fixture mode (start it without `VITE_DEMO_DATA`) → `/d/d-2001` and `/d/d-2003` | The **"Demonstration data"** banner; a cited explanation marked `(experimental)`; a **deferral shown as an operational state, never a result**. Say: *this is fixture data, not a live result* | 2 min |
| 4 | `& $py -m pytest tests/integration/wave4/test_payload_store_lifecycle.py tests/integration/g3a/test_restore_drill.py -q` | The sweep refuses while anything could be writing, never deletes a referenced or young blob across all five sources, and the restore drill re-hashes every reference, naming a missing object and a corrupt one separately | 2 min |

## Live demonstration — approval-gated runbook (do NOT run without explicit approval)

Fixed for this run, by the owner's decision of 13 Oct 2026:

- a **personal network** only — never NTU campus Wi-Fi; TLS verification stays on;
- the detector threshold stays the approved **0.01** of `config/wave4/live-policy-v2.json` (owner
  decision, revision 2.13 row 9; v1's 0.05 is history); it is
  **never lowered** to manufacture a discrepancy;
- **exactly one** explanation worker, `EDGEWISE_LLM_MAX_CONCURRENCY = 1`;
- **`EDGEWISE_EXPLAIN_MAX_CALLS = 2`**. The cap is a hard ceiling on requests that reach Groq. Once two
  calls are spent: a job **already in progress** is stopped before its next call and deferred as
  `local_call_cap` — no further attempt, reservation, settlement or charge; a **different queued job
  never started** stays `queued`, untouched, for a future approved worker run. So
  no automatic retry can make a third Groq request;
- **first-party market-data evidence only**; no news, web or tool call exists;
- evidence written up as **figures only** — no response body, evidence text, key or payload.

Every step runs from `src\backend` in **one** PowerShell window.

**L0 — Preflight (offline, read-only).** Prints the database target as host, port and name only, then
PASS or FAIL for: development environment, one job at a time, the approved v2 threshold 0.01 (its reference hashing its body) and freshness 70 s
unchanged, tokenizer, payload store, provider key present (value never shown), a recorded
non-placeholder price, both operator-configured ledgers, and the system analyst. **Stop on any FAIL.**
The ledgers must exist before L2: the detector queues jobs in the same transaction as the episode.

**`EDGEWISE_DATABASE_URL` is set by the operator only** — in the ignored `src\backend\.env` or in this
PowerShell session — because it holds credentials. This runbook never writes, prints or inspects it.

The two references below are typed in, never copied from this document. They must **exactly** match:
`EDGEWISE_LLM_PRICE_REF` the seeded `llm_prices.price_ref` row recorded under D5 for this provider and
model, and `EDGEWISE_LLM_TOKENIZER_REF` the approved upper-bound tokenizer reference. If they are
already in `.env`, type the same values. A mismatch fails the preflight's price or tokenizer check.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
$py = ".\.venv\Scripts\python.exe"
$priceRef = Read-Host "EDGEWISE_LLM_PRICE_REF (exactly the seeded llm_prices.price_ref)"
$tokenizerRef = Read-Host "EDGEWISE_LLM_TOKENIZER_REF (exactly the approved tokenizer reference)"
$env:EDGEWISE_LLM_PRICE_REF = "$priceRef"
$env:EDGEWISE_LLM_TOKENIZER_REF = "$tokenizerRef"
& $py -m alembic current
& $py -m app.explain.live_preflight
& $py -m app.explain.live_preflight --status
```

Both commands are read-only. They report only safe fields — the database host, port and name, the
migration revision, the configured reference **names**, PASS/FAIL, and figures — never a user,
password, URL or key. The shape of a passing run (values elided here on purpose; yours come from your
own seeded rows and `.env`):

```text
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
0019_local_call_cap (head)
database target: 127.0.0.1:5432/<your demo database> (credentials not shown)
PASS  environment is development: development
PASS  one explanation job at a time: EDGEWISE_LLM_MAX_CONCURRENCY=1
PASS  detector threshold is the approved policy's: 0.01 in live-policy-v2.json
PASS  freshness reference unchanged: 70 s
PASS  tokenizer reference set: <your approved tokenizer reference>
PASS  payload store configured: EDGEWISE_BLOB_URI
PASS  provider key configured: value never shown
PASS  a recorded, non-placeholder price: <your seeded price_ref>
PASS  ledger system configured by the operator: cap … cents, … calls/day
PASS  ledger account:system configured by the operator: cap … cents, … calls/day
PASS  the system analyst exists: 1 row(s)
```

The revision must read `(head)` at `0019_local_call_cap` or later; anything earlier, run
`& $py -m alembic upgrade head` first. **Any FAIL: stop.**

**L1 — Connectivity (public venue calls).**

```powershell
$stamp = Get-Date -Format "yyyyMMddTHHmmss"
& $py -m app.workers.connectivity_diagnostic --execute --report "C:\Users\HP\Desktop\sc3040\wave4-live-connectivity-$stamp.json"
```

**L2 — One bounded 5-minute session with queueing on (public venue calls).**

```powershell
$env:EDGEWISE_DETECT_QUEUE_EXPLANATIONS = "1"
& $py -m app.workers.ingest --wave2-live-session --execute --policy ..\..\config\wave4\live-policy-v2.json --mapping ..\..\config\wave2\fomc-2026-10-mapping-v1.json --minutes 5 --report "C:\Users\HP\Desktop\sc3040\wave4-live-session-$stamp.json"
Remove-Item Env:EDGEWISE_DETECT_QUEUE_EXPLANATIONS
```

**L3 — Capture → detector → episode → job (offline).** Compare `live_jobs.queued` with L0's status:
one new queued job per **new** live episode revision. **If none was added, nothing qualified at 0.01:
skip L4 and go to L5.**

```powershell
& $py -m app.explain.live_preflight --status
```

**L4 — Exactly one worker, at most two Groq calls.** Stop it with Ctrl+C once it logs `explain.pass`.

```powershell
$env:EDGEWISE_EXPLAIN_MODE = "live"
$env:EDGEWISE_LLM_ENABLED = "true"
$env:EDGEWISE_LLM_MAX_CONCURRENCY = "1"
$env:EDGEWISE_EXPLAIN_MAX_CALLS = "2"
& $py -m app.workers.explain
Remove-Item Env:EDGEWISE_EXPLAIN_MODE
Remove-Item Env:EDGEWISE_LLM_ENABLED
Remove-Item Env:EDGEWISE_LLM_MAX_CONCURRENCY
Remove-Item Env:EDGEWISE_EXPLAIN_MAX_CALLS
& $py -m app.explain.live_preflight --status
```

Expected: `live_provider_attempts` up by **at most 2**; each job `done`, `failed`, or `deferred`
(`budget_exhausted` / `daily_call_limit`, or `local_call_cap` when the cap stopped a retry with no
charge) — a budget stop is never `unresolved`; jobs left `queued` once the cap is spent are correct,
not a fault. A timeout after hand-off is charged its full reservation: it may have run. Then open the report of a discrepancy in an explained
episode: the classification (`stale_pricing`, `liquidity_driven` or `unresolved`), `(experimental)`,
the first-party note and the cited quote-age and order-book items.

**L5 — Labelled replay fallback, only if nothing qualified live (offline).**

```powershell
& $py -m pytest tests/integration/wave4/test_integration_exit.py -q
```

Then the fixture dashboard (started without `VITE_DEMO_DATA`), whose **"Demonstration data"** banner
is shown. Say explicitly: *no live discrepancy qualified at the approved 0.01 threshold; this is
replay/fixture data, not a live result.*

**After.** Clear the session references, then record the session id, the call count, job outcomes and
ledger totals from `--status` in a dated evidence note — figures only, as `WAVE-04-G5A-EVIDENCE.md` did.

```powershell
Remove-Item Env:EDGEWISE_LLM_PRICE_REF
Remove-Item Env:EDGEWISE_LLM_TOKENIZER_REF
```

## Dry runs

| Date | Machine | From a clean clone | Outcome |
| --- | --- | --- | --- |
| — | **not yet performed** | — | **OUTSTANDING** — the offline steps pass in the suite; the live runbook awaits approval |
