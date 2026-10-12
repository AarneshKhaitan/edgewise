# G2/B2 live derivation and detection blocker

Status: **not implemented or enabled**. This record prevents an unsupported policy or mapping from
being mistaken for an accepted live path.

## Evidence available

The explicit bounded probe is recorded in [`g1-probe-report.json`](g1-probe-report.json). It used a
five-attempt ceiling and consumed three attempts: one public discovery request each to Polymarket
and Kalshi, and one current-odds request to The Odds API. All three failed before receiving HTTP
responses. Consequently, the probe measured no response schema, provider timestamp, order book,
rate-limit header, Odds API credit cost, event overlap, settlement wording, or update interval.
The Odds API cost is **unknown**, not zero.

## Required evidence still absent

- Successful, bounded real response bodies and quota headers from the selected providers.
- Actual provider terms/access review and B1 venue/failure-domain decision.
- Measured B11 session start/drain/seal operating procedure.
- Measured B13 request cost, per-provider cadence, retry plan and session ceiling.
- At least two event/outcome pairs whose event scope and settlement conditions are manually shown
  to be comparable, with a reviewed mapping manifest.
- A B2/G2 policy version with freshness, alignment, eligibility, health, ordering and late-data
  values calculated from those measurements and formally approved.

## Safe implementation boundary

The local `live` ingest mode captures bounded raw HTTP attempts only. It does not parse retained
live payloads into snapshots, create a live derivation, or invoke the detector. The existing
synthetic/replay path remains available and is not evidence of live comparability. No threshold,
cadence, mapping, health interval or policy version is inferred from fixture values or from the
failed probe.

Resume this scope only after the transport path can reach the providers and the missing evidence
and controlled approvals are recorded. Then implement the measured policy and mapping, add service-
backed live derivation/detector/API tests, and retain the real session's raw and decision evidence
without publishing provider payloads or credentials.
