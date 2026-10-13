# EDGEWISE — Implementation and Build Plan

**v0.16** — PR-01 submission\
Owner: Khaitan Aarnesh, Lead Developer\
7 October 2026\
Baseline: **UCM v1.8** · **SRS v1.8** · **QP v0.10**

Fifteenth revision, against a review that supplied replacement contracts rather than findings. Six areas corrected, one of them a soundness bug in the live detection path, plus a provider constraint that is the most consequential practical fact in this document and was not among the six.

| # | Correction | Closed in |
| --- | --- | --- |
| 1 | **Coverage was gated on reference-label status.** A supported attribution counts toward coverage whether or not anyone can label it | §15 |
| 2 | **Raw and derived needed separate identities and freeze boundaries.** Unchanged raw odds can yield a different normalised probability; and a sealed session must still admit later versioned derivation | §09, §10 |
| 3 | **Detection read the latest projection for a backlogged update**, which can erase a discrepancy that genuinely occurred. The detector now owns durable processing state | §03, §13 |
| 4 | **Append-only is not frozen.** Evidence snapshots are sealed before inference, bound before paid inference, and bound by constraint rather than by convention | §08, §14 |
| 5 | **Authorization needs a resolved profile by G4**, not week 10 | §16, §19 |
| 6 | **The schedule contradicted the submitted Gantt** and the decision register was missing | §18, §19, §27 |

**Finding 3 is the most consequential.** v0.15's monotone merge prevents the projection *regressing*, but it cannot recover an *intermediate* state. If A reaches 0.70 against B at 0.50 while detection is behind, and both settle to 0.50 before the backlog clears, the redelivered observation is compared against today's pair and the discrepancy disappears from history. Monotonicity was the wrong tool: the detector needs its own recorded processing order, not a better cache.

**Finding 2A I had not seen at all.** Path 16 forbids inserting `quote_confirmations` into a sealed session — but mapping-dependent confirmations are produced during *derivation*, which happens after sealing. The raw-first workflow conflicted with its own write guard.

Three technical errors inside v0.15's own fixes are also corrected: `provider_ts NULLS LAST` is an `ORDER BY` clause and not a comparator, so it cannot appear inside a row `>` comparison; per-outcome conditional publication permits mixed snapshot membership, which de-vig forbids; and a readiness rule requiring every configured `(venue, outcome)` to report would let one dead venue block the surviving two, breaking the G4 fault-injection acceptance outright.

Previously closed and still in force: the QP M4 accuracy alignment, the lease race specified by its admissible outcomes, the per-case snapshot binding, the result-insert fence, the job/result state split, evidence availability time, session-failure semantics, the GC boundary with lease recovery, and the restored full-scope plan.

| # | Gap | Closed in |
| --- | --- | --- |
| 1 | **Accuracy contradicted QP M4**: v0.14 excluded model abstentions and failures from accuracy, which M4 explicitly counts as **incorrect** | §15 |
| 2 | The lease-race test asserted an **impossible invariant** — an unchanged result count in both serialisations | §07, §08 |
| 3 | &ldquo;Replay reuses the stored snapshot&rdquo; had **no binding in the schema** saying *which* snapshot | §10, §14 |
| 4 | Cache rebuild had no rule for **concurrent ingestion** writing newer projections mid-rebuild | §03 |
| 5 | The **B11 boundary** for G3a and G1b-syn was implied by gate order rather than stated | §18 |

**Finding 1 is the one that matters.** The baseline is explicit — *&ldquo;Divide correct predictions by all evaluated cases with scorable reference labels; model abstentions and failures count as incorrect. Exclude ambiguous reference labels only from accuracy&rdquo;* (QP M4). v0.14 excluded abstentions, failures, deferrals and in-flight jobs from accuracy entirely, which would have let the headline number improve by abstaining on hard cases. M4's distinction is the correct one and v0.14 lost it: **exclude ambiguity in the reference; never exclude abstention by the model.**

**Finding 2 is a test that could not have passed** — recorded as a lesson about specifying concurrency by its admissible outcome set rather than by an invariant that merely sounds strong.

The five v0.14 closures and the two v0.13 changes remain in force. Previously closed: the result-insert fence with its fencing token, the job/result state split, evidence availability time, cache readiness, session-failure semantics, the GC boundary with lease recovery, and the restored full-scope plan.

| # | Gap | Closed in |
| --- | --- | --- |
| 1 | A recovered or `aborted` run could still receive **late result inserts**: the guard covered `UPDATE` and `DELETE`, not `INSERT` | §07, §08 paths 27–28, §11 |
| 2 | `pending` was listed as a **terminal** explanation state, conflating job lifecycle with result classification | §14, §15 |
| 3 | `retrieve(as_of)` filtered on publication time, so an item **first observed after** the cutoff could leak into replay | §14 |
| 4 | Redis cache rebuild was specified **only at session start**, not for mid-session loss | §03, §13 |
| 5 | `collection_sessions.failed` was drawn but its transitions and replay eligibility were **never defined** | §02 |

**Finding 1 is the fifth instance of one shape** — a rule applied to N cases and not the N+1th, here `INSERT` against `UPDATE`/`DELETE`. So the table-coverage meta-test now demands a declared disposition **per operation**, not per relation (§23). That is the fix that matters; the trigger is just this instance of it.

§26 is the completeness check: every use case with an owner, an implementing section, an acceptance test family and a gate.

The two v0.13 changes this builds on remain in force.

**The lifecycle closure.** v0.12 said every run entering `running` has a finalized manifest and that failures after that point become `failed` or `partial` — then also listed abandoned `running` rows as GC-eligible, while the delete guard covered terminal runs only. A started experiment with frozen inputs and possibly committed work could be deleted. Fixed in §07, with the recovery rule that makes retention actually work, and the `aborted` entry precondition the meta-test was not checking.

**The scope correction.** Twelve rounds of review have all pushed on database integrity, and the document became a specification for that with a gate table attached. **A six-person team cannot build from it.** This revision keeps the integrity work — it is hard-won and correct — and restores the rest: process topology, module layout, the API surface, the detection and explanation algorithms, frontend routes, configuration, local development, and a week-by-week plan per person.

---

# Part I — What we are building

## 01 The system, and the slice

EDGEWISE ingests live odds from independent public venues, detects statistically screened cross-venue price discrepancies, attributes each to **information-driven**, **liquidity-driven** or **stale-pricing** with an evidence trail, and evaluates those attributions against a frozen held-out reference set. Research-only: no trades, no wagers, no personalised recommendations (BR-01).

**The Week 8 slice** is one continuous path, not breadth: three venues ingesting live within a collection session → a real discrepancy flagged with full provenance → an evidence-backed attribution or an honest `unresolved` → visible and inspectable on the dashboard → Clerk-gated → and one provider fault-injected live with the surviving venues still detecting. §20 is the acceptance checklist.

## 02 Operating model

EDGEWISE runs in **scheduled collection sessions**, not continuously. Start the workers for a planned window, ingest while active, persist with provenance, close and seal.

```
planned ──→ active ──→ closing ──→ draining ──→ sealed
               │           │            │        drain_outcome ∈ { complete, incomplete }
               └───────────┴────────────┴──→ failed
                                             terminal · never sealed · never run input
```

| State | Meaning |
| --- | --- |
| `active` | Polling; attempts and responses accepted |
| `closing` | Polling stopped; no new captures accepted |
| `draining` | Raw capture/outbox work for accepted responses settles; when live derivation and detection are enabled, they can still create discrepancies and notification jobs. Raw-only early sessions do not wait for an unbuilt detector. |
| `sealed` | No further raw capture can enter. The raw input set is frozen; a new versioned derivation may still be built from it. `drain_outcome` records whether enabled work finished. |
| `failed` | **Raw capture integrity could not be established** — for example required payload bytes are unretrievable. Terminal. A failed derivation does not retroactively invalidate intact raw capture. |

Transitions are one-way, trigger-enforced. Between sessions every venue's health reads `unknown` — not `down`, not stale `up`.

**`failed` versus an incomplete drain.** A drain that cannot finish is not a corrupt raw session: the captures already accepted are complete *as accepted*, and drain completion affects enabled downstream work. So `closing`/`draining` reach `sealed` when raw capture integrity is established, carrying `drain_outcome ∈ complete | incomplete`; the manifest of any run using the session records that value as provenance. A derivation that cannot finish remains failed/incomplete in its own state and cannot be pinned as a completed run input; another derivation version may be built from the same sealed raw session.

`failed` is reserved for a session whose **raw capture integrity cannot be established**, and it is terminal: `sealed` is unreachable from it, so by the composite FK on `(id, is_sealed)` a failed session **can never be run input**. Its available captures stay readable and immutable for diagnosis. There is no promotion path, because a state that could leave `failed` would break the one-way guarantee the rest of this plan rests on.

**Three clocks, not one.** Delivery latency runs from discrepancy commit (PERF-10, 5 s to first accepted handoff; jobs dispatch immediately, including during `draining`). The retry window runs from notification-job creation (QP-N1, 15 min, never reset). The shutdown flush runs from drain completion, bounded, after which non-terminal jobs are `expired_at_shutdown`. A throttled or `Retry-After` handoff is reported as `throttled`, never as "target met".

**Market data and external evidence are perishable.** You cannot collect September's prices in November, nor assume historical news can later be recovered with trustworthy availability timestamps. Detection can replay stored captures; explanation can replay only retained, time-qualified evidence snapshots. Raw collection therefore starts as early as storage allows, and G1/G2 establishes the evidence-archive source and availability rule.

---

# Part II — Architecture

## 03 Process topology

Six processes, not one. **Ingestion loops must not run as FastAPI background tasks** — they die with the web process and, worse, duplicate with every web replica, doubling provider quota consumption and double-counting captures.

| Process | Entrypoint | Responsibility |
| --- | --- | --- |
| `api` | `app.workers.api` | Request/response only. No loops, no polling. |
| `ingest` | `app.workers.ingest` | Per-provider poll loops at their own cadences; session lifecycle; seal |
| `dispatch` | `app.workers.dispatch` | Outbox → Redis streams; leased so two dispatchers cannot double-publish |
| `detect` | `app.workers.detect` | Consumes accepted captures; writes discrepancies + outbox rows |
| `explain` | `app.workers.explain` | Consumes episode-open events; bounded LLM concurrency; budget guard |
| `notify` | `app.workers.notify` | Consumes notification jobs; per-recipient retry; session-aware drain |

**Independent streams per work type**, so a backed-up explanation queue cannot delay a notification handoff and break PERF-10.

```
providers ──→ ingest ──→ Postgres (authoritative) ──→ outbox_events
                                                          │
                                                     dispatch
                                                          │
                                   detect ◀── observations stream
                                     │
                                     └──→ Postgres detector checkpoint + current references
                                     │
                                     ├──→ explanation stream ──→ explain ──→ Evidence API
                                     │                                   └──→ Claude API
                                     └──→ notification stream ─→ notify ──→ email provider

              api ──→ Postgres ──→ React dashboard         Clerk ◀── browser (hosted UI)
```

**Detector state is authoritative in Postgres.** The detector advances its own comparison references with each consumed whole-market snapshot, in the same transaction as its input identity, decision, episode effect and checkpoint (§13). It reads the comparison set as of that step. Ingestion does not advance detector state. Redis Streams transports work; a Redis latest-quote projection is optional read acceleration and is not a precondition for detection. Start with the bounded Postgres read and add the projection only if the G3b/G5a measurement warrants it.

**Optional projection recovery.** If the optimization is added, Redis holds a complete outcome set per market as an immutable value behind an atomically swapped pointer, namespaced by derivation version. The detector uses it only when its recorded checkpoint proves the projection is at the required step; otherwise it reads authoritative Postgres state. On loss or staleness, rebuild from the detector checkpoint and intervening recorded inputs. No message is acknowledged as processed without its Postgres state transition; no missing cache entry is reported as a completed "no discrepancy" decision.

**Rebuild and live projection updates are merged monotonically.** Both publishers use the same conditional write on the non-null ordering key in §09; this prevents a delayed rebuild from regressing a newer optional projection. It does not replace the detector's historical processing order:

```
publish(venue, market, snapshot):              -- WHOLE SNAPSHOT, atomically
    replace the current snapshot for (venue, market) ONLY IF
        snapshot.order_key > current.order_key           -- the key from §09
```

**Publication is per snapshot, never per outcome.** v0.15's `publish(venue, outcome, entry)` permitted mixed membership — outcome A from one snapshot beside outcome B from another — and de-vig is only valid over a complete, coherent outcome set. Monotone conditional replacement of the whole snapshot gives convergence without that hazard.

**Readiness is per venue, with an explicit unavailable state.** A missing or down venue does not block a surviving comparable pair. Eligibility uses the detector's recorded current references and each venue's freshness/health policy; an unavailable venue is absent from that comparison set. If Postgres detector state itself is unavailable, the message remains unacknowledged and processing resumes from the last committed checkpoint. `cache_unavailable` is operational telemetry for the optional projection, not an insufficient-comparison result when authoritative references remain readable. Monotonicity of a projection is necessary for the optimization but insufficient for temporal correctness — see §13.

## 04 Repository layout

The four top-level folders are what the lab manual requires. The repository is currently flat, which is a cheap mark to lose.

```
edgewise/
├── minutes/                     → "Meeting minutes"
├── backlog/                     → "Sprint backlogs"   (root Backlog.rtf is still empty)
├── docs/                        → "System documentation"
│   ├── design/  this plan, ERD, ADRs
│   ├── quality/ QP, decision register, review minutes
│   └── releases/
└── src/
    ├── backend/
    │   ├── app/
    │   │   ├── core/      config, clock, structured logging, lock helpers, privilege
    │   │   ├── models/    SQLAlchemy models  +  alembic/versions/
    │   │   ├── ingest/    adapter protocol, polymarket.py, kalshi.py, sportsbook.py,
    │   │   │              normalise.py (mapping + de-vig), session.py (lifecycle, seal)
    │   │   ├── detect/    rule.py (pure fn over arrays), episode.py, calibration.py
    │   │   ├── explain/   graph.py, retrieve.py, registry.py, validate.py, budget.py
    │   │   ├── evaluate/  runner.py, manifest.py, metrics.py, clv.py
    │   │   ├── notify/    fanout.py, dispatch.py, dedupe.py
    │   │   ├── outbox/    publish.py, dispatcher.py, consume.py
    │   │   ├── api/       routers/, deps.py (Clerk), authz.py
    │   │   └── workers/   api.py ingest.py dispatch.py detect.py explain.py notify.py
    │   └── tests/         unit/, integration/, invariants/, meta/
    └── frontend/          Vite app
```

## 05 Stack

| Layer | Choice | Status |
| --- | --- | --- |
| Runtime | **Python 3.11**, pinned to 3.11.0 in `.python-version` | **Baselined under B3** (9 Oct 2026), superseding the 3.12 proposal: nothing in the stack needs 3.12, and 3.11 is the installed toolchain. `requires-python = ">=3.11"`; Ruff `target-version = "py311"` rejects 3.12-only syntax |
| API · data access | FastAPI 0.141 · SQLAlchemy 2.0 + psycopg 3 (async) | Pinned; nothing written. **Pin held through G3a** — see below |
| Database | PostgreSQL 16, **unpartitioned** | Proposed |
| Migrations | Alembic | **Installed and locked** |
| LLM client | `anthropic` (official SDK) | **Installed and locked** under the `explain` extra; no call site until Phase 9 |
| Queue · optional detector projection | Redis Streams 7; projection added only after a measured need | Proposed |
| Graph | LangGraph — deterministic pipeline, model calls via the SDK | **Installed and locked** under the `explain` extra |
| Bulk analytics | Polars — **optional** replay acceleration, behind parity tests (§13) | **Installed and locked** under the `evaluate` extra |
| Auth | Clerk + PyJWT/JWKS | Env keys present; nothing written |
| Frontend | React 19 + Vite + TypeScript + TanStack Query | Proposed |
| Email | provider TBD | **Open — D5** |
| CI | **Interim: `scripts/check` with a `pre-push` hook.** GitLab CI + uv when a runner exists | **Baselined under B3** — the project has no registered runner, so `.gitlab-ci.yml` is deferred and the gate is a committed script whose output is attached to each MR, labelled a local run and never called a pipeline |
| Tests | pytest · pytest-asyncio · respx · time-machine · Ruff · Vitest · **happy-dom** · Playwright | Installed and locked; Playwright not yet used. happy-dom replaces jsdom (B14) |

**The FastAPI pin is held deliberately, not by neglect.** 0.142.2 is the current release; the lockfile pins 0.141. Nothing in G3a or G3b touches FastAPI — the integrity layer is schema, triggers and privilege — so bumping now buys nothing and moves a variable during the only period where the foundations must be stable. The pin is reviewed at **G4**, with a compatibility run of T01/T07/T09 before it changes, and the decision recorded either way. A maintenance item, not a defect.

Neither native partitioning nor Timescale: both force the partition key into every unique constraint, conflicting with the single-column observation identity in §09. `time-machine` is how BR-07's temporal cutoff gets tested at all. **CI uses fixtures only — no live providers, no paid model calls.**

The `origin/backend` branch contains, under `src/backend/`: `pyproject.toml`, `requirements.lock`, `.env.example`. No application code, migrations, CI, Compose file, tests or frontend. The FastAPI pin there is exactly **0.141.1**.

### The provider quota constraint

This is the most consequential practical fact in this document, and it is arithmetic rather than opinion. The candidate aggregator's free tier allows **500 credits per month**. The live odds endpoint charges by market and region requested, so the figures below are the optimistic **one-market, one-region, one-credit-per-call** case, not a guaranteed session allowance. G1 records the exact endpoint mix and observed credit-use response headers.

```
500 credits / month
  at 60 s polling, 1 credit per request  →  500 minutes  ≈  8.3 active hours / month
  at the  2 s cycle this plan assumes    →  ~17 minutes / month
```

For example, three markets across two regions consume approximately six credits per poll and cut the optimistic 60-second allowance to roughly **83 minutes per month**. **Scheduled operation alone does not settle quota feasibility.** Polymarket and Kalshi expose public endpoints without this credit model, but their actual rate limits and comparable-event supply are still G1 measurements. The aggregator-based third venue cannot be assumed to sustain the same cadence on its free tier.

Four dispositions, to be decided at **G1** with the measured credit cost per request in hand:

| Option | Consequence |
| --- | --- |
| Paid tier | Needs a data line in a $75 budget that currently has none ($60 LLM, $15 embeddings) |
| Third venue polled far slower | Alignment and comparability degrade; the freshness gate already excludes non-comparable quotes, so it self-limits rather than corrupting — but three-venue *simultaneity* is reduced |
| A different third venue without a credit model | Preferred if one exists with event overlap; this is a G1 search task, not a fallback |
| Two venues at detection cadence | **Contradicts the ≥ 3 venue commitment** in PERF-02 and SCAL-01 — a change request, not a quiet descope |

Raised as **B13** in §25. The honest position for PR-01: the ≥3-venue target is **unverified**, with a quantified reason and a decision point, rather than assumed because it appears in the proposal.

### Provider shortlist — to prove at G1

This table has been in the published artifact since v0.13 but **never reached the markdown**: that revision's patch used an unasserted string replacement and the insertion silently did nothing. Restored here, which is why every patch since has asserted its anchor.

| Candidate | Why | To prove |
| --- | --- | --- |
| **Polymarket** | Binary prediction contracts and public market endpoints without this aggregator credit model | Rate limits, auth, bid/ask/depth, fees/price semantics, closing quotes, retention, ToS |
| **Kalshi** | Binary prediction contracts and public market endpoints without this aggregator credit model | Same, plus **event overlap and settlement equivalence with Polymarket** |
| **Sportsbook via aggregator** | Different market structure makes BR-02's categories far more separable | **The 500-credit arithmetic above**, and whether the aggregator counts as one provider domain or three |

## 06 Configuration and local development

```ini
# existing in .env.example
EDGEWISE_ENVIRONMENT  EDGEWISE_DATABASE_URL  EDGEWISE_AUTH_MODE
EDGEWISE_CLERK_ISSUER  EDGEWISE_CLERK_AUTHORIZED_PARTIES  EDGEWISE_PRIVILEGED_USER_IDS
EDGEWISE_CORS_ORIGINS  EDGEWISE_DEMO_FEEDS  EDGEWISE_FEED_CONFIG_PATH
EDGEWISE_POLL_SECONDS  EDGEWISE_LLM_URL  EDGEWISE_LLM_API_KEY  EDGEWISE_LLM_MODEL
EDGEWISE_LLM_DAILY_CALLS  EDGEWISE_EMAIL_URL  EDGEWISE_EMAIL_API_KEY  POSTGRES_PASSWORD

# to add
EDGEWISE_REDIS_URL              EDGEWISE_BLOB_URI
EDGEWISE_LLM_EFFORT             high | medium | xhigh      (§14)
EDGEWISE_LLM_MAX_TOKENS         sized for thinking + reply
EDGEWISE_ESCALATION_BAND        confidence interval triggering adjudication
EDGEWISE_BUDGET_CENTS_TOTAL     hard spend cap, server-enforced
EDGEWISE_BACKTEST_CONCURRENCY   per-account and global
EDGEWISE_DERIVATION_VERSION     mapping + transform version in force
EDGEWISE_IDENTITY_VERSION       digest formula version (§09)
EDGEWISE_SESSION_LEASE_SECONDS  run/worker lease, drives §07 recovery
```

Per-provider cadence, freshness and comparability rules live in the file at `EDGEWISE_FEED_CONFIG_PATH`, versioned in the repo, because B2 sets them from measurement rather than code.

**Amended by B14.** `.env.example` lists **every** variable above, grouped by the phase that first reads it, with `Settings` configured `extra="ignore"` so an unread key is inert. The two credentials are named but must stay empty until D5 settles the provider-side spend cap. The rule that an unused setting claims something reads it still governs `core/config.py`, where a `Settings` field is added only by the phase that reads it.

```yaml
# docker-compose.yml — services only; the app runs on the host for fast reload
postgres:16   5432   POSTGRES_PASSWORD
redis:7       6379   appendonly yes          # persistence configured, not assumed
```

`make db.up` · `make migrate` · `make seed` (fixture session + captures) · `make api` · `make ingest` · `make test` · `make test.invariants`.

**Wave 2 local worker modes.** `EDGEWISE_INGEST_MODE` and `EDGEWISE_DETECT_MODE` default to
`disabled`. In development only, `synthetic` runs one fixture-only capture/derivation or detector
batch; ingest reads `EDGEWISE_SYNTHETIC_PLAN` and detect reads
`EDGEWISE_DETECT_DERIVATION_ID`. This path has no HTTP transport. No `live` mode is implemented;
G1/B1/B11/B13 and credentials do not become effective merely by setting an environment variable.

---

# Part III — Data model and integrity

## 07 The run lifecycle — closed

```
queued ──→ aborted                    non-terminal · no results · GC-eligible
   │
   └──→ running ──→ completed  ┐
                 ──→ partial   ├─ terminal · frozen · never GC-eligible
                 ──→ failed    ┘

entry precondition, running:   manifest.is_final
entry precondition, terminal:  manifest.is_final        (inherited, asserted anyway)
entry precondition, aborted:   OLD.state = 'queued' AND no result rows exist
GC eligibility:                queued · aborted   ONLY
```

**Three corrections in this revision.**

**A `running` row is never GC-eligible.** v0.12 listed abandoned `running` rows as collectable while the delete guard covered only terminal states — so a started experiment with a finalized manifest and possibly committed per-case results could be deleted. Cleanup is now restricted to unstarted `queued` requests and `aborted` ones.

**Retention needs a recovery rule, or `running` rows accumulate forever.** The run holds a **lease** (`EDGEWISE_SESSION_LEASE_SECONDS`), renewed by the worker executing it. On worker start, any `running` row whose lease has expired is **recovered, not deleted**: to `partial` if any committed per-case result exists, otherwise to `failed`. Either way it freezes and is retained, which is what §21's UC3 acceptance requires and what EVAL-02 needs in order to keep attempted-case counts and failure reasons visible.

**`aborted` needs its entry precondition enforced and tested.** The lifecycle diagram promised it was reachable only from `queued`, but the meta-test checked entry predicates for *terminal* states only — and `aborted` is the one non-terminal state that confers a deletion right. If `running` could reach `aborted`, a started run would become deletable, which is precisely the hole above by another route. The meta-test now covers **every state with a declared predicate**, and a state cannot be declared GC-eligible without one.

**Recovery must fence the worker it recovered from, or the freeze is cosmetic.** v0.13 guarded `UPDATE` and `DELETE` of committed result rows and said nothing about `INSERT`, so a stale worker — the one whose lease had just expired — could append results to a run already recovered to `failed`, or to an `aborted` run whose entry precondition had just asserted it had none. The lease therefore carries a **monotonic epoch**:

```
backtest_runs.lease_epoch bigint NOT NULL DEFAULT 0
    incremented on every lease grant AND on every recovery

INSERT into backtest_results requires, in one trigger, under FOR SHARE on the run:
    run.state       = 'running'
    run.lease_epoch = NEW.lease_epoch         -- the writer's fencing token
```

Recovery increments the epoch, so the old worker's next insert fails on a stale token even if it still believes it holds the lease; and no state other than `running` accepts results at all, which makes `aborted`'s no-results rule enforced **continuously** rather than only at the moment of transition.

**What revokes write authority is the recovery transaction, not the expiry.** This was ambiguous in v0.14, and the distinction decides what the test may assert. Expiry makes a run **eligible for recovery**; the epoch bump inside the recovery transaction is what revokes authority. The alternative — rejecting writes once a wall-clock lease has elapsed — would make correctness depend on clock skew between worker and database, a worse trade for no gain.

So the invariant is **not** &ldquo;no writes after expiry&rdquo; but **&ldquo;no write succeeds after recovery commits&rdquo;** — and that is sufficient, because recovery is the thing that freezes the row. A result committed by a worker whose lease had expired but which had not yet been recovered is **legitimate**: the run was still `running` at that instant and the work really was done.

**The freeze is graduated.** `manifest_id` becomes immutable at `running` — otherwise it could be repointed mid-run and no terminal check would fire. The rest of the row, and the committed result rows, freeze at the terminal transition.

## 08 Invariant A — provenance cannot change

> Source sessions, derivations, case scope and method versions are fixed before a run processes anything; an individual case's evidence is fixed before its first inference; everything a terminal run reported is frozen; and nothing that has started can be deleted.

v0.15's version of this sentence over-claimed: it said a run's *input set* is fixed at `running`, but a case's evidence does not exist until that case is retrieved. Declaring it already frozen was a promise the model could not keep. The invariant is **graduated in three stages**, which is what the paths below actually enforce.

| # | Mutation path | Guard |
| --- | --- | --- |
| 1 | Un-seal a referenced session | composite FK on `(session_id, is_sealed)` |
| 2 | Delete a referenced session | FK RESTRICT |
| 3 | Insert or delete membership after finalization | **lock** |
| 4 | `UPDATE` a membership row — repoint at another session | **lock** |
| 5 | Insert membership concurrently with finalization | **lock** |
| 6 | Edit a final manifest | trigger |
| 7 | Delete a final manifest | FK RESTRICT + trigger |
| 8 | Transition a run to `running` with a draft manifest | **lock** on the manifest, asserting `is_final` |
| 8b | Transition a run to any terminal state with a draft manifest | same trigger, asserted independently |
| 8c | `UPDATE manifest_id` once the run is `running` or beyond | trigger |
| 9 | Add snapshots after derivation is `complete` | composite FK + **lock** |
| 10 | Add quotes to a completed snapshot | **lock** |
| 11 | Edit or delete raw captures of a sealed session; edit or delete completed derived snapshots or quotes | trigger, checked against the respective raw-session or derivation state |
| 12 | Edit or delete `poll_responses` of a sealed session | trigger |
| 13 | Insert `poll_responses` into a sealed session | **lock** |
| 14 | Edit or delete `poll_attempts` of a sealed session | trigger |
| 15 | Insert `poll_attempts` into a sealed session | **lock** |
| 16 | Insert a mapping-dependent `quote_confirmation` unless its derivation is `building`, including after its raw session has sealed | **lock** on derivation + trigger |
| 17 | Edit or delete `quote_confirmations` | trigger (append-only) |
| 18 | A confirmation referencing a response from another session | composite FKs sharing `session_id` |
| 19 | A confirmation whose response does not cover its quote's market and outcome | **lock** on derivation + trigger |
| 20 | Repoint a `payload_ref` | trigger; content-addressed store |
| 21 | Delete payload bytes | privilege |
| 22 | `TRUNCATE` any relation | privilege |
| 23 | `UPDATE` a terminal run row | trigger |
| **24** | **`DELETE` a run row in any state other than `queued` or `aborted`** | **trigger + privilege** — widened this revision |
| 25 | `UPDATE` or `DELETE` committed result rows of a terminal run | trigger |
| 27 | `INSERT` a per-case **result or input-binding** row for a run that is not `running` — terminal, `aborted` or `queued` | **lock** on the run + trigger |
| 28 | `INSERT` a per-case result or input-binding row with a stale `lease_epoch` — a fenced worker writing after recovery | **lock** on the run + trigger |
| 29 | `UPDATE` or `DELETE` a `run_case_inputs` or `evidence_snapshot_items` row; edit snapshot content or delete a snapshot; reverse its `building → sealed` transition | **trigger**: bindings/items append-only, snapshot content immutable, only the one-way state transition allowed; FK RESTRICT |
| **30** | **`INSERT` an evidence item into a `sealed` snapshot** | **lock** on the snapshot + trigger — *new this revision* |
| **31** | **Un-seal a snapshot that a binding references** | composite FK on `(id, is_sealed)` — *new this revision* |
| **32** | **`INSERT` a result row with no matching `(run_id, case_id)` binding** | composite FK — *new this revision* |
| **33** | **Write a snapshot or derived quote into a `complete` derivation** | **lock** on the derivation + trigger — *new this revision* |
| **26** | **Reach `aborted` from any state but `queued`, or with result rows present** | **trigger** — new this revision |

The numbered inventory covers the stated guards; the operation registry and collected tests determine the actual required case count, including compound rows. **Corrections are new runs or derivation versions, never edits to completed results.**

**G3b acceptance:** a rejection test for each guarded operation; a concurrent test for **every path whose guard is a lock** — 3, 4, 5, 8, 8b, 9, 10, 13, 15, 16, 19, 27, 28, 30, 33 — asserting the allowed serial outcomes and the invariant in each. An insert that commits before finalization may be followed by a successful finalization; if finalization commits first, the insert fails. Transition tests for `running`, `completed`, `partial`, `failed` and `aborted`; the lease-recovery test; and the three meta-tests keep those lists honest as the schema grows.

**The stale-worker race test asserts two valid serialisations, not one invariant.** v0.14 required &ldquo;the recovered state and the result count unchanged whichever order the two transactions commit&rdquo;, which is neither achievable nor desirable. `FOR SHARE` makes the two transactions serialize; it does not make their outcomes identical.

| Order | Insert | Final state | Result count |
| --- | --- | --- | --- |
| Insert acquires the run lock first | **succeeds** — the run was `running`, the epoch current | `partial` | 1 |
| Recovery commits first | **fails** on the stale epoch | `failed` | 0 |

The test asserts the outcome is **one of exactly these two**, and separately that the invariant actually at stake holds in both: the run ends **terminal and frozen**, and **no insert succeeds after the recovery transaction commits**. A third interleaving — an insert landing on an already-terminal run — is path 27 and must be rejected.

## 09 Invariant B — identity

Identity v1 is retained unchanged for historical reproducibility:

```text
identity_version = 1
preimage = utf8( 'v1' ⟂ venue ⟂ market ⟂ outcome ⟂ ts ⟂ quote_digest_v1 )
  ⟂            = U+001F, which cannot occur in any encoded field
  venue        = decimal integer, no sign, no padding
  outcome      = decimal integer, no sign, no padding
  market       = RFC 3986 percent-encoding, UPPERCASE hex, encoding every octet
                 outside unreserved A–Z a–z 0–9 - . _ ~
  ts           = RFC 3339 UTC, 'Z', exactly 6 fractional digits, or '' if absent
  quote_digest_v1 = sha256 over utf8( bid ⟂ ask ⟂ last ⟂ volume ⟂ depth ),
                 each CANONICAL DECIMAL, or '' if absent
```

Wave 2 uses Identity v2 because v1 omitted `decimal_odds` and quote interpretation; a decimal-only
quote without provider time could change value without changing identity, and `decimal_odds` is not
semantically interchangeable with `last`. No v1 row is rewritten.

```text
identity_version = 2
quote_digest_v2 = sha256 over utf8( price_format ⟂ decimal_odds ⟂ bid ⟂ ask ⟂ last ⟂ volume ⟂ depth )
  price_format = exact controlled enum value
  numeric fields = CANONICAL DECIMAL; absent fields = ''
preimage = utf8( 'v2' ⟂ venue ⟂ market ⟂ outcome ⟂ ts ⟂ quote_digest_v2 )
```

A v2 observation is assigned only when it contains at least one usable price component for its
declared `price_format`; malformed price-less rows are quarantined. Golden v1 and v2 vectors are
separately asserted in CI. Uniqueness remains `UNIQUE (identity_version, observation_identity)`.

CANONICAL DECIMAL: no exponent; no leading '+'; '-' only for negative; at most one
  leading '0' before the point; no trailing fraction zeros; no trailing point;
  zero renders exactly as '0'.    0.6200 → "0.62"   62.0 → "62"   -0.5 → "-0.5"

A canonical decimal is never empty, so `''` is unambiguous as *absent*. **Golden vectors** ship with the spec and are asserted in CI. Uniqueness is `UNIQUE (identity_version, observation_identity)`; a new version never rewrites existing rows and needs a recorded reason, both formulas documented, new vectors and a stated cutover.

**Retry versus re-observation** is distinguished by the *response*, not the quote. A retry reuses the `poll_response_id` and the uniqueness key absorbs it; a new poll appends a `quote_confirmations` row even when the quote is unchanged. `outcome_quotes` and `derived_quotes` remain snapshot-scoped (one row per outcome in that snapshot); the raw content digest may deduplicate stored bytes, but never suppresses a genuine confirmation. Freshness derives from the latest confirmation visible at the detector's recorded checkpoint — separating *"the provider returned nothing"* from *"the provider returned the same value again"* without leaking later observations into replay.

**Ordering** is separate from identity, and v0.15 stated it in a form that cannot be evaluated. `NULLS LAST` is an `ORDER BY` clause, not a comparator: inside a row `>` comparison a NULL yields *unknown*, not *last*. The comparison key is therefore explicitly non-null, with its field order documented:

```
order_key = ( has_provider_ts        boolean  -- false sorts below true
            , provider_ts_or_epoch   timestamptz NOT NULL  -- sentinel when absent
            , received_ts            timestamptz NOT NULL
            , snapshot_id            bigint      NOT NULL )  -- stable tiebreaker
```

An untimestamped quote therefore never displaces a timestamped one, by the first field rather than by a sort directive. `ordering_basis` is stored. If timestamp presence changes mid-feed, **B2's explicit exclusion or reset policy applies** — the implementation never silently switches clocks, and never retains a stale value as fresh.

### Raw identity is not derived identity

The identity above deduplicates a **raw** observation, and v0.15 wrongly used it for the normalised value as well. A de-vigged probability depends on the **complete outcome set**, so an outcome's raw odds can be unchanged while its derived probability moves:

| Snapshot | A decimal | B decimal | de-vigged P(A) |
| --- | --- | --- | --- |
| first | 1.72 | 2.30 | 0.572139303 |
| second | 1.72 | **2.10** | **0.549738220** |

A's raw digest is identical in both; its correct derived value is not. Under v0.15's key the second derivation would have been absorbed as a re-observation of the first. A new transform version creates the same collision even when provider timestamps are present.

**Derived quotes are therefore snapshot-scoped**, keyed `(market_snapshot_id, canonical_outcome_id)`. A `market_snapshot` is itself **derivation-scoped**, with `derivation_id` and a stable reference to its raw `poll_response` and provider-market listing; `UNIQUE (derivation_id, poll_response_id, provider_market_id)` permits a new snapshot for a new derivation of the same raw response while absorbing retries within one derivation. Each snapshot pins the complete outcome set and transform/mapping versions. The raw content digest still deduplicates *payload and raw value storage*; it is not the identity of a normalised observation. At prototype volume one small derived row per outcome per snapshot is cheaper than a cross-snapshot value-deduplication layer, and far easier to reason about — so this plan keeps the rows.

## 10 Relations

```
collection_sessions ─┬─ poll_attempts ── poll_responses ─── raw payload references
                     │   (one per request)  (0..1)           │
                     └─ session_derivations ── market_snapshots ─┬─ outcome_quotes (raw fields)
                            (per version)         │             └─ derived_quotes
                                                  │                PK (snapshot_id, outcome_id)
                                                  └─ quote_confirmations
market_snapshots → poll_responses (raw source); UNIQUE (derivation_id, poll_response_id, provider_market_id)
providers ── venues ── venue_outcome_map ── outcomes ── events
episodes ── discrepancies ── discrepancy_quotes
            discrepancies ── explanation_jobs ── explanation_attempts
                                              └─ explanations ── explanation_evidence ── evidence_items
                                                                 evidence_snapshots ── evidence_snapshot_items
backtest_runs ─┬─ run_input_manifests ── run_input_sessions  (session_id, derivation_id)
               ├─ backtest_results
               └─ run_case_inputs ──→ evidence_snapshots   (immutable per-case binding)
analysis_configs   eval_datasets ── eval_cases
analysts ── notification_prefs ── notification_jobs
outbox_events ── consumer_effects ── outbox_dead_letters
feed_health_state   feed_health_events   audit_log   perf_samples   market_status
```

### Sealing freezes raw material; it does not forbid later derivation

v0.15 had a workflow that conflicted with its own guard. Path 16 forbids inserting `quote_confirmations` into a sealed session — yet **mapping-dependent** confirmations are produced during derivation, which by design happens *after* G2 and therefore after early sessions are sealed. The raw-first strategy, which is the whole reason collection starts before policy sign-off, was blocked by the integrity layer meant to protect it.

The boundary is between **layers**, not between times:

| Layer | Written when | Frozen by |
| --- | --- | --- |
| Raw — attempts, responses, payload references, raw values | At ingestion only | Session seal. Absolute. |
| Derived — snapshots, derived quotes, mapping-dependent confirmations | While **its own derivation** is `building` | That derivation's completion |

So `session_derivations` is **per version**: one row per `(session_id, derivation_version)`, each with its own `building → complete` lifecycle. A **sealed session may gain a new derivation at any time**, which is what makes a de-vig fix or a B2 mapping change survivable rather than a reason to discard a semester of perishable capture. An existing completed derivation is never modified; re-derivation produces a new identifier.

Raw confirmations discoverable directly from a response are still captured at ingestion. Mapping-dependent ones belong to the derivation layer and are not forced into the sealed raw layer. Cross-session and cross-derivation reference checks remain, and the guard still acquires the relevant parent lock — the parent is simply the derivation rather than the session.

**A run pins both**: a sealed source session **and** an exact completed derivation of it.

**Capture granularity.** `poll_attempts` is one row per request *initiated*, with `outcome ∈ ok | timeout | http_error | rate_limited` — a response cannot represent a timeout. `poll_responses` is zero or one per attempt. For each derivation, `market_snapshots` is one per provider-market in a response, carrying the **complete mutually exclusive outcome set**, because de-vig needs it atomically. Re-deriving a sealed response creates a new derivation and new snapshot ids while preserving earlier completed rows.

**MON-01, stated exactly.** Attempt-failure rate = attempts with outcome ≠ `ok` ÷ all attempts. Observation-rejection rate = quotes rejected or quarantined ÷ quotes parsed from accepted responses. Zero attempts in the window means **unavailable with count zero**, never 0% (BR-05).

**Episodes** carry a surrogate id with a partial unique index giving at most one open episode per `(scope, event, outcome)`, an immutability trigger on closed rows, and `CHECK (closed_at IS NULL OR closed_at >= opened_at)`. **Live/replay separation**: `is_live` generated from `run_id IS NULL`; `notification_jobs.is_live` is `NOT NULL CHECK (is_live)` with a composite FK to `(id, is_live)`, so replay can never notify.

## 11 Enforcement mechanisms

| Mechanism | Enforces | Does not |
| --- | --- | --- |
| **Trigger-acquired lock** — the trigger itself takes `FOR SHARE` on the parent | Serializes child writes against a parent state change, regardless of the writer's cooperation | Fire on `TRUNCATE` |
| **Composite FK on a stored generated column** | A referenced row cannot leave the required state; two FKs sharing a column force agreement between parents | Anything about child rows |
| **Trigger** | One-way transitions; terminal immutability; **entry preconditions**; cross-parent consistency a key cannot express | Fire on `TRUNCATE` |
| **Fencing token** — a monotonic epoch on the lease, compared under the parent's lock | Excludes a writer that *lost* its lease but does not know it; makes recovery authoritative over any in-flight worker | Help at all if the epoch is checked outside the lock that reads the state |
| **Privilege** | `TRUNCATE`; relation removal | Nothing, if the role has more rights than it needs |

The lock lives **in the trigger**, not in a convention a writer follows:

```sql
CREATE FUNCTION assert_session_open() RETURNS trigger AS $$
DECLARE s text;
BEGIN
  SELECT state INTO s FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
  IF s IS DISTINCT FROM 'active' THEN
    RAISE EXCEPTION 'session % is %, not active', NEW.session_id, s;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
```

An ordinary `INSERT` carries the guarantee. A shared lock on the same row is effectively free after the first acquisition in a transaction, so a 150-quote derivation batch acquires once. The application role has DML and **no** `TRUNCATE`, `DROP`, or trigger-disable rights (that needs ownership); migrations run as the owning role and leave a record.

**Queue recovery.** Redis Streams is at-least-once; Postgres is authoritative. `consumer_effects` is keyed `(outbox_event_id, consumer, effect_key)` — one event fans out to several consumers, and `notify` produces one effect per recipient. The consumer applies the domain effect and inserts the marker **in one transaction**, so neither can exist without the other; a key conflict means already-applied. On worker start, outbox rows with no matching marker are republished. Redis loss or trim costs a replay, not data.

**Byte policy.** Adapters request **`Accept-Encoding: identity`**, so no content-coding is negotiated and the body as received *is* the body as stored — hash, artifact and reconstruction are the same representation with no HTTP coding ambiguity to specify. Request metadata is redacted *before* persistence and is not part of the reconstructible artifact. Credentials in a response body are an **incident** — quarantine, critical defect per QP §8, rotation — never a silent rewrite.

---

# Part IV — Components

## 12 Ingestion (UC5) — Jun Hoa

Each provider implements one protocol:

```python
class Adapter(Protocol):
    name: str
    cadence_seconds: int                      # per-provider, from B2
    async def fetch(self, client: httpx.AsyncClient) -> RawResponse: ...
    def parse(self, raw: RawResponse) -> list[MarketSnapshotDraft]: ...
```

Per cycle, per provider: use the **provider-specific request plan proven at G1**. Reuse an `AsyncClient`, but account separately for discovery, pagination, bulk quotes and any per-market orderbook/depth requests; neither one call nor a 2-second cadence is assumed for every provider. Record every `poll_attempt`; on response, store the exact received response artifact and `poll_response` row with their integrity hash. Before G2, collection may stop there and seal the raw session. Under an approved derivation version, parse raw responses into version-scoped whole-market snapshots and quotes, then commit their outbox events. Ingestion never advances the detector's comparison state. An optional Redis read projection is updated only from detector-committed state, under §03's checkpoint rule.

**Normalisation** (`normalise.py`) maps venue listings to canonical outcomes via the versioned `venue_outcome_map`, then converts to comparable probability. De-vig for decimal odds, worked:

```
A 1.72  B 2.30      1/1.72 = 0.5814    1/2.30 = 0.4348    sum = 1.0162
                    0.5814 / 1.0162 → p = 0.5721
```

Store the raw odds, the complete outcome set and the transform version — an incomplete outcome set cannot be de-vigged and the comparison is excluded with a reason (VAL-04), never guessed.

## 13 Detection (UC6) — Aarnesh

One pure function over arrays, applied to a single row live and to a frame in batch, with a shared-fixture test proving both paths flag identically.

1. On an accepted whole-market snapshot affecting outcome *O*: load the detector's authoritative references for *O* at its current recorded checkpoint; apply only this snapshot next. The comparison never reads an ingestion-advanced global latest map.
2. **Eligibility gate** — at least two venues whose quotes satisfy the B2 freshness and alignment thresholds; semantic comparability per BR-10; spread within the configured bound. Too few eligible → record **insufficient comparison coverage**, which is not "no discrepancy" (DET-01).
3. **Statistic** — `max − min` of `logit(p)` across eligible venues, with the frozen clipping epsilon; out-of-domain values route to DET-03's error state rather than being clamped to an extreme.
4. **Screen** under the approved versioned policy: while calibration is insufficient, use the pre-registered provisional threshold and label any flag **experimental screening**; once an approved frozen calibration exists, apply its specified procedure and claim only the significance interpretation actually validated (EW-D1/B7/B9). Lab 3 and Week 8 cannot imply a completed calibration.
5. **Episode resolution** — an open episode for *O*? Apply the versioned dedup policy. Otherwise open a new episode. An episode closes after divergence stays below threshold for three consecutive comparable cycles (QP §5.4.1); the next crossing opens a new row.
6. **On episode open only** — commit the discrepancy with DET-05 provenance (compared snapshot, timestamps, statistic, detector method and threshold reference, detection time) and write the explanation and notification outbox events.

### The detector owns its processing state

v0.15 said detection consumes the observations stream, so nothing is lost on a backlog or a cache rebuild. That is true of the *messages* and false of the *comparison*. Detection's comparison set came from the current projection, so a delayed observation was evaluated against the present rather than against its own moment:

```
1.  detection falls behind;  A → 0.70  while  B = 0.50     ← a qualifying discrepancy EXISTS
2.  before the backlog clears, both settle to 0.50
3.  the observation is redelivered, reads the latest pair (0.50, 0.50)
    → no discrepancy recorded.  It never appears in history.
```

This happens in ordinary backlog, not only after an outage, and **no amount of cache correctness fixes it** — running the same pure statistic in live and batch cannot make two different input sequences equivalent. Monotone publication prevents regression; it cannot reconstruct an intermediate state that has already been superseded.

**The replacement contract.** One logical detector consumer per analysis scope advances **whole market snapshots in a durable, recorded processing order**. Each transaction commits, together: the processed input identity, the comparison inputs and the decision, any episode effect, and the advanced checkpoint. Ingestion never advances detector state ahead of the event being evaluated. Replay consumes **the same recorded order** and must reproduce episode opening, closing and reopening — not merely the scalar statistic.

For the prototype the authoritative checkpoint and current references live in **Postgres**; Redis is transport and optional read acceleration. The current comparison set is a small bounded query, and SQL is not assumed to be a latency problem until measured. Any Redis-side detector projection is derived from that checkpoint and the event history, and recovery reprocesses every intervening update. **A bare sequence is not a committed-order watermark** — the lesson already learned in v0.5 — so the consumed order is recorded and that recorded order is what replay pins.

A new detector or derivation version gets a **new run with its own explicitly versioned replay ordering**; this plan does not claim identical results across versions. Receipt and confirmation chronology stay separate from provider-time ordering: a late provider observation remains historical and never replaces a newer accepted live quote.

Step 6 is the cost control: one explanation per **episode revision**, never per cycle. At a 2 s cycle a five-minute episode is 150 passes.

## 14 Explanation (UC7) — Aarnesh

A deterministic LangGraph pipeline; model calls go through the `anthropic` SDK directly so cache breakpoints, structured outputs and per-call `usage` stay under our control.

| Stage | Does |
| --- | --- |
| `retrieve(as_of)` | Internal features — spread, traded volume, time since last update, line movement — plus external news. Writes every item to an **evidence registry with integer ids** and persists the set as an **evidence snapshot**. `as_of` is a required parameter, so no code path can see past the cutoff (BR-07). Filtering is on **availability**, not publication — see below |
| `attribute` | **One structured call**: all three candidate causes, the selection, confidence, and citation ids |
| `validate` | Deterministic. Citation ids ∈ registry, or reject and burn an attempt (VAL-03). Minimum-evidence gate (VAL-05). `stop_reason == "max_tokens"` is a **failure**, retried even if the JSON parses |
| `escalate?` | Only when confidence falls in `EDGEWISE_ESCALATION_BAND`: three parallel advocate calls, one per BR-02 category, plus an adjudicator |
| `commit` | `explanations` row + `explanation_attempts` row carrying model id, prompt and schema version, evidence snapshot reference, tokens, cost, latency, outcome |

**Two state machines, not one.** v0.13 listed `pending` among the terminal states, which is a contradiction — `pending` is precisely a job that has not terminated. Separating them also makes §15's counting rule expressible at all.

```
explanation_jobs.state        queued → running → done | failed | deferred    (lifecycle)
explanations.classification                      supported | unresolved      (result)
```

A result exists **only** for a `done` job. `unresolved` is a research finding — the pipeline completed and the evidence cannot support a cause. `failed` is operational: provider error, exhausted retries, unsupported citations. `deferred` is the budget guard firing, and is **not** `unresolved`, because conflating them would let a spend cap masquerade as a scientific result. `queued` and `running` are in flight, and the dashboard renders them as such (§16).

**Historical evidence must be reproducible, which `as_of` alone does not give.** Publication time is the wrong filter on its own: a story published at 14:00 but first observed at 15:30 was *not available* at a 15:00 cutoff, and admitting it is look-ahead leakage in BR-07's exact sense. So every evidence item records **`published_at` and `first_observed_at`**, and historical retrieval filters on `max(published_at, first_observed_at) <= as_of`. Where availability cannot be established, the item is **excluded in replay** and **labelled unverified-availability in live**, never silently admitted. And a replay **reuses the stored evidence snapshot** rather than re-querying any external index — which is what makes re-running the same manifest reproduce the same inputs, instead of whatever the index happens to hold today.

**That reuse needs a binding in the schema, which v0.14 did not have.** Snapshots hung off explanations and manifests hung off sessions, so nothing recorded *which* snapshot a given case in a given run used — &ldquo;same manifest, same inputs&rdquo; was prose the model did not enforce. The binding is one append-only relation:

```sql
CREATE TABLE run_case_inputs (
  run_id      bigint      NOT NULL,
  case_id     bigint      NOT NULL,
  snapshot_id bigint      NOT NULL,
  snapshot_is_sealed boolean NOT NULL DEFAULT true CHECK (snapshot_is_sealed),
  as_of       timestamptz NOT NULL,
  lease_epoch bigint      NOT NULL,          -- fenced exactly like a result row
  PRIMARY KEY (run_id, case_id),
  FOREIGN KEY (run_id) REFERENCES backtest_runs(id),
  FOREIGN KEY (snapshot_id, snapshot_is_sealed)
      REFERENCES evidence_snapshots(id, is_sealed) ON DELETE RESTRICT
);
```

**Binding happens before paid inference, not with the result** — v0.15 wrote it in the result's transaction, which loses the inputs of every failed paid attempt, exactly the attempts whose cost and cause most need explaining. The sequence is: assemble the snapshot → **seal it** → **bind** `(run_id, case_id)` to it under the current lease fence → call the model. Attempts reference the binding, including failed ones. A retrieval failure may legitimately have no usable snapshot, and keeps an explicit failure outcome with its attempt metadata rather than a fabricated one.

**And the result references the binding by constraint, not by convention.** Saying the application writes both in one transaction is not database enforcement — the standard applied everywhere else in this plan and not, until now, here. `backtest_results` carries a composite FK to `(run_id, case_id)` in `run_case_inputs`, so a result cannot exist without its input record. Attempted-case denominators stay independent of successful-result rows, so a failed case is counted without inventing evidence for it.

**Snapshots are sealed, not merely append-only.** Append-only blocks `UPDATE` and `DELETE` and still permits adding an item after an explanation has cited the snapshot — which changes the contents behind an immutable id. Snapshots therefore use the session pattern exactly: `building → sealed`, one-way and trigger-enforced; `is_sealed` as a stored generated column with `UNIQUE (id, is_sealed)`; membership writes guarded by a trigger-acquired `FOR SHARE` on the snapshot requiring `building`; and the binding carrying a composite FK to `(id, is_sealed)` with `CHECK (is_sealed)`. An unsealed snapshot can never be referenced, and a referenced snapshot can never be unsealed — the same two-sided guarantee the sealed-session design already gives.

A **fresh generation receives a new run id.** Input-reproduction mode names the source run and its bindings and copies references to the same sealed snapshots; aggregate-only reproduction uses stored case outputs and makes no model calls. A source run that failed before binding has no frozen input for that case, and says so. `ON DELETE RESTRICT` keeps the snapshot and its items alive for as long as any run references them. Sealed snapshots and their item membership are immutable; corrections create a new snapshot id (paths 29–31). A re-run that must reproduce inputs reads this table; it does not retrieve again. The primary key makes the binding exactly one snapshot per case per run, and `as_of` is stored beside it so the cutoff that produced the snapshot is auditable without recomputation.

**Model configuration.** Earlier revisions chose `between_tools` on cost grounds; Anthropic's Sonnet 5.5 guidance counter-indicates it for no-tool reasoning requests — the model answers without thinking first, and with structured outputs it can only work the problem out in thinking, so skipping it *"can be less accurate on these tasks."* The guidance's examples — applying a rule, ranking items, JSON output — are exactly this call. That would have cost attribution accuracy, the graded metric, to save about six dollars.

| Setting | Value |
| --- | --- |
| Model | `claude-sonnet-5-5` — Active (latest), retirement not sooner than 28 Sep 2027, $2/$10 per MTok, cache read $0.20, 1 h write $4 |
| Thinking | **Adaptive** |
| Effort | **`high`**, swept at G5a. Explanation is asynchronous — UC13 never waits on UC7 |
| System prompt | append **"Think the problem through before you answer."** |
| Output | `output_config.format`; 5.5 rejects forced `tool_choice` |
| `max_tokens` | sized for **thinking plus reply** — thinking counts toward it even when not returned |
| Effort stability | fixed across a session; changing top-level effort invalidates the prompt cache |

Prompt caching: order `tools → system → messages`, volatile content strictly after the last breakpoint, never a timestamp in the system prompt. Measure with a **warmed benchmark recording hit rate**, not a CI assertion that would flake on expiry.

```
per call   cached prefix 2,000 tok  1 h write $0.008/active period · read $0.0004
           variable input 2,000 tok $2/MTok                        = $0.0040
           output ~800 reply + ~1,500–3,000 thinking $10/MTok      = $0.023 – 0.038
                                                        ≈ $0.027 – 0.042
all-in per committed explanation (retries, failures, escalation)  ≈ $0.035 – 0.060
semester, ~200 episodes × ~1.2 revisions                          ≈ $8 – 17
```

Two to three times the figure the wrong configuration gave, and still comfortably inside the $60 line — which is the point. Rates are published; token counts are assumptions until G5a.

**Evidence is data, never instruction** (SEC-09): retrieved news goes in a delimited user-turn block, and the system prompt states its contents are untrusted.

**G5a is a configuration spike, not an accuracy result.**

| Set | Size | Use | Disjoint from |
| --- | --- | --- | --- |
| **Selection** | ~20 | Sweep `medium`/`high`/`xhigh`; choose the configuration | confirmation set and frozen holdout |
| **Confirmation** | ~20 | Report the chosen configuration once, after selection | selection set and frozen holdout |
| **Frozen holdout** | 100 | The project's reported result (UC12, wk 11) | both of the above, under BR-09 |

The accuracy signal from twenty cases is **directional only** — the interval at that sample size swamps the difference between adjacent effort levels. G5a's output is a configuration decision supported by cost and latency, with accuracy used only to rule out a clearly worse setting, and its deliverable is labelled *configuration spike* on its face. The reported accuracy comes from the held-out run and nowhere else.

## 15 Evaluation (UC3, UC12) — Aarnesh and Sean

`evaluate/runner.py`: validate per PROC-06 → assemble membership → **finalize the manifest** → transition to `running` → replay UC6 over the pinned sessions and derivations **in the recorded processing order** (§13) — Polars is an optional acceleration behind parity tests, because vectorising the statistic does not by itself reproduce stateful episodes, freshness or input ordering → for each qualifying case, UC7 under the historical cutoff → compute metrics → commit results → terminal.

| Metric | Definition |
| --- | --- |
| Attribution coverage | cases assigned a supported category ÷ eligible flagged cases; unresolved **stays in** the denominator |
| Explanation accuracy | correct ÷ **all evaluated cases with a scorable reference label**. **Model abstentions and failures count as incorrect** (QP M4). Only **ambiguous reference labels** are excluded |
| Reference-ambiguity rate | ambiguous reference cases ÷ all held-out reference cases |
| CLV | versioned definition — reference venue, normalisation, designated closing observation (EVAL-06) |

**How unfinished explanations count at the deadline.** v0.14's rule here was wrong against the baseline. QP M4 is explicit, and it is right: *&ldquo;Divide correct predictions by all evaluated cases with scorable reference labels; model abstentions and failures count as incorrect. Exclude ambiguous reference labels only from accuracy and report their proportion of the full reference set.&rdquo;* Excluding abstentions and failures — as v0.14 did — would let accuracy improve by declining the hard cases, which is the precise failure BR-09 and EVAL-11 exist to prevent. The governing distinction is **ambiguity in the reference versus abstention by the model**: the first is a property of the dataset and is excluded; the second is a property of the system under test and is scored.

v0.15 then over-corrected in the other direction: it gave reference-label status its own rows, which **excluded a supported attribution from the coverage numerator whenever nobody could label it.** Coverage asks whether the system produced a valid supported attribution; the reference label has nothing to do with that. The two metrics are computed **independently over the same frozen eligible case set**, on two orthogonal axes — which is why one table with one axis produced the error twice in a row:

**Coverage** — determined by the job outcome alone.

| | Coverage denominator | Coverage numerator |
| --- | --- | --- |
| `done` → `supported` (meeting the approved evidence and confidence rules) | in | **in — regardless of reference-label status** |
| `done` → `unresolved` | in | out |
| `failed` · `deferred` · in flight | in | out |

**Accuracy** — determined by the reference label first, then the job outcome.

| | Accuracy denominator | Accuracy numerator |
| --- | --- | --- |
| scorable label, prediction correct | in | **in** |
| scorable label, prediction wrong | in | out |
| scorable label, **abstention or failure** | **in** | **out — counts as incorrect** (QP M4) |
| label **ambiguous** or **absent** | **excluded** | — |

Worked through the three cases the review names: a **supported attribution with an ambiguous reference** contributes to both coverage counts and neither accuracy count; an **unresolved attribution with a scorable reference** contributes to both denominators and neither numerator; a **supported attribution with no reference** behaves like the first, with missing-reference status reported separately. Coverage follows QP M3 unchanged — *&ldquo;all eligible flagged cases, including unresolved, failed and pending cases at the evaluation deadline&rdquo;* — so neither figure can be improved by discarding cases. Alongside both: the **proportion of ambiguous reference labels** in the full reference set, the unfinished counts **published by state**, and a **confusion matrix that includes `unresolved` as a predicted class** (QP M4). An empty denominator reports **unavailable**, never zero (EVAL-08). Note that **no numerical accuracy threshold exists** in the proposal or v1.8 — M4 requires accuracy be reported, not that it clear a bar — so scoring abstentions as incorrect costs the project nothing except the ability to flatter itself.

**A run with unfinished jobs at its terminal transition is `partial`, never `completed`**, and under EVAL-02 **a partial or failed run cannot claim the held-out coverage target.** Reconciled with §07's recovery rule: successful terminal completion requires every required case to finish; interrupted work is retained as `failed` with no committed case results, or `partial` with some, and **bound, attempted and unfinished counts are published either way.**

Coverage and accuracy are **never combined into one figure** (EVAL-11). Confidence intervals only where the versioned methodology defines one and the sample permits.

**Blinding is a procedure, not a UI toggle.** UC12's primary path imports labels prepared externally, so hiding predictions on a screen proves nothing. EDGEWISE exports a case packet with its own attribution and confidence **excluded**; the manifest records the excluded fields, the case set and a digest; the import binds labeller identity, timestamp and originating manifest. **The manifest is the evidence.**

Two methodology constraints that are easy to get wrong: **one declared family** for the final evaluation — repeated per-session BH does not establish a semester-wide false-discovery claim, so live flags carry no FDR claim at all. And **the deterministic baseline abstains** — `unresolved` when no category has positive evidence; "otherwise information-driven" would give it 100% coverage by construction and make the comparison meaningless.

## 16 API and frontend — Bernard

Every route is behind Clerk. JWT verification validates **algorithm, issuer, expiry and authorized party** against a **cached** JWKS — an unvalidated `alg` is an authentication bypass, and a per-request JWKS fetch is a 100–300 ms call that would blow PERF-08's 200 ms.

| Method · path | UC | Notes |
| --- | --- | --- |
| `GET /api/discrepancies` | UC1 | `?event&market&from&to&cursor`; live only (`is_live`); event/outcome, venues, prices, observation time, freshness, explanation state |
| `GET /api/discrepancies/{id}` | UC2 | Compared prices, divergence, state; for a supported attribution also category, confidence, candidates, rationale, limitations, source-linked evidence |
| `GET /api/feeds/health` | UC10 | Per venue: `up｜degraded｜down｜unknown`, last success, rolling rejection rate, recent event history |
| `POST /api/backtests` · `GET /api/backtests/{id}` | UC3 | PROC-06 validation before any cost-incurring work |
| `GET /api/analytics` | UC4 | Incompatible runs never merged; unavailable shown as unavailable, never zero |
| `GET /api/exports/{run_id}.csv` | UC9 | Aggregate-only under BR-01; all version identifiers + generation timestamp |
| `GET｜PUT /api/config` | UC8 | **Privileged**; validated and versioned before activation |
| `GET｜PUT /api/prefs` | UC16 | Own account only, enforced server-side |
| `POST /api/eval-datasets` | UC12 | **Privileged**; import-first |
| `GET /api/sessions` | — | Collection-session list and state |

```
/                    feed (UC1)                    /health        feed health (UC10)
/d/:id               report (UC2)                  /settings      preferences (UC16)
/analytics           aggregates (UC4)              /admin/config  UC8  · privileged
/backtests           list + create (UC3)           /admin/datasets UC12 · privileged
sign-in · sign-up · recover → Clerk hosted
```

TanStack Query polls the feed. **in-flight (`queued`/`running`), `deferred` and `failed` jobs render immediately** rather than waiting on the model — a report that looks empty while an explanation is in flight is the most likely demo failure.

## 17 Notification (UC13, UC16) — Jun Hoa

Identity is **`(discrepancy_id, recipient_id)`** — matching UC13, DATA-03 and RES-03. No revision component: UC13 extends UC6 on *detection*, and explanation-level filtering is unavailable because UC7 need not be complete, so a re-explanation must not send a second email.

Fan out to every analyst whose preferences match; evaluate detection-level filters only (enabled, mute/snooze, market, venue, minimum divergence); isolate failure per recipient. Intent is written `handoff_attempting` with the idempotency key in the leasing transaction; an unresolved attempt becomes **`handoff_uncertain`** on recovery, is not retried blindly, and is reported separately in QP M8. **Until D5 tests the provider's idempotency support, this plan does not claim duplicate-free handoff** — that is a limit of the design, not an omission.

---

# Part V — Build plan

## 18 Gates

| Gate | Condition | Requires | When · who |
| --- | --- | --- | --- |
| **G0** | Four lab-manual folders; GitLab corrections through change control; root `Backlog.rtf` populated; README replaced; Lab 1 minutes completed | — | wk 5 · Aditi + Kelvin |
| **G1** | Venue spike: availability, quota/credit-use headers, auth, **ToS and access approval**, bid/ask/depth, event overlap, settlement equivalence, closing quotes, retention, **measured inter-update intervals** | — | wk 5 · Jun Hoa + Aarnesh |
| **G3a** | Raw-capture foundations: `collection_sessions`, `poll_attempts`, `poll_responses`, content-addressed blobs, tested backup; trigger-acquired locks; one-way transitions; terminal freezes and **entry preconditions**; privilege separation; the three meta-tests | **PR-01** | wk 5 · Aarnesh |
| **G1b-syn** | Synthetic capture against recorded fixtures — **fixtures only; enacts no collection schedule** (B11 boundary, below) | G3a | wk 5 · Jun Hoa |
| **G2** | Policy sign-off — the dispositions in §27 | G1 evidence | wk 5–6 · Sean + Aditi |
| **G5a** | **Configuration spike**: real structured calls with `usage` captured; sweep on the selection set, report once on the disjoint confirmation set | G3a + D5 paid-work cap approved | wk 6 · Aarnesh |
| **G1b-real** | Real-provider capture; immutable raw records only | **G1 + G3a + G1b-syn + B11 baselined**; G2 is required for subsequent derivation and detection, not for raw capture | wk 6 · Jun Hoa |
| **G3b** | A rejection test per guarded operation, a race test per lock-guarded path, five transition tests, three meta-tests, golden vectors, gzip round-trip, lease-recovery test; ERD; `episodes`; outbox leasing; `consumer_effects`; dual-path equivalence. **Lab 3 requires a tested thin stateful detector and two live comparable derived feeds by week 6; the full integrity suite closes before G4** | G2 for derivation/detection; G1b-real for live integration | thin path wk 6, complete wk 7 · Aarnesh + Jun Hoa |
| **G4** | Vertical slice — §20 | G3b | wk 7–8 · all devs |
| **G5b** | Interim workload benchmark on data collected to date — a projection, not acceptance | G4 | wk 9 · Aarnesh |
| **G6** | Final scope — §21; evaluation freeze; chaos and recovery testing; generated coverage report | G5b | wk 9–12 · all |
| **PERF-06** | **Acceptance**: the compliant full-semester workload over the complete SRS boundary, on the actual accumulated dataset | G6 data | wk 11–12 · Aarnesh |

**The B11 boundary for pre-G2 work, stated plainly.** G3a and G1b-syn are scheduled before G2, while B11 — session-scoped operation — must be baselined before any scheduled-session behaviour. These do not conflict, but v0.14 left it to be inferred from gate order, so: **G3a builds storage and state-machine primitives only** — the relations, the one-way transitions, the trigger-acquired locks, the privilege split — all of which are required under *any* operating model and none of which enacts a collection schedule. **G1b-syn exercises recorded fixtures only**: no live provider, no cadence, no polling window. Until B11 is approved and baselined, no reported result, no configured cadence and no live collection window depends on it; the proposed schedule is exercised for the first time at **G1b-real**, which already lists B11 as a predecessor.

**Design approval** (Parts II–IV, gates, ownership) is granted at **PR-01** and unblocks G3a. Synthetic capture follows G3a; bounded G5a paid calls also require D5 spend approval. **Policy approval** is granted at **G2** on G1 evidence and unblocks derivation and detection. Raw real capture requires G1, the tested G3a/G1b-syn path and baselined B11, but does not wait for G2. Controlled changes are predecessors: B11 before scheduled-session behaviour, B12 before UC13, B10 before claiming FR-16 compliance, B2/B7/B9 before their thresholds or labelling appear in a reported result.

Order: **PR-01 → G3a → G1b-syn → G1b-real** when G1 and B11 pass. In parallel: **G1 → G2 → G3b thin/live by Lab 3 → G3b complete → G4 → G5b → G6 → PERF-06**. G5a follows G3a and D5 spend approval. No dependency arrow authorizes a step before its table prerequisites.

## 19 Week by week

| Wk | Aarnesh | Jun Hoa | Bernard | Kelvin | Sean | Aditi |
| --- | --- | --- | --- | --- | --- | --- |
| **5** | G3a: models, Alembic baseline, locks, triggers, meta-tests; thin detector contract | G1 spike incl. ToS; adapter protocol and fixtures for **two comparable candidate venues** | Vite app, Clerk sign-in, feed shell on fixtures | Compose, GitLab CI + uv, branch protection | QP → v1.0 draft; B2/D4 from G1 data | G0; PR-01; gates onto dates; **baseline B11 before any live session** |
| **6** | **Thin stateful detector + replay fixture**, minimal G3b guards for live path; G5a after spend approval | G1b-syn → G1b-real; **two comparable adapters live**, minimal approved mapping/normalisation and derivation for detection | Report view (UC2) with all explanation states | Session scheduling, shutdown, drain, seal; **Risk Management Plan** | T01–T05 live-path cases; approved provisional EW-D1/B2 rule before detection | **★ Lab 3** — Project Plan, Risk plan, working ingestion with live detection; G2 and B11 must precede the live demo; raise B10/B12 |
| **7** | Complete G3b integrity suite; full detection: episodes, calibration, recorded processing order; **UC14 provisioning + authz context** | Third adapter; complete normalisation + de-vig | Feed health view (UC10); **profile-gated routes** | Redis persistence, retention, blob ACLs | Dual-path equivalence fixtures | Change register |
| **8** | Explanation graph end to end | Feed health state machine | Demo polish; cached-data labelling | Fault-injection harness | **UC12 export/blinding ready** | **G4 demo wk 8 Fri** |
| **9** | UC3 runner + manifests | UC13 fan-out + dedupe | UC4 analytics | Backups + restore drill; **Config/Change/Release Plans** | **Labelling starts**; B8 wk-9 trigger | **★ Lab 4** — live prototype demo + the three plans |
| **10** | UC8, UC12 tooling | UC13 hardening; `handoff_uncertain` | UC15, UC16 hardening | D5 provider decision + idempotency test | B8 wk-10 trigger; T06–T10 | Change control |
| **11** | **PERF-06 acceptance run** | Chaos tests with Kelvin | UC9 export | Chaos and recovery testing | **Holdout freeze**; coverage report | Lab 5 prep |
| **12** | Fixes from acceptance | Fixes | Fixes | Release tagging | Full test execution; **Test Plan + coverage report** | **★ Lab 5** — final presentation, Test Plan, coverage report, final backlog |

**The schedule matches the submitted Gantt's milestone weeks**: ★ Lab 3 in week 6, ★ Lab 4 in week 9 and ★ Lab 5 in week 12. Lab 3 promises *working ingestion with live discrepancy detection*. A detector fixture and one live raw adapter cannot meet that promise; week 6 therefore requires **two live comparable venues, approved minimal derivation and a thin stateful detector operating on them**. The third venue and full integrity suite follow before G4. If G1 cannot provide the surviving comparable pair or the real dates leave insufficient time, record the shortfall and obtain a milestone/scope decision from the tutor; label any fixture replay as replay rather than calling it live. **Aditi records the actual tutor dates and remaining working days before baseline approval.**

**Bernard is blocked until real discrepancy JSON exists**, so an **OpenAPI contract plus seeded fixtures** ships in week 5, before either backend implementation lands. §16's endpoint list is an outline, not the contract: the published version must include errors, pagination, every explanation and job state, authorization failures, provisioning behaviour, backtest listing and detail, dataset import/freeze/export, and version metadata. **Jun Hoa owns the live read APIs; Aarnesh owns evaluation, configuration, dataset and account APIs; Bernard owns their frontend consumers.**

## 20 G4 acceptance — the Week 8 demo

1. Three venues ingesting live within a collection session, each with its own health state, normalised onto one event/outcome identity, under the topology approved at B1. (UC5, SCAL-01)
2. **Between sessions every venue reads `unknown`** — not `down`, not stale `up`; session start re-evaluates rather than inheriting the previous shutdown's state. (BR-05) *An acceptance test, not a note.*
3. A real cross-venue discrepancy flagged on the pre-registered provisional threshold, **labelled provisional screening**, with full DET-05 provenance.
4. An evidence-backed attribution, or an honest `unresolved`, once per episode revision. (UC7)
5. Feed entry opens into an inspectable report; in-flight, `deferred` and `failed` jobs all display as themselves, immediately. (UC1, UC2)
6. Sign-in through Clerk with algorithm, issuer, expiry and authorized party validated against a **cached** JWKS — **and the stable Clerk subject resolved to a provisioned local analyst with current server-side privileges.** A valid token with no profile, or a pending one, is **denied**. SEC-08 and PROC-04 require both, so minimal idempotent provisioning and default preferences are a **G4** dependency, not a week-10 one; full signup and recovery hardening stays in the later phase. A pre-provisioned demo uses seeded team profiles **through the same production guard** — never bypassed because the JWT is valid. (UC11, UC14, SEC-08, PROC-04)
7. **The injected fault targets whatever B1 approved** — a provider under the three-domain topology, a named adapter or venue under the two-provider topology — and in **either case at least two comparable venues survive and a discrepancy is flagged after the fault.** Show `up → degraded → down` on real measured deadlines. (UC10)

**Live is primary; a labelled replay scenario is the contingency** — and under BR-08 it must never enter the live feed, the alert path, or be presented as live. A replay contingency does not pass the live-specific G4 criteria above; record those criteria as unpassed and demonstrate them later if live supply is absent during the slot.

## 21 G6 delivery

| Item | Owner | Due | Acceptance |
| --- | --- | --- | --- |
| UC3 backtest runner | Aarnesh | wk 9 | PROC-06 validation; **manifest finalized before `running`** (paths 8, 8b, 8c); UC6 and transitively UC7 under BR-07; metrics with denominators and exclusions; failure before finalization → `aborted`, after → `failed`/`partial` and freezes; **lease expiry recovers, never deletes** (§07) |
| PERF-06 acceptance | Aarnesh | wk 11–12 | Compliant full-semester workload on the actual dataset. Pass, or recorded failure feeding B6 |
| UC12 export/blinding | Sean + Aarnesh | wk 8 | Packet excludes attribution and confidence; manifest records excluded fields, case set, digest; import binds labeller, timestamp, manifest. **Rules frozen before any label is seen** |
| UC12 held-out dataset | Sean | freeze wk 11 | **100 eligible cases** from **≥50 event groups** with **≥70 scorable labels**; fewer → publish the denominator and mark the evidence **insufficient** (QP §5.4.2) rather than substituting cases. Blinded review of 20 with **agreement reported**. **Disjoint from both G5a sets** |
| UC8 · UC14 hardening | Aarnesh | UC14 minimal by G4; UC8 and remaining UC14 hardening wk 10 | Forged-role denial server-side; atomic activation; prior version survives failure (CFG-01) · idempotent by Clerk id, at most one profile (PROC-04) |
| UC13 | Jun Hoa | wk 10 | **Identity `(discrepancy, recipient)`**; per-recipient failure isolated; replay never notifies; `throttled`, `handoff_uncertain`, `expired_at_shutdown` reported distinctly. **B12 baselined; D5 finding recorded** |
| UC15 · UC16 | Bernard | wk 10 | Generic non-disclosure whether or not the account exists (SEC-06) · own account only, server-side (SEC-05) |
| UC4 · UC9 | Bernard | wk 11 | Coverage and accuracy never combined; unavailable never zero (EVAL-08) · aggregate-only under BR-01; failed export never presented as complete |

**Ownership, in one line each.** *Aarnesh* — G3a foundations; the integrity layer and its tests; detection as one pure rule; the explanation pipeline; UC3 runner and PERF-06 acceptance; UC8, UC12 tooling, UC14 backend. *Jun Hoa* — G1 spike including terms; G1b-syn then G1b-real; adapters, cadence and `Accept-Encoding: identity`; capture and derivation; feed health; UC13. *Bernard* — feed and report with every state; Clerk flows; feed health view; UC4, UC9, UC15, UC16. *Kelvin* — G0; GitLab CI with uv; Compose with separate worker entrypoints; session scheduling, shutdown, drain and seal; Redis persistence and retention; blob access control; backups and the restore drill; risk plan. *Sean* — Quality Plan to v1.0; EW-D1 revision; B2 and D4 policy from G1; T01–T10; crash-window, race and mutation-path tests; the B8 register and its triggers; UC12 procedure and the G5a set separation. *Aditi* — project plan; gates onto real dates; backlog; the change register with baselining as a gate predecessor; PR-01; tutor sign-off.

---

# Part VI — Quality

## 22 Test strategy

| Family | Covers | Key cases |
| --- | --- | --- |
| **T01** Feed and inspection | UC1, UC2 | Filters; empty/pending/unresolved/deferred/failed states; live vs replay segregation; cached-data labelling |
| **T02** Historical evaluation | UC3 | Compatible version selection; missing-label and CLV denominators; no look-ahead; partial and failed runs; **lease recovery**; **stale-worker insert racing recovery — one of two admissible serialisations, terminal and frozen in both**; **abstentions and failures scored as incorrect per QP M4**; **per-case snapshot binding reproduces inputs on re-run**; **append an evidence item after binding — rejected**; **insert a result with no binding — rejected**; crash after binding before the API call, and after the call before result commit; **regenerate from a source run**; **a supported attribution with an ambiguous reference counts in coverage and not in accuracy** |
| **T03** Analytics and export | UC4, UC9 | Compatible aggregation; CIs; unavailable ≠ zero; CSV matches the selected view |
| **T04** Ingestion and feed health | UC5, UC10 | **Capture → seal → derive version A → finalize → replay, then derive version B without changing A**; the two derived rows of §09's worked example coexist with correct probabilities; a repeated response never refreshes source time merely because the request succeeded (PROC-05, B2); malformed, stale, future, duplicate, out-of-order fixtures; `unknown` between sessions; dropped-feed isolation; **crash windows**; **a `failed` session never becomes run input**; `drain_outcome` recorded |
| **T05** Detection | UC6 | Above, below and boundary cases; insufficient coverage ≠ no discrepancy; episode open/close/reopen; **dual-path equivalence over the recorded processing order**; **the transient-discrepancy backlog case — it appears exactly once after recovery, with its close/reopen behaviour, and live and replay agree**; duplicate delivery; out-of-order, equal and missing provider timestamps; **one venue that never returns, with the surviving pair still operating**; Redis loss with authoritative Postgres state available does not stop detection; if the optional projection is introduced, test both rebuild/ingestion interleavings and checkpoint parity before using it for a comparison |
| **T06** Explanation | UC7 | All three categories and `unresolved`; provider timeout; malformed output; unsupported citations; **prompt-injection attempt**; `max_tokens` as failure; bounded retries; **availability-time filtering** — published-before-but-observed-after is excluded; **snapshot reuse reproduces inputs exactly** |
| **T07** Global configuration | UC8 | Privileged success; ordinary and forged-role denial; atomic activation; prior version survives failure |
| **T08** Reference datasets | UC12 | Valid import; invalid fields; freeze immutability; unconfirmed freeze; privilege denial |
| **T09** Identity and lifecycle | UC11, UC14, UC15 | **Valid token with no profile, and with a pending profile, both denied**; ordinary account cannot forge privilege; duplicate provisioning yields one profile; completed ordinary profile reaches its allowed routes; own-account preference enforcement in the backend; open signup; duplicate and pending provisioning; default role and email off; expiry; deep links; generic recovery |
| **T10** Multi-user notification | UC13, UC16 | Several recipients with distinct filters; mute/snooze/opt-out; per-recipient retry; duplicate guard; cross-account denial |
| **INV** Invariants | §08 | A rejection test per path; a race test per lock-guarded path; five transition tests; lease recovery; golden vectors; gzip round-trip |
| **META** Meta-tests | §23 | Table coverage **per operation**; state-machine coverage; race coverage |

**Generate the traceability matrix rather than maintaining one.** Tag tests `@pytest.mark.req("PERF-02", "UC5")`; CI emits the matrix and **fails when a committed requirement has no test**. About thirty lines of `conftest.py`, and QP M11 asks for exactly this.

## 23 The three meta-tests

Six of twelve revisions found one shape of defect: a rule applied to N cases and not the N+1th. These make each variant a build failure.

```
test_every_relation_is_guarded
    for each table in information_schema.tables (application schema):
        assert table ∈ GUARDED or table ∈ EXEMPT(with written reason)
        for op in (INSERT, UPDATE, DELETE):                      <- new in v0.14
            assert GUARDED[table] declares a disposition for op
            (guarded-by-<mechanism> | unrestricted-by-design | EXEMPT + reason)

test_every_state_has_its_declared_rules_enforced
    for each (table, state_column) in STATE_MACHINES:
        for each state declared:
            if terminal:      assert UPDATE rejected and DELETE rejected
            if gc_eligible:   assert an entry predicate IS declared        ← new in v0.13
            if predicate:     assert a transition in is rejected when false

test_every_lock_protocol_path_has_a_race_test
    for each path in PATHS where guard = 'trigger-acquired lock':
        assert a concurrent test exists and is collected for that path id
```

The GC clause closes v0.13's finding structurally: **a state cannot be declared GC-eligible without a checked entry predicate**, because GC-eligibility is a deletion right and how a row acquires it is exactly what matters.

**The per-operation clause is this revision's generalisation.** `backtest_results` was in `GUARDED` and had a real rule — for `UPDATE` and `DELETE`. Relation-level coverage therefore passed while `INSERT` went unconsidered, which is how a fenced worker could append to a recovered run. Demanding a disposition *per operation* means a relation cannot be declared guarded on the strength of two thirds of its mutation surface, and `unrestricted-by-design` has to be written down and read in review rather than arrived at by omission.

## 24 Measurement — B8

| Checkpoint | Projects | Trigger if below |
| --- | --- | --- |
| **Week 9** | Eligible cases → 100; event groups → 50 | Extend session hours; widen market scope under B1; or raise a change request with the measured shortfall |
| **Week 10** | Scorable labels → 70, from observed throughput | Add labelling capacity; or invoke QP §5.4.2's insufficient-evidence disclosure deliberately, with the denominator published |

Recorded per session: hours planned versus actual; attempt and response counts with **rows and bytes**; change rate; distinct comparable event groups; eligible episodes; all three projections. Reviewed weekly by Sean. EVAL-01's freeze is irreversible.

Latency targets are **hypotheses with defined boundaries**, replaced by G1/G5 results. PERF-02 < 5 s, request initiation → accepted normalised observation available to detection (350–500 ms hypothesised). PERF-03 ≤ 1 cycle, accepted observation → durably committed discrepancy, **including comparability check, statistic, episode resolution and commit**. PERF-01 < 2 s filter change → rendered feed. PERF-08 ≤ 200 ms request arrival → authorisation context resolved. PERF-10 < 5 s commit → first accepted handoff, with `throttled` and `handoff_uncertain` reported separately. p50 and p95, not means. Build the harness before the thing it measures: a timing decorator into `perf_samples` plus correlation-id logs (OPS-01) at G3a.

## 25 Change register

Approval **and baselining** precede any implementation relying on the change.

| ID | Change | Affected artefacts |
| --- | --- | --- |
| B2 | Timing, freshness, alignment, health deadlines from measurement | QP-F1, QP M1/M2, UC5/UC6/UC10 special requirements, PERF-03/04, MON-01, T04/T05, traceability |
| B6 | PERF-06 disposition, **only on measured failure** | SRS §9.4 + Table 1, UC3, QP M6, QP-W1, T02 |
| B7 | EW-D1 statistic, clipping policy, FDR family | QP §5.4.1, UC6 rules, SRS §3.2 and FR-15, DET-01/03, T05 |
| B9 | Provisional-screening labelling | UC6, UC2, OUT-05, SRS §9.4 and §2 claims, dashboard copy, T01/T05 |
| B10 | FR-16 → structured multi-stage pipeline with conditional adjudication | UCM UC7, SRS FR-16 and §3.2, QP T06 |
| B11 | Session-scoped operation. **Boundary:** G3a primitives and G1b-syn fixtures do not depend on it; G1b-real does (§18) | SRS §5.4, UC5 trigger, UC10 wording, PERF-02/03 cycle, QP-W1, QP-F1, T04 |
| B12 | Notification session-scoping and the three clocks | UC13, FR-11, RES-03, DATA-03, OUT-04, QP-N1, QP M8, T10 |
| **B13** | **Provider quota disposition** — whether the ≥3-venue commitment survives the 500-credit free tier, and at what cost | PERF-02, SCAL-01, SRS §2 claims, UC5, QP-F1, B1 topology, budget |
| **B14** | **Dependency and configuration scope**: every dependency installed and locked up front in phase-grouped extras, rather than added per phase; `.env.example` lists every variable the project will require, with credentials named but empty; happy-dom replaces jsdom | §05 stack statuses, §06 configuration surface, Phase 1 plan §3/§4.3, DECISIONS D-01/D-02 |
| **B15** | **Read-contract amendment for the Wave 2 read paths**: `screening_label` and `threshold_ref` added; `explanation_state` gains `not_requested`, because none of the five existing states is true of a discrepancy with no explanation job | `docs/api/openapi.yaml`, fixtures, `check_contract.py`, UC1/UC2 rendering, OUT-05, Wave 2 acceptance record C-5/C-6/D-19 |
| **B19** | **Read-contract re-expansion for explanations**: `ExplanationState` gains `queued`, `running`, `done`, `failed`, `deferred`; `attribution` becomes the committed explanation (classification, confidence, narrative, cited evidence) or null; `Classification` added | `docs/api/openapi.yaml`, fixtures, `check_contract.py`, readers, frontend types and rendering, OUT-05, Wave 4 acceptance record §8 |
| **B21** | **Dataset-case contract and run-input pinning**: dataset cases carry the IN-04 fields keyed by `discrepancy_id`; a frozen dataset's digest is `sha256:<hex>`; runs are pinned at creation and each case is explained at its own cutoff; development-only `dev:` analysts before Clerk; CLV unavailable | `docs/api/openapi.yaml`, fixtures, `check_contract.py`, readers, frontend, IN-04, PROC-06, Wave 4 acceptance record §2.3 |
| **B20** | **LLM provider, model and request contract**: Groq via the OpenAI-compatible API, `openai/gpt-oss-120b`, strict JSON Schema, concurrency 1, 4096 max tokens, 25 daily calls, `GROQ_API_KEY` only, **no provider-hosted tools**; removes `EDGEWISE_LLM_API_KEY`, `EDGEWISE_LLM_EFFORT` and the Anthropic-specific lifecycle, pricing, caching and thinking-effort material | §05 stack row, §06 configuration list, §14 model configuration and cost model, §26 verification note, D5, `.env.example`, Wave 4 acceptance record §4.5–§4.7 |
| — | GitLab corrections | SRS §6.1, §6.2, §11.4, §12.4; QP §8–§10; proposal. Per-item equivalents, not substitution |

---

## 26 Completeness check

Not a claim that the design is correct — a check that nothing is unassigned. Every use case has an owner, an implementing section, an acceptance test family and a gate at which it is demonstrated.

| UC | What | Owner | Built in | Tests | Gate |
| --- | --- | --- | --- | --- | --- |
| UC1 | Discrepancy feed | Bernard | §16 | T01 | G4 |
| UC2 | Inspect a discrepancy report | Bernard | §16 | T01 | G4 |
| UC3 | Historical evaluation run | Aarnesh | §07, §15 | T02 | G6 · wk 9 |
| UC4 | Analytics | Bernard | §16 | T03 | G6 · wk 11 |
| UC5 | Multi-venue ingestion | Jun Hoa | §12 | T04 | G1b, G4 |
| UC6 | Discrepancy detection | Aarnesh | §13 | T05 | G4 |
| UC7 | Attribution and explanation | Aarnesh | §14 | T06 | G4 |
| UC8 | Global configuration | Aarnesh | §16 | T07 | G6 · wk 10 |
| UC9 | Export | Bernard | §16 | T03 | G6 · wk 11 |
| UC10 | Feed health | Jun Hoa · Bernard | §12, §16 | T04 | G4 |
| UC11 | Sign-in and session | Bernard | §16 | T09 | G4 |
| UC12 | Reference datasets and blinding | Sean · Aarnesh | §15 | T08 | G6 · wk 8, freeze wk 11 |
| UC13 | Notification | Jun Hoa | §17 | T10 | G6 · wk 10 |
| UC14 | Account provisioning | Aarnesh | §16, §20 | T09 | G4 minimal; G6 hardening wk 10 |
| UC15 | Account recovery | Bernard | §16 | T09 | G6 · wk 10 |
| UC16 | Notification preferences | Bernard | §16, §17 | T10 | G6 · wk 10 |

The other two checks are mechanised rather than tabulated, which is the whole point of §23: **every relation and operation has a declared disposition, every declared state has its rules enforced, and every lock-guarded path has a race test** — each a CI failure if not. Requirement-level coverage is the generated matrix from §22, which fails the build when a committed requirement has no test. And **no implementation depends on an unbaselined change**: the seven change requests in §25 are gate predecessors, not parallel work.

What this check does **not** establish: that the providers will cooperate, that the data supply reaches 100/50/70, that the configuration reaches ≥70% coverage, or that the workload fits five minutes. Those are measured at gates, and are the reason the gates exist.

---

## 27 Disposition register

§25 records *what* changes; this records *who closes each decision, on what evidence, by when*. G2 cannot sign off a decision it has no evidence for, and v0.15's G2 row pointed at §20 — the demo checklist — which was a stale cross-reference from the v0.13 restructure.

| Decision | Owners | Evidence and deadline |
| --- | --- | --- |
| **B1** provider/venue scope | Jun Hoa, Aarnesh | G1 overlap, settlement, endpoint, terms and failure-domain evidence; before any real provider-dependent work |
| **B2 / D4** timing, freshness, health, late data | Jun Hoa, Sean | G1 measurements and explicit timestamp semantics; approved at G2 before any reported detection |
| **B3** infrastructure | Aarnesh, Kelvin | PR-01 architecture approval; exact dependency lock and local compatibility checks during G3a/G3b |
| **B4** model/configuration | Aarnesh, Aditi | Bounded G5a spend approved first; production configuration frozen after the development-set sweep |
| **B5** episodes/re-explanation | Aarnesh, Sean | G2 versioned open/close/reopen and immutable revision policy; before UC6–UC7 integration |
| **B6** PERF-06 | Aarnesh, Sean, Aditi | G2 approves the protocol; G5b gives early warning; final actual-workload measurement, or a recorded compliant-workload failure, supports change control |
| **B7 / D2** methodology | Aarnesh, Sean | Provisional method approved before any reported flag; calibration and confidence floor from development data; final family defined before final evaluation |
| **B8** feasibility register | Sean | Collection hours, **quota**, rows/bytes, and the 100-case / 50-event / 70-label forecasts |
| **B9** claims and UI wording | Sean, Aditi | Experimental-screening wording baselined before G4 |
| **B10** pipeline interpretation | Aarnesh, Aditi | FR-16 change baselined before claiming UC7 compliance |
| **B11** session operation | Aditi, Sean | Baselined before G1b-real; G3a primitives and synthetic storage tests stay independent (§18) |
| **B12** notification operation | Jun Hoa, Aditi | Baselined before UC13 relies on shutdown or session semantics |
| **B13** provider quota disposition | Jun Hoa, Aditi, Aarnesh | Measured credit cost per request at G1; a decision among the four options in §05 before the ≥3-venue claim is restated |
| **D1** metrics and quality criteria | Sean, Aditi | Exact M3/M4 formulas and approved quality criteria at G2 |
| **D3** workload and measurement boundaries | Sean, Aarnesh | Protocol approved at G2; no sampling away of triggered explanations without a scope change |
| **D5** provider, hosting, resources | Kelvin, Aditi | Spend, currency and account limits before G5a's paid calls; hosting and storage before deployment; email domain, quota and idempotency before real handoff |
| **D6** dates, governance, recovery | Aditi, Kelvin, Sean | Dates and repository at G0; backup target and capacity before real capture; measured restore later |
| **D7** provisioning | Aarnesh, Sean | Pending-profile semantics before G4 protected access (§20 item 6) |

**G1b-real requires G3a and a passing synthetic-capture check**, as well as G1 and baselined B11. G2 is required before deriving or detecting on those raw captures. Lab 3's live demonstration also requires two comparable live providers and the approved thin detector path; raw capture alone does not pass it.

**Two external dependencies are named, not abstract.** The external evidence source and its archival availability must be **recorded at G1/G2** — *naming an &ldquo;Evidence API&rdquo; is not an integration contract*. And while current market data can be captured early, **historical news cannot be assumed retrievable later with trustworthy availability timestamps**, which is a direct risk to §14's availability-time rule and therefore to BR-07 compliance in replay. If it cannot be established, the honest outcome is evidence labelled unverified-availability and excluded from replay, with the exclusion counted — not a quiet substitution.

**A defect in the baseline, raised for Sean.** QP §5.2.1 states that *&ldquo;D1–D6 record outstanding approvals&rdquo;*, but the register defines **D7**. The plan tracks all seven; the QP text should be corrected to match on its way to v1.0.

---

# Part VII — What remains open

| Open item | Closed by | Gate |
| --- | --- | --- |
| Provider availability, terms, event overlap, closing quotes | The spike | G1 |
| Inter-update intervals → freshness, alignment, health deadlines | Measurement | G1 → G2 |
| Whether three independent provider domains are achievable | The spike | G1 |
| **Whether the ≥3-venue commitment survives the 500-credit free tier** | **Measured credit cost per request, then B13** | **G1** |
| Whether historical news is retrievable later with trustworthy availability timestamps | Named source + archival check | G1 → G2 |
| Whether SQL comparison-set reads meet the detection budget | Benchmark before adding a Redis projection | G3b, G5a |
| Row and byte volume; change rate; event-group supply | The register | B8, weekly |
| Ingestion, detection, feed and notification latency | Instrumented runs | G1, G5a |
| Configuration choice across `medium`/`high`/`xhigh` | Selection-set sweep, confirmed once | G5a |
| Whether the compliant workload fits five minutes | The real benchmark | wk 11–12 |
| Whether log-odds improves false-alert behaviour | Training-data comparison | G2 → G6 |
| Whether the email provider supports idempotency | Provider evaluation | D5, G6 |
| Whether the holdout reaches 100 / 50 / 70 | Collection and labelling | B8 wk 9, wk 10 |
| Whether to move off FastAPI 0.141 | Compatibility run of T01/T07/T09 | G4 |
| Whether the invariants hold | One rejection test per guarded operation, the derived race set, five transition tests, three meta-tests and golden vectors | G3a, G3b |

Fifteen revisions have argued about the integrity layer in prose, and seven found the same shape of mistake. Each variant is now a build failure rather than a reading — an unguarded relation, **an operation on a guarded relation with no declared disposition**, an unfrozen terminal state, a terminal state with an unchecked entry condition, a GC-eligible state with no entry predicate, or a lock-guarded path without a race test.

That list is the honest measure of this document: not that it is free of defects, but that the class of defect it kept producing is now checked by a machine instead of by a reader.

**Three of this round's corrections were errors inside v0.15's own fixes** — a comparator that cannot be evaluated, a per-outcome publication that breaks the atomicity de-vig requires, and a readiness rule that would have failed the fault-injection acceptance. A fix is a change like any other and earns no presumption of correctness; the useful discipline is that each one now carries the test that would have caught it.

**And the coverage definition was wrong in both directions across two revisions** — v0.14 excluded abstentions from accuracy, v0.15 then excluded unlabelable cases from coverage. Both came from forcing two independent calculations through one table with one axis. The structural fix is in §15: compute them separately, because they answer different questions about different things.

**This is submitted for PR-01.** The remaining uncertainties are provider behaviour, data supply, model quality, cost and performance — every one a measurement with a gate, an owner, a method and a date. None is a reason to revise the design again. Of this round's six areas, one is a metric definition, three are implementation contracts landing at G3a/G3b, one is a schedule reconciliation now matching the submitted Gantt, and one moves authorization into G4 — so **G3a's raw-capture foundations remain unblocked and should begin on approval, within the B11 boundary in §18.** The raw/derived boundary in §09–§10 is defined **at G3a**; derived identities and their tests land at G3b.

**One item is not a design question and should be settled first.** B13's arithmetic — 500 credits a month against a two-second cycle — is the difference between a three-venue system and a two-venue one, and no further revision of this document will change it. It needs a measured credit cost and a decision, in week 5.

---

Traceability points at **EDGEWISE Use Case Model v1.8** and **SRS v1.8** as submitted, and **Quality Plan v0.10** as drafted. **Seven items are formal change requests**: B2, B6 (conditional on measured failure), B7, B9, B10, B11, B12, plus the GitLab corrections — each approved *and baselined* before implementation relies on it. Model lifecycle, pricing, cache rates, thinking controls, effort levels and the no-tool reasoning guidance were verified against Anthropic's published pages on 7 October 2026.
