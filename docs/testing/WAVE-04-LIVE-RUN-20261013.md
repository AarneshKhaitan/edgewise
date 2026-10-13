# Wave 4 bounded live run — 13 Oct 2026 (figures only)

Run by the owner's explicit approval of 13 Oct 2026, on a personal network, from
`chore/wave4-integration-exit` at `02f7e38`, against the development database
`127.0.0.1:5432/edgewise_g5a_dev` (migration `0019_local_call_cap`), following
`WAVE-04-DEMO-SCRIPT.md` exactly. Detector threshold **0.05** (`wave2-live-policy-v1@b08569f62242`),
unchanged. No key, provider body, evidence text or payload is recorded here; raw venue bodies remain in
the local content-addressed store, outside Git.

**Outcome: no live discrepancy qualified, so no explanation job was created and no Groq request was
made. The labelled replay fallback was used. Wave 4's live explanation path is therefore NOT proven
by this run** (revision 2.13, decision 2).

**Corrected offline, 13 Oct 2026, from stored facts only (no new request).** The session report's `policy.path` was hard-coded and its venue section listed every venue in the database. The report now records the file the session actually read (matched by its recorded SHA-256) and only the session's own venues, with attempt counts; `corrections` in each JSON says so.

| Step | Command | Exit | Result |
| --- | --- | --- | --- |
| L0 | `live_preflight` (+ `--status`), `alembic current` | 0 | 11/11 PASS; `0019_local_call_cap (head)` |
| L1 | `connectivity_diagnostic --execute` | 0 | 12 probes: Polymarket and Kalshi HTTP 200 on all curl and httpx probes, TLS verification enabled; `Test-NetConnection` reported failure for every host including the `www.example.com` control (a probe-tool limitation, not a block) — [`wave4-live-connectivity-20261013T193536.json`](wave4-live-connectivity-20261013T193536.json) |
| L2 | `ingest --wave2-live-session --execute --minutes 5`, `EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1` | 0 | session 3 `sealed`, drain `complete`; derivation 3 `complete`; detector scope 3 — [`wave4-live-session-20261013T193536.json`](wave4-live-session-20261013T193536.json) |
| L3 | `live_preflight --status` | 0 | no new queued job |
| L4 | explanation worker, `EDGEWISE_EXPLAIN_MAX_CALLS=2` | — | **not run**: nothing to explain (runbook: skip to L5) |
| L5 | `pytest tests/integration/wave4/test_integration_exit.py` | 0 | 2 passed — **replay with a fake provider, not a live result** |

## Capture and detection (session 3, 11:36:43–11:41:43 UTC)

| Figure | Kalshi | Polymarket |
| --- | --- | --- |
| Attempts / responses (all `ok`) | 28 / 28 | 10 / 10 |
| Max gap between responses | 31.2 s | 30.8 s |
| Snapshots | 18 | 30 |
| Health during capture | healthy (`unknown → up → unknown (session_drained)`) | healthy (same) |

Derivation: 38 responses derived; 48 markets derived, 10 with an incomplete outcome set; 96 derived
quotes. Detector: 48 inputs claimed, processing contiguous to seq 48 — **31 `insufficient_coverage`**
(28 with fewer than two venue observations inside the 70 s freshness / 15 s alignment policy, 3 with
fewer than two venue observations at all) and **17 `no_discrepancy`**. **0 discrepancies, 0 episodes,
0 explanation jobs.**

## Provider calls and money

| Figure | Before | After |
| --- | --- | --- |
| Live explanation jobs | 2 `done` (G5a) | 2 `done` (unchanged) |
| Groq requests | 2 (G5a) | 2 — **0 made by this run** |
| `system` ledger reserved / spent (cents) | 0.0000 / 0.1035 | 0.0000 / 0.1035 |
| `account:system` ledger reserved / spent | 0.0000 / 0.1035 | 0.0000 / 0.1035 |
| Deferrals by reason | none | none |

## What this shows, and what it does not

It shows the live capture → derivation → detector path running on real venue data under the
approved policy, with the automatic-explanation hook armed and correctly creating **nothing** when
nothing qualified — no job, no reservation, no call. It does **not** exercise a live explanation:
the detector found no gap ≥ 0.05 with two comparable venues, as in the Wave 2 and Wave 3 sessions.
Proving the live explanation path needs a session in which a discrepancy qualifies at the
unchanged threshold; the threshold is never lowered to manufacture one.
