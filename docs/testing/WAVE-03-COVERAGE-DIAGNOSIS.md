# Wave 3 coverage diagnosis — sealed Wave 2 session (C-1, C-2)

Generated 12 Oct 2026 by `python -m app.diagnostics.coverage` against the sealed Wave 2 real
session (session 2, batch derivation 1, live detector scope 1) in the local development database.
Read-only transaction; **0 provider calls; no constant changed.** Raw numbers:
[`wave3-coverage-diagnosis-20261011T181949Z.json`](wave3-coverage-diagnosis-20261011T181949Z.json).

The session recorded **48 decisions: 18 `no_discrepancy`, 30 `insufficient_coverage`**. Each
hypothesis below was measured independently.

| # | Hypothesis | Measured | Reading |
| --- | --- | --- | --- |
| **C-H1** | Timestamp basis differs by venue | Kalshi 18/18 snapshots `received_ts` basis, 0 with a provider timestamp; Polymarket 30/30 `provider_ts` basis. **20 of 30** insufficient decisions involve a mixed-basis pair | Every cross-venue comparison is mixed-basis by construction; the basis does not itself exclude anything (alignment uses receipt time), but it is why provider-time alignment is unavailable |
| **C-H2** | 15 s alignment against a 30 s cadence | 36 decisions had an earlier other-venue quote (12 had none yet). Receipt offsets min 1.6 s, median 16.0 s, max 29.0 s. **18/36 (50%) inside 15 s** — exactly the 18 `no_discrepancy` | Sensitivity, **reported not adopted**: 15 s → 18/36; 20 s → 26/36; 30 s → 36/36; 45 s → 36/36 |
| **C-H3** | Incomplete books remove one side | **10** `incomplete_outcome_set`, **all Kalshi `KXFEDDECISION-26OCT-C25`** (cut 25 bps; YES side had no resting bid) | Clustered on one venue and one bracket. It accounts for 10 of the 12 "no counterpart" decisions: Polymarket's cut-25 snapshots never had a Kalshi partner |
| **C-H4** | Snapshot cadence asymmetry | Polymarket 10 responses → 30 markets (3.0 per batch response) → 30 snapshots; Kalshi 28 responses → 28 markets (1.0 per response) → 18 snapshots + 10 excluded | Batch shape (one Polymarket batch carries all three markets) plus the C-H3 exclusions; no market was lost |

**Reconciliation.** 30 insufficient = 12 with no counterpart yet (10 cut-25 per C-H3, 2 first-cycle)
+ 18 outside the 15 s window (C-H2). Both effects are structural: the window question belongs to a
**B2 revision**, and the cut-25 gap to Kalshi's book on that bracket. Wave 3 changes neither:
`config/wave2/live-policy-v1.json` is unchanged (alignment 15 s, freshness 70 s), and a test pins it.
