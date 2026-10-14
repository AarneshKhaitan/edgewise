# Wave 4 demo — operator checklist

One page for the person at the keyboard. The full storyline and the reasons behind each rule are in
[WAVE-04-DEMO-SCRIPT.md](WAVE-04-DEMO-SCRIPT.md); the decisions are in WAVE-04-ACCEPTANCE revision 2.14.

## 30 minutes before

1. Close Chrome tabs you do not need, VS Code and Firefox: the laptop runs out of memory with them open.
2. Decide the network:
   - **Phone hotspot** — Polymarket and Kalshi are reachable, so a *Live* session is possible.
   - **NTU Wi-Fi** — both venues are blocked: run *Demo* sessions only, and leave live capture off.
3. `src\backend\.env` is a copy of `.env.example` with your Groq key added. Nothing else needs editing.
4. Start Docker Desktop, then reset the demo database to the prepared baseline (below).

## Reset to the prepared demo database

Use it before every rehearsal, and after any run that left data you do not want on screen. It drops
`edgewise_demo` and restores the saved baseline exactly; nothing is deleted by hand.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise
docker compose up -d --wait
.\scripts\demo_reset.ps1
```

Stop windows 2 and 3 first (Ctrl+C) if they are running; window 1 may stay up. The reset prints the
restored state — it must read `sessions 2 live, 4 demo`, `episodes 8`, `explanations done 8`,
`datasets 3`, `backtests 3`, `migration 0022_venue_probes`.

To make the current database the new baseline (only when the data is the way you want it):

```powershell
.\scripts\demo_reset.ps1 -Action snapshot
```

The baseline file is `C:\Users\HP\Desktop\sc3040\demo-baseline\edgewise_demo-baseline.dump`. It holds
captured market data, so it stays outside the repository.

## The four windows

Each is its own PowerShell window, left open for the whole demo.

**Window 1 — API.** Everything it needs is in `.env`.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
& .\.venv\Scripts\python.exe -m alembic upgrade head
& .\.venv\Scripts\python.exe -m uvicorn app.api.app:create_app --factory --host 127.0.0.1 --port 8000
```

**Window 2 — explanation worker.** Calls Groq; the cap is the most it may ever send.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
$env:EDGEWISE_EXPLAIN_MODE = "live"
$env:EDGEWISE_LLM_ENABLED = "true"
$env:EDGEWISE_LLM_MAX_CONCURRENCY = "1"
$env:EDGEWISE_EXPLAIN_MAX_CALLS = "15"
$env:EDGEWISE_EXPLAIN_PACE_SECONDS = "15"
& .\.venv\Scripts\python.exe -m app.workers.explain
```

**Window 3 — capture worker.** On the hotspot only, also run the live line before starting it.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\backend
$env:EDGEWISE_INGEST_MODE = "requests"
$env:EDGEWISE_DETECT_QUEUE_EXPLANATIONS = "1"
$env:EDGEWISE_CAPTURE_ALLOW_LIVE = "1"
& .\.venv\Scripts\python.exe -m app.workers.ingest
```

**Window 4 — dashboard,** then open `http://localhost:5173/` full screen.

```powershell
Set-Location C:\Users\HP\Desktop\sc3040\edgewise\src\frontend
$env:VITE_DEMO_DATA = "false"
$env:VITE_FEED_HEALTH_SOURCE = "postgres"
npm run dev
```

## Environment switches

| Switch | Where | Value | Effect |
| --- | --- | --- | --- |
| `EDGEWISE_LLM_ENABLED` | `.env` / window 2 | `false` / `true` | The model is on only inside the explanation worker |
| `EDGEWISE_EXPLAIN_MAX_CALLS` | window 2 | `15` | Hard cap on Groq requests for that worker; restart it for a fresh cap |
| `EDGEWISE_EXPLAIN_PACE_SECONDS` | window 2 | `15` | Gap between Groq requests (at least 10) |
| `EDGEWISE_DETECT_QUEUE_EXPLANATIONS` | window 3 | `1` | Each new episode is queued for an explanation |
| `EDGEWISE_CAPTURE_ALLOW_LIVE` | window 3 | `1` on the hotspot, unset on NTU | Live sessions and the Feed health reachability check may call the venues |
| `VITE_DEMO_DATA` | window 4 | `false` | Real API data; `npm run dev:fixtures` is the fallback |

Spend limits in the database: 5000 cents and 100 calls a day on the system and administrator ledgers.

## Checks before the audience arrives

- Feed: the two live FOMC Hike episodes and six *Demo* episodes, every one with an explanation.
- Sessions: the *Start a capture session* form; sessions 13–16 tagged *Demo*.
- Datasets: *FOMC hike holdout*, *Politics & elections demo set*, *Geopolitics & world events demo set*.
- Feed health: on the hotspot both venues read **Up · reachable**; on NTU they read **Down**.
- The sidebar reads "Development Admin (administrator)"; no yellow *Demonstration data* banner.

## Attempting a live session

Try *Live* only when **all** of these hold:

1. You are on the hotspot and Feed health shows **both venues Up**.
2. Window 3 was started with `EDGEWISE_CAPTURE_ALLOW_LIVE = "1"`.
3. Window 2 is running (a fresh cap if you have already used calls).

Then: Sessions → *Live* → *2 minutes* → *Start session*. About 2½ minutes to *Done*. A new live
episode appears only if the venues disagree by at least 0.01 (1 point) — that is the market's
choice, not ours, and often it does not happen.

## Fallbacks

| What happens | Do this | Say |
| --- | --- | --- |
| Feed health shows **Down**, or a *Live* request fails | Start a **Demo** session instead | "The venues are blocked on this network; this is a simulated demo session, labelled Demo." |
| The live session seals but **no new episode** appears | Open the prepared live FOMC Hike episodes on the feed | "Nothing crossed the 1-point threshold just now; here are the live episodes we captured earlier." |
| A request stays **Waiting for the capture worker** | Check window 3 is running | "Sessions are run by a separate capture worker." |
| A report says **no explanation worker has picked this up** | Check window 2 is running | "Explanations come from a separate worker under a call cap." |
| An explanation is **deferred** (cap spent) | Restart window 2 for a fresh cap | "The worker stops at its cap; it never overspends." |
| A backtest stays **Queued** | Check window 2 is running | "Runs are executed by the same controlled worker." |
| The API will not start or the database is down | Stop window 4 and run `npm run dev:fixtures` in it | "This is the labelled fixture fallback" — the yellow banner says so |
| Anything on screen you do not want | After the demo, reset (above) | — |
