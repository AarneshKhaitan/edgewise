# Wave 3 demo script — episodes, persisted feed health, two venues (S-1 to S-7)

Tracked deliverable for WAVE-03-ACCEPTANCE §8.3. **Narrative: two independent venues (Polymarket,
Kalshi), V-1 outcome B as proposed** — see `docs/quality/CR-WAVE3-SCAL-01-PERF-02.md`. The script
never claims a third venue (S-7; enforced by the V-2 lint).

**Driver:** Aarnesh Khaitan. **Fallback driver:** Bernard. **Total time budget: 18 minutes**
(plus 5 minutes of capture that runs while step 3 is narrated).

Every flag shown is **experimental**; no step claims statistical significance (B7 pending).

## Preparation (before the audience arrives; not timed)

1. A clean clone of the merged branch; `scripts/bootstrap`; Docker Desktop running.
2. `docker compose up -d --wait`; `cd src/backend && alembic upgrade head` against a demo database.
3. A **permitted network** (not NTU campus Wi-Fi, which blocks both venues). Check with
   `python -m app.workers.connectivity_diagnostic --execute --report <new path>`.
4. API with the Postgres readers:
   `EDGEWISE_ENVIRONMENT=development EDGEWISE_AUTH_MODE=disabled EDGEWISE_DISCREPANCY_READER=postgres
   EDGEWISE_SESSION_READER=postgres EDGEWISE_FEED_HEALTH_READER=postgres EDGEWISE_DATABASE_URL=<demo db>
   python -m uvicorn app.api.app:create_app --factory --host 127.0.0.1 --port 8000`.
5. Dashboard: `VITE_DEMO_DATA=false VITE_FEED_HEALTH_SOURCE=postgres npm run dev` → `http://127.0.0.1:5173/`.

## Steps

| # | Step (driver action) | Expected on-screen result | Budget | Fallback |
| --- | --- | --- | --- | --- |
| 1 | Open the dashboard at `/` | "Discrepancy feed" with the empty state **"No live discrepancies right now … It does not mean the venues agree."** No "Demonstration data" banner | 1 min | If the page is blank: check the terminal for the API; reload. If the API cannot start, switch to fixture mode (step 6 fallback) and say so |
| 2 | Open **Feed health** (nav link; `/feed-health`) before any session | Both venues **"No data"** (unknown), rejection rate **"Unavailable"**, the market-level meaning note, and **API status** showing postgres up | 2 min | If API status reads "could not be read", continue — health data is the point; note it as a defect |
| 3 | Start one bounded session: `python -m app.workers.ingest --wave2-live-session --execute --policy config/wave2/live-policy-v1.json --mapping config/wave2/fomc-2026-10-mapping-v1.json --minutes 5 --report <new path>` and narrate §3/§4 while it runs | Terminal shows the session id; after ~5 min, the report path with `claimed`/`last_seq` | 2 min narration (5 min capture in background) | **Network blocked or provider down:** skip to step 4 with the sealed Wave 2 session (#2 in the Sessions list) and say capture was not possible live |
| 4 | Refresh **Feed health** during capture | Polymarket and Kalshi **Up**, last success within seconds, recent events `none → up (first_evaluation)` | 2 min | If a venue shows Degraded/Down, that is the honest state — explain the 70 s / 140 s boundaries |
| 5 | After the run, open **Sessions** → the new session | **Sealed · drain complete**, capture counts (attempts = results = responses; failures 0) | 2 min | Sealed Wave 2 session #2: 38 / 38 / 38, failures 0 |
| 6 | Open the **Feed** | **Live:** episode cards if any qualifying decision occurred, each with **Live**, episode state and **revision 1 of 1**. **Expected most often: the empty state** — the Wave 2 session had 0 qualifying decisions (max gap 0.0101 vs 0.05) | 3 min | **Qualifying-discrepancy fallback (labelled replay):** restart the API without the Postgres readers and the dashboard without `VITE_DEMO_DATA=false`. The **"Demonstration data"** banner is shown; the feed lists episode **e-11 (open, 2 observations)** and **e-10 (closed: below threshold for three comparable cycles)**. Say explicitly: *this is fixture/replay data, not a live result*. Optionally run `pytest tests/integration/g3a/test_wave3_episodes.py -k b18` to show a replay scope's discrepancies are never served as live |
| 7 | Open a report (`/d/<id>`) | Compared prices, divergence, **Episode** section (Live or "Replay — not live", state, opened time, revision 1 of 1), **Experimental screening**, threshold reference, "Explanation not requested" | 2 min | Fixture report `d-1006` in fixture mode (banner shown) |
| 8 | Feed health after the session ends | Both venues back to **No data** with `up → unknown (session_drained)` in recent events | 1 min | Same view on the Wave 2 copy |
| 9 | Resilience, outcome B: run `pytest tests/integration/g3a/test_wave3_feed_health_paths.py -k r1b -q` | `1 passed`; narrate: Kalshi dropped, health went **down** from elapsed time, **zero** discrepancies although Polymarket moved, decisions `insufficient_coverage` with the policy reason | 2 min | Show the frontend test "shows a dropped feed as down with the transition history" |
| 10 | Close: two venues, V-1 outcome B proposed, coverage diagnosis (C-H1…C-H4), B7 proposal | `docs/testing/WAVE-03-COVERAGE-DIAGNOSIS.md` on screen | 1 min | — |

## Dry runs (S-5, S-6)

| Date | Machine | From a clean clone | After the last code change | Outcome |
| --- | --- | --- | --- | --- |
| — | **not yet performed on a machine other than the author's** | — | — | **OUTSTANDING** — S-5 and S-6 are not met |

An author-machine check on 12 Oct 2026 (not S-5) exercised steps 1, 2, 5, 7 and 8 against a migrated
copy of the sealed Wave 2 session and found two defects, both fixed before this script was written:
the API-status panel was cross-origin (CORS-blocked), and the feed-health page shared the proxied
`/health` path so a refresh showed API JSON. That is exactly the class of fault S-5 exists to catch.
