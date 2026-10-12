# G1 evidence pack — Polymarket + Kalshi, FOMC October 2026 decision

Status: **evidence and proposals for review — nothing here is approved.** Prepared 11 Oct 2026 by
Aarnesh Khaitan on `fix/wave2-readiness-followup`. B1, B2/G2, B11, B13 and the mapping remain
pending their documented reviews (Wave 2 acceptance record §1).

## 1 Access, authentication and terms

| Item | Evidence |
| --- | --- |
| Access permission | Recorded 11 Oct 2026: the project lead (Aarnesh Khaitan) confirmed that provider access for **Singapore-based, non-trading, academic collection of public market data** is permitted. Source: project lead's written instruction in the working session; no provider correspondence is attached. Venue replacement is not being revisited. |
| Scope of that permission | Public, unauthenticated GET endpoints only; no accounts, keys, orders or trading. The Odds API is outside this pack. |
| Authentication | None used. Kalshi `external-api.kalshi.com/trade-api/v2` and Polymarket `gamma-api` / `clob` public reads. |
| Official sources cited per request | `https://docs.kalshi.com/getting_started/quick_start_market_data`, `https://docs.polymarket.com/getting-started/api` |
| Network constraint | NTU campus Wi-Fi blocks both venues (TLS reset before HTTP; [`connectivity-diagnostic-20261011T102139Z.json`](connectivity-diagnostic-20261011T102139Z.json)). Collection must run from a network where access is permitted; the block is never bypassed. |

## 2 Availability and response format

Key-free connectivity: HTTP 200 from both venues under curl and httpx, with TLS verification on
([`connectivity-diagnostic-20261011T125649Z.json`](connectivity-diagnostic-20261011T125649Z.json)).

Targeted discovery (fixed rules, operator-named events, no title matching):
[`g1-targeted-fomc-20261011T131839Z.json`](g1-targeted-fomc-20261011T131839Z.json) — 12/12 HTTP 200;
[`g1-targeted-fomc-wording-20261011T131953Z.json`](g1-targeted-fomc-wording-20261011T131953Z.json) —
2/2 HTTP 200, re-read of the two events only because the first report truncated rules text at 1,200
characters (fixed in `g1_targeted.py`; regression test added).

| Venue | Endpoint | Format observed |
| --- | --- | --- |
| Kalshi | `GET /events/KXFEDDECISION-26OCT?with_nested_markets=true` | `{event, markets}`; event has `series_ticker`, `strike_date`, `mutually_exclusive: true`, `settlement_sources`; 5 binary markets with `yes_sub_title`, `rules_primary/secondary`, top-of-book `yes_bid/ask_dollars` and sizes |
| Kalshi | `GET /markets/{ticker}/orderbook` | `{orderbook_fp: {yes_dollars, no_dollars}}` fixed-point levels; **no provider timestamp** |
| Polymarket | `GET gamma-api /events/606422` | event with `negRisk: true`, rules `description`, tags (`fed-rates`, `fomc`, …); 5 binary markets with `groupItemTitle`, `outcomes`, `clobTokenIds`, `bestBid/bestAsk` |
| Polymarket | `GET clob /book?token_id=` | one token's `bids/asks` levels and millisecond `timestamp` |

Earlier unfiltered discovery also showed that recency-ordered Kalshi `/markets` returns multivariate
parlays first ([`g1-candidate-overlap-20261011T125724Z.json`](g1-candidate-overlap-20261011T125724Z.json));
those order books were empty and are now classified `empty_order_book`, not malformed (migration 0013).

## 3 Bid/ask/depth (single sample, 13:18:41–44Z)

| Bracket | Kalshi YES bid / ask | Polymarket Yes bid / ask |
| --- | --- | --- |
| Cut >25 / 50+ decrease | — / 0.01 | 0.001 / 0.002 |
| Cut 25 / 25 decrease | — / 0.01 | 0.005 / 0.006 |
| Hold / No change | 0.84 / 0.85 | 0.83 / 0.84 |
| Hike 25 / 25 increase | 0.15 / 0.16 | 0.15 / 0.16 |
| Hike >25 / 50+ increase | — / 0.01 | 0.003 / 0.004 |

**Depth is not comparable as parsed today.** `KalshiAdapter` reports the size at the best level only;
`PolymarketAdapter` reports the summed size of every level. Either definition is defensible; choosing
one is a G2 comparability decision, not a silent code change.

## 4 Event overlap and settlement review items

Both venues list the same five mutually exclusive brackets for the FOMC meeting of 27–28 Oct 2026
(decision 28 Oct). Rule-based pairing: **3 exact-bracket candidates** (hold, cut 25, hike 25),
**2 possible** (Kalshi ">25bps" vs Polymarket "50+ bps", each direction) and 20 rejected pairs.
None is a mapping; settlement equivalence is **not asserted**. Open items for the human review:

1. **Rate measured.** Polymarket states the upper bound of the target range. Kalshi's API rules say
   "Hike/Cut of N bps" without naming the bound; the full Kalshi contract terms must be checked.
2. **Off-grid moves.** Polymarket rounds an unlisted change *up* to the nearest 25 bps (12.5 → 25).
   Kalshi's API wording does not state how a non-multiple of 25 resolves. This is why the
   ">25" vs "50+" pairs are only *possible*; it also affects the exact "25" pairs for a 12.5 move.
3. **Cancelled or postponed meeting.** Kalshi: if the meeting does not occur on its scheduled date,
   "Fed maintains rate" resolves Yes. Polymarket: if no statement is released by the end date of the
   *next* scheduled meeting, it resolves "No change". A postponed meeting can resolve differently.
4. **Intermeeting move.** Polymarket measures the change "versus the level prior to the October
   meeting"; Kalshi names a decision "on October 28". An emergency move before the meeting is not
   addressed identically.
5. **Trading close.** Kalshi markets close 28 Oct 17:59Z (before the 18:00Z statement); Polymarket's
   end date is 29 Oct 03:59Z. Quotes after Kalshi's close are not comparable.
6. Kalshi's API rules text drops the ">" character ("Cut of   25bps"); the label and the worked example
   ("a 50-basis-point hike resolves 'Hike >25 bps' to Yes") carry the meaning.

## 5 Timestamps, closing quotes, retention

- Polymarket books carry a millisecond `timestamp`; sampled values were 4–27 s older than receipt,
  consistent with a last-change time. Kalshi books carry none, so Kalshi freshness can only use the
  receipt time — a B2 freshness/alignment input.
- Closing-quote availability: not measured. Kalshi closes before the announcement; whether either
  venue's public API serves a final pre-close book after close is unknown.
- Retention: these reports keep allow-listed metadata only. Raw bodies are retained only by an
  approved collection session (raw-capture schema 0003/0012), which has not been run.

## 6 Latency, update intervals, quota

| Request | n | Latency (ms) |
| --- | --- | --- |
| Kalshi event read | 2 | 1017, 1338 |
| Kalshi order book | 5 | 273–363 |
| Polymarket event read | 2 | 117, 164 |
| Polymarket book | 5 | 224–322 |

- **Inter-update intervals: not measured.** One window cannot measure them. B13 cadence and B2
  freshness need a bounded repeated-sampling measurement, proposed below.
- **Rate limits / quota:** no `x-ratelimit-*` or `retry-after` header appeared in any of the 26
  recorded requests (12 unfiltered discovery, 12 targeted, 2 re-reads) or on the Polymarket
  responses inspected during identifier lookup; no 429 occurred. Quota evidence must therefore come from each
  provider's published limits, which this pack does not yet cite.

Requests made for this pack: 3 identifier lookups and 2 field-shape reads (ad hoc, in memory,
bodies never written; endpoints `/events?series_ticker=KXFEDDECISION|KXFED`, gamma
`/events?tag_slug=fed-rates`, then the two named events), 12 targeted and 2 wording re-reads — 19
public GETs. 0 Odds API calls, 0 credits.

## 7 Blockers before a real bounded session can derive and detect

These are code/design prerequisites, independent of approvals:

1. **Probability prices are not derivable.** `normalise_market` accepts only decimal odds > 1 and
   writes `price_format="decimal"`; every Kalshi and Polymarket quote (e.g. 0.84) would be excluded
   as `unsupported_price_format`. A probability transform (new transform version, identity v2
   already distinguishes `price_format`) needs G2 approval of its de-vig/normalisation rule.
2. **Polymarket outcome sets are incomplete per response.** A single-token `/book` response holds
   one outcome, so a binary market is excluded as `incomplete_outcome_set`. Options for B13/G2:
   read both tokens and assemble per poll, derive the No side as the complement of the Yes book
   (as the Kalshi adapter already does), or use an endpoint that returns both outcomes.
3. **Depth definition** (section 3) must be unified or declared non-comparable.

## 8 Proposed mapping

[`g1-proposed-mapping-fomc-2026-10.json`](g1-proposed-mapping-fomc-2026-10.json): one canonical binary
event per bracket; 3 pairs proposed `mapped`, 2 proposed `ambiguous` with their reason, 20 pairs
excluded. Status **proposed**; not loaded by any code; requires the section 4 review, G2 sign-off,
peer review and Kelvin's approval.

## 9 Inputs for pending decisions (proposals only)

- **B1 topology:** two independent venues (Kalshi, Polymarket), separate hosts and failure domains
  (Polymarket Gamma and CLOB are separate hosts). Scope: one event family, FOMC Oct 2026.
- **B13 / B11:** at most 2 event reads + 10 book reads per poll cycle covers all five brackets on
  both venues. Cadence cannot be proposed until inter-update intervals are measured. Suggested
  next measurement: one bounded run sampling the hold and hike-25 books on both venues every 10 s for
  5 minutes (≤ 120 requests), outside CI, on a permitted network.
- **B2/G2:** freshness must use receipt time for Kalshi; alignment must end at Kalshi's 17:59Z close;
  section 4 items 2–5 are comparability exclusions to decide; the detector threshold remains the
  provisional reference already recorded.

## 10 Bounded measurement and derived policy (B11, G2/B2) — 2026-10-11

Decisions B1, B11, B13 and G2/B2 were signed off by the team on 11 Oct 2026 and are recorded in
`docs/quality/DECISIONS.md` ("Wave 2 live decisions"); this pack's earlier "proposal" status is
superseded for that scope only.

Measurement: [`g1-measure-fomc-20261011T135620Z.json`](g1-measure-fomc-20261011T135620Z.json)
(read-only, SHA-256 `5da289291495adf5d5f702f6be745b8030d98c6e9f8e84e92690be7cdccdb6f9`). 56 cycles
30 s apart; each cycle one Polymarket `POST /books` (Yes and No books of all three mapped markets)
and one Kalshi `KXFEDDECISION-26OCT-H0` order book. B11 budget: 112 requests here plus 6 in an
earlier run that stopped itself after three failed cycles on the venue-blocking campus network
([`g1-measure-fomc-20261011T135311Z.json`](g1-measure-fomc-20261011T135311Z.json)) and 2 single
reachability checks = 120. Odds API: 0 calls.

| Metric | Polymarket | Kalshi |
| --- | --- | --- |
| HTTP 200 / requests | 51 / 56 | 51 / 56 |
| Failures | 5 (`dns_failure` ×2, `connection_timeout` ×3) | the same 5 cycles |
| Latency p50 / p95 / max (ms) | 322 / 424 / 825 | 837 / 1184 / 3158 |
| Successful-poll gap p50 / p95 / max (s) | 31.18 / 67.37 / 98.33 | 31.18 / 67.14 / 97.28 |
| Empty-book responses / incomplete markets | 0 / 0 | 0 / 0 |
| Rate-limit headers | `not_offered` | `not_offered` |
| Provider timestamp | per book; age at receipt p50 2.9 s, p95 24.5 s | `not_offered` |
| Order-book content changes | 33–50 of 50 intervals per token (changes at most polls) | hold book: 9 changes in 51 polls, median 156 s apart |

All five failures hit both venues in the same cycles with DNS/connect errors; the operator's mobile
hotspot dropped briefly during the run. They are local-network, not provider, failures, and they are
why the p95 gap is about two cadences. Changes faster than the 30 s cadence are not observable.

Derived policy (rule approved at G2; values computed by `--derive-policy`, formulas in the file):
[`config/wave2/live-policy-v1.json`](../../config/wave2/live-policy-v1.json), `threshold_ref`
`wave2-live-policy-v1@b08569f62242`.

| Value | Result | Derivation |
| --- | --- | --- |
| Poll cadence | 30 s | measured interval (B11) |
| Freshness | 70 s | ceil5(max p95 gap 67.37 + max p95 latency 1.18) |
| Alignment | 15 s | floor(min p50 gap 31.18 / 2): same-cycle quotes are seconds apart, adjacent cycles ~31 s |
| Health deadline | 140 s | ceil5(2 × 67.37 + 1.18): two consecutive missed polls |
| Detector threshold | 0.05 | provisional screening reference (B7 pending); not calibrated |

No quota or rate-limit fact is claimed: neither venue offered limit headers and no 429 occurred.
