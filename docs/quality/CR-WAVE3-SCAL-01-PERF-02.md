# Change request — SCAL-01 and PERF-02 in Wave 3 (V-1 outcome B)

**Raised 12 Oct 2026 by Aarnesh (Lead Developer). Status: PROPOSED — requires review by the team
(Jun Hoa, Aditi, Sean) and Kelvin's approval. It is not approved by being written down.**

## What is not met

> SCAL-01 — EDGEWISE shall concurrently ingest and reconcile at least three independent configured
> venue feeds under the defined ingestion workload.

PERF-02 carries the same three-venue workload assumption. Wave 3 delivers **two** independent
venues (Polymarket, Kalshi), approved under B1/B13 for the FOMC rate-decision scope.

## Why

1. **No third venue has been evidenced.** Outcome A (WAVE-03-ACCEPTANCE §5) needs a third
   independent comparable venue with permitted academic access, event overlap with the FOMC scope,
   manually shown settlement equivalence, a distinct failure domain, an adapter, mapping version 2
   and a demonstrated three-venue session. None of that exists.
2. **The bounded third-venue spike found no valid third venue** (12 Oct 2026, personal network, 3
   public GETs of a 4-request ceiling, 0 credentials, honest user agent;
   [`wave3-third-venue-spike-20261011T192407Z.json`](../testing/wave3-third-venue-spike-20261011T192407Z.json),
   [`wave3-third-venue-manifold-detail-20261011T192448Z.json`](../testing/wave3-third-venue-manifold-detail-20261011T192448Z.json)):
   - **PredictIt** (real money): its public market-data endpoint answered **HTTP 403** to an honestly
     identified academic client, and its terms page is also refused to automated fetch. Access was
     not worked around; PredictIt cannot be a venue from here.
   - **Manifold** lists the meeting ("Fed decision in October?"), but it is **play money (`MANA`)**,
     only **one** of its three answers ("No change") matches an approved exact bracket — the others
     are "25 bps or more" ranges, the class B1 rejected as ambiguous — and its resolution wording is
     internally inconsistent (it cites the "March" statement and a "September2026" meeting for an
     October market). It fails comparability and settlement equivalence as recorded.
   - No candidate supports mapping version 2 or a three-venue session.
3. **The Wave 2 candidate is not comparable.** The Odds API is a sportsbook aggregator; it lists no
   FOMC rate-decision markets, so it cannot be a third venue for this scope (G1 evidence pack).

## What is claimed instead

- Two independent venues in distinct failure domains (`polymarket-clob`, `kalshi-exchange`),
  concurrently ingested and reconciled; PROC-01 isolation evidenced for the full approved set (R-3).
- SCAL-01 and PERF-02 stay at `foundation`; no test, report, dashboard or demo claims three venues
  (V-2 lint).
- Resilience is the outcome-B form: a dropped feed goes `down` with no false discrepancy and an
  honest `insufficient_coverage` (R-1b). With two venues, dropping one leaves no comparable pair.

## What would reverse it

A bounded, opt-in third-venue spike (≤ a recorded request budget, public data, no credentials in
Git) establishing every outcome-A item above, then mapping v2 and a demonstrated three-venue
session. That is a new decision record, not an edit to this one.
