# Wave 4 live explanation demo — 13 Oct 2026 (figures only)

Follows [`WAVE-04-LIVE-RUN-20261013.md`](WAVE-04-LIVE-RUN-20261013.md). Run with the owner's explicit
approval, on a personal network, against `127.0.0.1:5432/edgewise_g5a_dev` (`0019_local_call_cap`).
No key, provider body, evidence text or model narrative is recorded here.

**Corrected offline, 13 Oct 2026, from stored facts only (no new request).** Each session report's `policy.path` was hard-coded and its venue section listed every venue in the database. The report now records the file the session actually read (matched by its recorded SHA-256) and only the session's own venues, with attempt counts; `corrections` in each JSON says so. The demo session's report now names `config/wave4/demo-policy-0.01.json`, the experimental 0.01 policy it ran under.

## Under the approved policy: still nothing

| Session | Policy | Responses (Kalshi / Polymarket) | Decisions | Discrepancies |
| --- | --- | --- | --- | --- |
| 3 | `wave2-live-policy-v1`, **0.05** | 28 / 10 | 31 insufficient coverage, 17 no discrepancy | 0 |
| 4 | `wave2-live-policy-v1`, **0.05** | 27 / 10 (+1 Polymarket timeout) | 30 insufficient coverage, 18 no discrepancy | 0 — [`report`](wave4-live-session-20261013T194612.json) |

Measured on session 3: 34 aligned cross-venue pairs (within 15 s), **max gap 0.0101, median 0.0101** —
a steady ~1-point offset between the venues; zero pairs at 0.02 or above.

## The 0.01 threshold — the demo policy, since adopted as the live policy

The owner chose **0.01** for this demonstration. It is a separate, versioned file,
[`config/wave4/demo-policy-0.01.json`](../../config/wave4/demo-policy-0.01.json)
(`threshold_ref = wave4-demo-policy-v1-0.01-provisional`, status *provisional demo threshold, not
calibrated*), identical to `live-policy-v1` except `detector_threshold`. **`live-policy-v1` (0.05) is
unchanged**. **After this run the owner adopted 0.01 as the live policy:**
[`config/wave4/live-policy-v2.json`](../../config/wave4/live-policy-v2.json)
(`wave2-live-policy-v2@eab6a85dabf2`, revision 2.13 row 9), the same values as `live-policy-v1`
except the threshold. Session 5 itself ran under the demo file above — same threshold, a different
file and reference — and its report names that file. Flags at 0.01 stay experimental, never a
detection claim (B7): the gap flagged here is the venues' standing ~1-point offset.

## The demo run

| Step | Exit | Result |
| --- | --- | --- |
| Session 5, demo policy, `EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1` | 0 | sealed, drain complete; Kalshi 29/29, Polymarket 10/10 `ok`; 49 inputs → **18 qualifying** (statistic 0.0101 each), 31 insufficient coverage; **1 episode**, closed at finalization (`scope_finalized`) — [`report`](wave4-demo-session-20261013T195222.json) |
| Detector queueing | — | **1** explanation job — one per new live episode revision, as designed (18 discrepancies, one revision) |
| One worker, `EDGEWISE_EXPLAIN_MAX_CALLS=2` | stopped after its first pass | `explain.pass`: 1 job, **1 Groq request** |

| Figure | Value |
| --- | --- |
| Attempt | 1, outcome `ok`, 1,066 input / 870 output tokens, 2,750 ms |
| Evidence bound before inference | first-party market data only (quote age + liquidity context per venue) |
| Explanation | **`liquidity_driven`**, confidence 0.90, 2 citations — both first-party *liquidity context* items |
| Settlement | `settled`: reserved 0.3098, charged 0.0682 (provider-reported) notional cents |
| Ledgers `system` / `account:system` | reserved 0.0000 → 0.0000; spent 0.1035 → **0.1717** each; fault none |
| Groq requests | **1** of the 2 allowed; none blocked by the cap |

The report for the episode's first discrepancy is served at `/d/1` with the explanation, the
`(experimental)` label, the first-party note and the threshold reference
`wave4-demo-policy-v1-0.01-provisional`.

## What this proves, and what it does not

It proves the **live explanation path end to end on real venue data**: capture → derivation →
detector → episode → one queued job → one worker → first-party evidence bound before inference →
a real Groq call under the call cap → validated, cited explanation → settlement → report. It does
**not** show a qualifying discrepancy under the former 0.05 policy (v1) — none occurred in four
sessions — and the classification is the model's reading of first-party facts, labelled experimental,
with no accuracy or calibration claim.
