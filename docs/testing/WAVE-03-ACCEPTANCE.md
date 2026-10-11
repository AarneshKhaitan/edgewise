# Wave 3 acceptance record — episodes, feed health, third venue, resilience and the live demo

> **Episodes, feed health, third-venue decision/integration, resilience rehearsal, B7 methodology gate,
> and the live dashboard demo.**

Status: **binding, written before implementation.** Revision **2.2**, 12 Oct 2026.
Owner: Khaitan Aarnesh (Lead Developer). Predecessors: `WAVE-01-ACCEPTANCE.md`, `WAVE-02-ACCEPTANCE.md`.

Revision 2.0 closed eleven defects found in review of 1.0, most of them **cross-layer**. Revision 2.1
closes four more: the meta-test **driver** still admits only one machine (§3.5); a feed-health policy
change could not be recorded at all, because the event constraint forbids a same-state row (§4.7); the
backfill had no safety preflight (§3.8); and `episodes` did not enforce that its outcome belongs to its
event (§3.5). Plus the `rejection_rate` source query and time basis, now stated and persisted (§4.6).
Revision 2.2 makes migration exclusivity global rather than per-row (§3.8) and corrects the MR table's
stale criterion ranges (§14). Change log is §16.

The narrative plan at `docs/design/phases/WAVE-03-episodes-health-and-demo.md` is working material and is
**not committed**. Anything a merge request is judged against is here, before the code.

Branch from **`fix/wave2-detector-ordering`**.

---

## 1 What Wave 2 left, in facts

| Fact | Value | Source |
| --- | --- | --- |
| Final Wave 2 gate at `19d453e` | **941 backend tests, 0 skipped; 46 frontend; build; traceability; contract; 5 Linux shutdown** | `WAVE-02-EXIT-EVIDENCE.md` line 347 |
| **Execution order** | **capture → seal → derivation → detector → evidence** | `app/ingest/live_session.py` line 1; `derive_sealed_session` |
| Real bounded session | 5 min, Kalshi + Polymarket, FOMC Oct 2026; `sealed`, `drain_outcome: complete` | `wave2-live-session-…json` |
| Detector decisions | **30 `insufficient_coverage`, 18 `no_discrepancy`, 0 qualifying** | same |
| Markets | 48 `derived`, 10 `incomplete_outcome_set`; 96 derived quotes | same |
| Snapshot asymmetry | Kalshi 18 snapshots / 28 responses; **Polymarket 30 / 10** | same |
| Policy in force | cadence 30 s, freshness 70 s, alignment 15 s, health deadline 140 s, threshold 0.05 | `config/wave2/live-policy-v1.json` |
| Approved 11 Oct | **B1, B11, B13, G2/B2** for the FOMC scope | `DECISIONS.md` § Wave 2 live decisions |
| Still open | **B7** (calibration/FDR), **B15** (read-contract amendment, local proposal) | same |
| Requirement levels | all 22 at `foundation`; nothing `covered` | `tests/requirements.txt` |

**The execution order is load-bearing and revision 1.0 got it wrong.** Because derivation and detection
run against an already-**sealed** session, no episode exists at seal time. Session seal therefore cannot
close episodes — §3.6.

---

## 2 Ordering and the dependency graph

| # | Workstream | Why here |
| --- | --- | --- |
| 1 | **Third-venue spike and decision** | the only **external** uncertainty; its outcome changes §5, §8 and R-1 |
| 2 | **Episodes and the contract amendment** | self-contained; unblocks the dashboard |
| 3 | **Coverage diagnosis** against the sealed session | needs no new data; may change what the demo claims |
| 4 | **Feed health** | needs an approved health-policy artefact |
| 5 | **Dashboard and demo** | consumes 1–4 |
| 6 | **B7 methodology gate** | **independent** planning/quality stream |

Workstream 1 starts first because a third venue that does not exist is a discovery, and a demo narrative
built on three venues that B13 then refuses is rework at the worst moment.

---

## 3 Episodes

### 3.1 What an episode is

Wave 2's detector writes one `discrepancies` row per qualifying decision. At a 30 s cadence a five-minute
divergence is ten rows describing one thing. An **episode** is that one thing: an interval for a
`(scope, event, canonical_outcome)` during which divergence qualified at least once. It is an aggregate
over decisions already recorded in a durable order, not a new detection path.

### 3.2 A revision is not a qualifying cycle

**Revision 1.0's most serious defect.** It incremented a `revision_count` on every qualifying decision,
made `(episode_id, episode_revision)` unique on `discrepancies`, and said Phase 9 bills one explanation
per revision — while also claiming a five-minute divergence is "one or two revisions". Those cannot all
hold: ten qualifying cycles would be ten revisions and ten explanations, which is the per-cycle cost
Build Plan §13 exists to avoid.

The model is therefore:

- **`episode_revisions` rows are immutable.** Revision **1** is created when the episode opens.
- A further revision is created **only under a versioned material-change / re-explanation policy** —
  never per qualifying cycle.
- **Many qualifying discrepancies may reference one revision.** There is **no** uniqueness on
  `discrepancies (episode_id, episode_revision)`.
- Uniqueness lives on `episode_revisions (episode_id, revision)`, which is its primary key.

**The material-change policy is itself a controlled decision**, raised as **B17**. Wave 3 defines the
mechanism and a *provisional* rule, labelled `experimental` like everything else pending B7. Candidate
triggers for a new revision — to be settled at B17, not here: the statistic crossing a configured band,
the sign of the divergence reversing, the comparison venue set changing, or a minimum elapsed interval.
**No revision is created by the detector until B17 records a rule**, so Wave 3's default is exactly one
revision per episode, and Phase 9's cost claim holds.

### 3.3 The close rule

QP §5.4.1 closes an episode after three consecutive **comparable** cycles below threshold.

| Decision | Effect on an open episode |
| --- | --- |
| `qualifying` | **resets** `consecutive_below` to 0; writes a `discrepancies` row against the current revision |
| `no_discrepancy` | increments `consecutive_below`; **closes** at 3 |
| `insufficient_coverage` | **no effect at all** |
| `detection_error` | **no effect at all** |

> DET-01 — When too few eligible comparable observations exist to evaluate the configured detection rule,
> EDGEWISE shall record insufficient comparison coverage instead of reporting no discrepancy.

**`insufficient_coverage` is the absence of evidence, not evidence of resolution.** In the Wave 2 session
it was **30 of 48 decisions (62%)**. If it counted toward closing, an episode would close after roughly
three cycles of a venue merely being unavailable — recording that a divergence had resolved when nothing
was observed. VAL-02 forbids exactly that:

> VAL-02 — EDGEWISE shall not treat missing or unavailable input as zero, healthy status, or confirmed
> evidence…

### 3.4 A closed episode is never reopened

A closed episode is immutable. A later qualifying decision for the same `(scope, event, outcome)` creates
a **new episode**. **No transition `closed → open` exists** anywhere in the schema or the
implementation, and the partial unique index permits a new open episode precisely because the previous one
is no longer open. "Reopen" is therefore not used as a description of any behaviour: the heading above is
the only place the word appears, and it appears to deny it.

### 3.5 `episodes` — verified DDL

```sql
CREATE TABLE episodes (
  id                   bigserial PRIMARY KEY,
  scope_id             bigint NOT NULL REFERENCES detector_scopes(id) ON DELETE RESTRICT,
  event_id             bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
  canonical_outcome_id bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
  is_live              boolean NOT NULL,
  state                text NOT NULL CHECK (state IN ('open','closed')),
  opened_at            timestamptz NOT NULL,
  opened_seq           bigint NOT NULL,
  closed_at            timestamptz,
  closed_seq           bigint,
  close_reason         text,
  consecutive_below    int NOT NULL DEFAULT 0 CHECK (consecutive_below >= 0),
  threshold_ref        text NOT NULL CHECK (btrim(threshold_ref) <> ''),
  screening_label      text NOT NULL CHECK (screening_label = 'experimental'),
  UNIQUE (id, scope_id),
  FOREIGN KEY (scope_id, is_live) REFERENCES detector_scopes (id, is_live) ON DELETE RESTRICT,
  -- revision 2.1: the outcome must belong to THIS episode's event. Separate FKs to events and
  -- canonical_outcomes permitted an outcome of event B on an episode of event A.
  FOREIGN KEY (canonical_outcome_id, event_id)
    REFERENCES canonical_outcomes (id, event_id) ON DELETE RESTRICT,
  CHECK ((state = 'closed') = (closed_at    IS NOT NULL)),
  CHECK ((state = 'closed') = (closed_seq   IS NOT NULL)),
  CHECK ((state = 'closed') = (close_reason IS NOT NULL)),
  CHECK (closed_at  IS NULL OR closed_at  >= opened_at),
  CHECK (closed_seq IS NULL OR closed_seq >= opened_seq),
  CHECK (close_reason IS NULL
         OR close_reason IN ('below_threshold_three_cycles','scope_finalized'))
);

CREATE UNIQUE INDEX uq_open_episode
  ON episodes (scope_id, event_id, canonical_outcome_id) WHERE state = 'open';

CREATE TABLE episode_revisions (
  episode_id  bigint NOT NULL REFERENCES episodes(id) ON DELETE RESTRICT,
  revision    int    NOT NULL CHECK (revision >= 1),
  created_at  timestamptz NOT NULL,
  created_seq bigint NOT NULL,
  reason      text   NOT NULL CHECK (reason IN ('episode_opened','material_change')),
  policy_ref  text   NOT NULL CHECK (btrim(policy_ref) <> ''),
  statistic   numeric(18,12) NOT NULL,
  PRIMARY KEY (episode_id, revision),
  CHECK ((revision = 1) = (reason = 'episode_opened'))
);
```

The composite FK is revision 2.1's finding 4. `canonical_outcomes` already carries
`UNIQUE (id, event_id)` from `0007`, so the supporting key exists. Verified: an episode on event 1 with an
outcome of event 2 is **refused**; the matching pair is accepted. Without it an episode could be opened
against an outcome that does not belong to the event it names, and every downstream presentation would
inherit the error.

**`state` is a textual column deliberately** — but it is **only half** of what the meta-test needs, and
revision 2.0 overclaimed by treating the two halves as one.

| The meta-test needs | `episodes.state` alone |
| --- | --- |
| a **parser** target: a CHECK on a state column whose quoted literals match the registry | **satisfied.** Verified: PostgreSQL renders `state = ANY (ARRAY['open'::text, 'closed'::text])`, and the meta-test's own regex on that definition returns `{open, closed}` |
| a **driver**: a way to create a row in a given state and advance it | **not satisfied** |

`tests/meta/test_integrity_registry.py:95` is literally
`assert (table, column) == ("collection_sessions", "state"), "add a driver for this machine"`, and the
loop below it calls `rows.new_session(...)`, `rows.advance(...)` and even
`UPDATE {table} SET planned_end = planned_end` — a `collection_sessions` column. Registering
`("episodes","state")` in `STATE_MACHINES` therefore **fails with that exact message**.

**MR-A must extend the driver**, not work around it:

1. a per-machine driver abstraction registered by `(table, column)`, supplying `new(conn, state) -> id`,
   `advance(conn, id, to_state)` and a **no-op touch column** for the terminal-UPDATE check
   (`planned_end` for sessions, `consecutive_below` for episodes);
2. a driver registered for `episodes`;
3. the hardcoded assert replaced by a registry lookup that **still fails** for an unregistered machine —
   the guard is correct and stays;
4. an **omission test** in `test_meta_tests_fail_on_omission.py`: registering a machine with no driver
   must be *seen* to fail. A framework extension that has never been observed to fail protects nothing.

The three `(state = 'closed') = (… IS NOT NULL)` CHECKs stop the two representations disagreeing.

`discrepancies` gains the episode binding, with **no uniqueness on the revision**:

```sql
ALTER TABLE discrepancies
  ADD COLUMN episode_id       bigint NOT NULL,
  ADD COLUMN episode_revision int    NOT NULL CHECK (episode_revision >= 1),
  ADD FOREIGN KEY (episode_id, scope_id)
    REFERENCES episodes (id, scope_id) ON DELETE RESTRICT,
  ADD FOREIGN KEY (episode_id, episode_revision)
    REFERENCES episode_revisions (episode_id, revision) ON DELETE RESTRICT;
```

### 3.6 Episodes close at **scope finalization**, not session seal

Wave 2 runs **capture → seal → derivation → detector**. At seal time no derivation and no detector input
exist, so no episode exists either; and episodes opened during the later detector pass would stay open for
ever. Revision 1.0's `session_sealed` close reason was unreachable.

Closure belongs to the **detector scope**, which is the thing that finishes processing:

```sql
CREATE TABLE detector_scope_finalizations (
  scope_id             bigint PRIMARY KEY REFERENCES detector_scopes(id) ON DELETE RESTRICT,
  finalized_at         timestamptz NOT NULL,
  last_seq_at_finalize bigint NOT NULL CHECK (last_seq_at_finalize >= 0),
  episodes_closed      int NOT NULL CHECK (episodes_closed >= 0)
);
```

The finalizer, in **one transaction**:

1. locks `detector_checkpoints` for the scope `FOR UPDATE`;
2. asserts **no eligible snapshot is unprocessed** — the same anti-join the detector uses must return
   empty;
3. closes every remaining open episode of that scope with `close_reason = 'scope_finalized'`;
4. inserts the finalization row with `last_seq_at_finalize` and the count closed.

`detector_scope_finalizations` is append-only, and **a `detector_inputs` insert for a finalized scope is
refused** by trigger (path `64`). That is what makes the finalizer and the detector mutually exclusive
rather than merely sequential, and criterion **E-10** is the race test.

`scope_finalized` is distinguishable from `below_threshold_three_cycles`: the first means *processing
ended while divergence persisted*, the second means *divergence resolved*. Conflating them would report
resolutions that never happened.

### 3.7 Mutable while open, frozen once closed

Episodes are the schema's **third** mechanism class. A trigger permits UPDATE only while
`state = 'open'`, forbids DELETE, and freezes identity columns
(`id, scope_id, event_id, canonical_outcome_id, opened_at, opened_seq`).

| Mechanism | Used for | Wrong here because |
| --- | --- | --- |
| Append-only trigger | raw capture, detector inputs, `episode_revisions` | an open episode's counter must change |
| Composite FK on a generated column | session and venue chains | the parent must leave `open` while children exist |
| **Close-gated UPDATE trigger** | **episodes** | — |

### 3.8 Migration: deterministic backfill, not an empty-table assumption

Revision 1.0 relied on `discrepancies` being empty. That is true of the one real session but **is not a
migration strategy** — it fails on any developer database and silently depends on luck.

**A safety preflight runs before anything is dropped.** Revision 2.0 went straight to dropping the
immutability trigger, which means a migration against a partially processed *active* scope could finalize
it and invent episode history. The migration **asserts all four of these first, and aborts if any fails**:

| # | Preflight assertion |
| --- | --- |
| P1 | every existing `discrepancies` row maps to a `detector_inputs` row at the same `(scope_id, seq)` **whose `decision` is `qualifying`** |
| P2 | each discrepancy's `event_id` and `canonical_outcome_id` agree with its recorded detector evidence (`detector_input_quotes` / `discrepancy_quotes`) |
| P3 | **no detector worker can write during the backfill**, enforced by a **transaction-scoped advisory lock**, not by row locks — see below |
| P4 | a scope is finalized **only** after the same *"no unprocessed eligible snapshot"* anti-join assertion the normal finalizer uses (§3.6). A scope that fails it is left **unfinalized**, with its episodes open, and the migration records which |

P4 is the one that matters most: without it a scope still mid-processing would be finalized, its open
episodes closed as `scope_finalized`, and the detector then refused further inputs by path `64` — a
correct guard producing a wrong outcome because the migration lied about the scope being done.

**P3 needs global exclusivity, and row locks cannot provide it.** Revision 2.1 said "every scope's
`detector_checkpoints` row is locked `FOR UPDATE`". That blocks workers on **existing** scopes and does
nothing about a worker creating a **new** one after the migration has enumerated rows — and the detector
does exactly that: `app/detector/worker.py` lines 113-127, inside `consume_batch`, insert a
`detector_scopes` row and its `detector_checkpoints` row with `ON CONFLICT DO NOTHING`. A row that does
not exist yet cannot be locked.

The mechanism is a **transaction-scoped PostgreSQL advisory lock** on a single reserved key:

| Actor | Lock | Taken |
| --- | --- | --- |
| the migration | `pg_advisory_xact_lock(<detector key>)` - **exclusive** | first statement of the backfill transaction, before any enumeration |
| every detector entry point (`consume_batch`, and the live-session path) | `pg_advisory_xact_lock_shared(<detector key>)` - **shared** | **before** the `detector_scopes` insert, in the **same** transaction as scope creation and processing |

Verified across two concurrent connections: while the migration holds the exclusive lock, a worker's
shared acquisition **fails** and a second exclusive **fails**; after release the shared acquisition
**succeeds**; and while a worker holds shared, a second worker's shared **succeeds** (workers do not
block each other) while the migration's exclusive **fails**.

Transaction scope matters: the lock releases on commit or rollback, so a crashed migration does not wedge
the detector permanently - which a session-scoped lock, or a maintenance-mode flag in a table, both
would. Maintenance mode was the alternative; it is rejected because it requires an out-of-band step that
can be forgotten, whereas the advisory lock is taken by the code that must not race.

**This makes `worker.py` an MR-A change**, not only a migration change. Path `73` and criterion **E-16**.

`discrepancies` is append-only by trigger, so the migration (running as the **owning** role, which is
what makes it auditable) then:

1. drops `discrepancies_immutable`;
2. **replays `detector_inputs` in `(scope_id, seq)` order** through the §3.3 rules, synthesising episodes
   and revision 1 rows, and assigning `episode_id` / `episode_revision` to each existing discrepancy;
3. finalizes each scope that **passes P4**, closing residual episodes with `scope_finalized`;
4. sets both columns `NOT NULL` and adds the FKs;
5. re-creates `discrepancies_immutable`;
6. asserts no `discrepancies` row has a null episode binding.

The backfill is deterministic because `detector_inputs` **is** the recorded processing order — the
property Wave 2 exists to guarantee. Criterion **E-11** proves it: a synthetic multi-decision history
backfilled offline produces the **same** episodes, revisions and close reasons as processing the same
sequence online.

---

## 4 Feed health

### 4.1 A trigger alone cannot maintain the projection

A trigger on `feed_health_events` runs only on insert. **Elapsed time inserts nothing.** A venue that
stops responding generates no event, so the projection would stay `up` indefinitely and the health view
would report a dead feed as healthy — the feature implemented so that it cannot work.

### 4.2 The model

| Component | Role |
| --- | --- |
| `feed_health_events` | **append-only evidence**: every transition, with `from_state`, `to_state`, `occurred_at`, `reason`, `policy_ref` |
| `feed_health_state` | a **persisted projection**, structurally bound to the exact event it came from |
| **the evaluator** | **time-aware and idempotent**: compares elapsed time against the versioned policy, appends a transition **only on change**, updates the projection **in the same transaction** |

Invoked at four points: **cycle tick, session start, session drain, and dashboard read refresh.** The
read-refresh point is deliberate — a dashboard opened an hour after a session ended must re-evaluate, not
render the last value a worker happened to write.

The application role holds **no `UPDATE`** on `feed_health_state`; it calls the evaluator, which runs as
the owning role (path `56`).

### 4.3 Boundaries — the table is authoritative

```
age <= freshness_seconds                        -> up
freshness_seconds < age <= health_deadline_s    -> degraded
age > health_deadline_seconds                   -> down
no session, or no same-session success yet      -> unknown
```

With the approved policy (`freshness 70`, `health_deadline 140`), the **four boundary cases** are tested
exactly (criterion H-1b): **age = 70 → `up`; age = 70 + ε → `degraded`; age = 140 → `degraded`;
age = 140 + ε → `down`.** Revision 1.0 said "transitions at 70 s and 140 s", which contradicts the
inclusive bounds; the table wins and the tests pin it.

`health_deadline_seconds` is `ceil5(2 × max p95 poll gap + max p95 latency)`, so `down` means *two
consecutive missed polls*, not an arbitrary constant.

### 4.4 `unknown` is a state

Required when there is **no active session**, or no same-session success yet. Never inferred to `up` or
`down`.

> MON-01 — … When current health cannot reliably be determined, EDGEWISE shall report unknown rather than
> infer a healthy or down state.

**A new session starts `unknown`; a prior session's `down` must not leak.** The evaluator forces `unknown`
with `reason = 'session_boundary_reset'` whenever the session binding changes.

### 4.5 Two verified traps

**The latch.** The evaluator's no-change path updates `evaluated_at` and the window counts. **It must also
persist `session_id`.** If it does not, a session-boundary reset to `unknown` never completes: the next
evaluation reads a stale `session_id`, concludes the session changed, and forces `unknown` again — for
ever. Found by probe: the first evaluator run returned `unknown` at all seven steps, including after a
recorded success. Every constraint passes; the only symptom is a permanently blank health view, which in a
demo reads as "not built yet". Criterion **H-2** asserts **recovery to `up`**, not merely that the reset
happened — asserting the reset alone is what the broken version does correctly.

**Stale success across a session boundary.** `last_success_at` surviving a session change lets an old
success make a brand-new session look healthy. So the evaluator **clears `last_success_at` on a
session-boundary reset**, and a success is only remembered within the session it belongs to. Criterion
**H-10**.

### 4.6 Definitions — stated, not implied

MON-01 requires the numerator, denominator and rolling window to be documented and versioned. The
numbers live in a **health-policy artefact**, not in code:

| Item | Definition |
| --- | --- |
| **`policy_ref`** | `<policy_id>@<first 12 hex of sha256>` — an artefact **identity and hash**, not an integer version. Matches the existing `threshold_ref` pattern (`wave2-live-policy-v1@b08569f62242`) |
| **Rolling window** | `rejection_window_seconds`, a value **in the artefact**, proposed from measurement and documented in the Quality Plan. Wave 3 supplies the mechanism and a provisional value with its derivation; it does not invent one |
| **Attempt denominator (live)** | terminal `poll_attempt_results` in the window **plus** in-flight attempts older than `health_deadline_seconds`. In-flight attempts **younger** than the deadline are excluded from **both** numerator and denominator — they are pending, not failed |
| **Attempt denominator (after seal)** | terminal results **plus `no_result_at_seal`** — the Wave 2 §9 formula, computed by `session_capture_counts` |
| **Failure numerator** | non-`ok` results **plus `no_result_at_seal`** plus overdue in-flight attempts |
| **`rejection_rate`** (the contract field) | the **observation-rejection** rate — see §4.6a for its source query, time basis and persistence. **Not** the attempt-failure rate, which is carried by `attempts_in_window` / `failures_in_window` |
| **Same-session success** | a success is only counted while `session_id` matches; `last_success_at` is cleared on a session boundary (§4.5) |

Zero denominator ⇒ **unavailable with count zero, never 0%** — enforced structurally.

### 4.6a `rejection_rate` — source query, time basis, and persistence

Revision 2.0 distinguished this rate from the attempt-failure rate but never said where it comes from,
while the DDL stored only attempt counts. A rate with no stored numerator and denominator cannot be
audited, and two call sites would compute it differently.

**Source.** The derived layer's market-level accounting for that venue, which Wave 2 already records:

```sql
-- for one venue, one session, over the window ending at :evaluated_at
WITH w AS (
  SELECT md.status
    FROM market_derivations md
    JOIN poll_responses  pr ON pr.id = md.poll_response_id
    JOIN session_derivations sd ON sd.id = md.derivation_id
   WHERE md.venue_id = :venue_id
     AND sd.session_id = :session_id
     AND pr.received_at >  :evaluated_at - make_interval(secs => :rejection_window_seconds)
     AND pr.received_at <= :evaluated_at
)
SELECT count(*)                                          AS markets_parsed_in_window,
       count(*) FILTER (WHERE status = 'excluded')       AS markets_rejected_in_window
  FROM w;
```

**Time basis** is the raw response's `received_at`, **not** `evaluated_at` or the derivation's
`processed_at`: the window is "what the venue sent us recently", and derivation may run much later for a
batch-derived session. Using `processed_at` would make a whole sealed session's markets land in one
window.

**Granularity — a recorded divergence.** Build Plan §10 states the rate as *"quotes rejected or
quarantined ÷ quotes parsed from accepted responses"*. The derived layer records exclusion at **market**
level (`market_derivations`), not per outcome: a market excluded as `incomplete_outcome_set` produces no
`outcome_quotes` rows at all, so a quote-level denominator is not recoverable from stored evidence
without adding per-outcome enumeration to the Wave 2 layer. Wave 3 therefore computes the rate at
**market granularity** and **records the divergence from §10's wording** as a controlled note for the
Quality Plan, rather than either inventing a quote-level count or silently reporting a different number
under the same name. The field's meaning is stated on the dashboard.

**Persistence.** The numerator and denominator are stored beside the rate, and a CHECK ties them:

```sql
  markets_parsed_in_window   int NOT NULL CHECK (markets_parsed_in_window   >= 0),
  markets_rejected_in_window int NOT NULL CHECK (markets_rejected_in_window >= 0),
  rejection_rate             numeric(6,5),
  CHECK (markets_rejected_in_window <= markets_parsed_in_window),
  CHECK ((markets_parsed_in_window = 0) = (rejection_rate IS NULL)),
  CHECK (rejection_rate IS NULL
         OR rejection_rate = round(markets_rejected_in_window::numeric
                                   / markets_parsed_in_window, 5))
```

Verified: a rate that disagrees with its own numerator and denominator is **refused**; zero parsed with a
non-null rate is **refused**; zero parsed with a null rate is **accepted** — unavailable, not 0%.
MON-01's numerator, denominator and window are therefore all three persisted and auditable per row,
which is what "document and version" needs in order to be checkable.

### 4.7 Verified DDL

```sql
CREATE TABLE feed_health_events (
  id          bigserial PRIMARY KEY,
  venue_id    bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
  session_id  bigint REFERENCES collection_sessions(id) ON DELETE RESTRICT,
  from_state  text,
  to_state    text NOT NULL CHECK (to_state IN ('up','degraded','down','unknown')),
  occurred_at timestamptz NOT NULL,
  reason      text NOT NULL CHECK (reason IN
                ('first_evaluation','session_boundary_reset','elapsed_time',
                 'success_observed','session_drained','policy_change')),
  policy_ref  text NOT NULL CHECK (policy_ref ~ '^[a-z0-9-]+@[0-9a-f]{12}$'),
  UNIQUE (id, venue_id, to_state, policy_ref),
  CHECK (from_state IS NULL OR from_state IN ('up','degraded','down','unknown')),
  -- revision 2.1: a POLICY change may carry from_state = to_state. Nothing else may.
  CHECK (from_state IS DISTINCT FROM to_state OR reason = 'policy_change')
);

CREATE TABLE feed_health_state (
  venue_id           bigint PRIMARY KEY REFERENCES venues(id) ON DELETE RESTRICT,
  session_id         bigint REFERENCES collection_sessions(id) ON DELETE RESTRICT,
  state              text NOT NULL CHECK (state IN ('up','degraded','down','unknown')),
  since              timestamptz NOT NULL,
  evaluated_at       timestamptz NOT NULL,
  last_success_at    timestamptz,
  policy_ref         text NOT NULL,
  attempts_in_window         int NOT NULL CHECK (attempts_in_window >= 0),
  failures_in_window         int NOT NULL CHECK (failures_in_window >= 0),
  markets_parsed_in_window   int NOT NULL CHECK (markets_parsed_in_window   >= 0),
  markets_rejected_in_window int NOT NULL CHECK (markets_rejected_in_window >= 0),
  rejection_window_seconds   int NOT NULL CHECK (rejection_window_seconds > 0),
  rejection_rate             numeric(6,5)
                               CHECK (rejection_rate IS NULL
                                      OR (rejection_rate >= 0 AND rejection_rate <= 1)),
  last_event_id      bigint NOT NULL,
  CHECK (failures_in_window <= attempts_in_window),
  CHECK (markets_rejected_in_window <= markets_parsed_in_window),
  CHECK ((markets_parsed_in_window = 0) = (rejection_rate IS NULL)),
  CHECK (rejection_rate IS NULL
         OR rejection_rate = round(markets_rejected_in_window::numeric
                                   / markets_parsed_in_window, 5)),
  CHECK (session_id IS NOT NULL OR state = 'unknown'),
  CHECK (last_success_at IS NULL OR session_id IS NOT NULL),
  CHECK (evaluated_at >= since),
  -- the projection must agree with the exact event it names, on venue, state AND policy
  FOREIGN KEY (last_event_id, venue_id, state, policy_ref)
    REFERENCES feed_health_events (id, venue_id, to_state, policy_ref) ON DELETE RESTRICT
);
```

The four-column FK is finding 5's fix. Revision 1.0's `last_event_id REFERENCES feed_health_events(id)`
allowed the projection to cite **another venue's** event, or an event with a different state or policy.
Verified: a projection naming another venue's event is refused; a projection whose `state` or
`policy_ref` disagrees with its named event is refused.

**The `policy_change` exception resolves a contradiction between those two mechanisms.** Revision 2.0
listed `policy_change` as an event reason *and* forbade `from_state = to_state` *and* required the
projection's `policy_ref` to match an existing event. A policy can change without changing health state —
and then no event could be written, so the projection could never adopt the new `policy_ref`. The policy
change was unrecordable.

Of the two resolutions, permitting a same-state event **only** when `reason = 'policy_change'` is chosen
over a separate policy-binding relation: it is one CHECK clause rather than a new table and FK chain, and
it keeps one append-only log as the single health history. Verified: a same-state `elapsed_time` event is
**refused**; a same-state `policy_change` event is **accepted**; and the projection then follows the new
`policy_ref` through that event. **H-7 is revised accordingly** — "real transitions only, except a
`policy_change` event, which may carry `from_state = to_state`" — and both halves are tested.

### 4.8 No health-contract change is needed

Verified: `VenueHealth` already declares `state: enum [up, degraded, down, unknown]`, nullable
`rejection_rate` bounded 0–1, nullable `last_success_at`, and `recent_events`. Wave 3 widens
`feed_health_reader` from `Literal["fixture"]` to `Literal["fixture","postgres"]` — a configuration
change.

---

## 5 The third venue — a P0 decision

B13 settled **two** providers for Wave 2 and said so in terms:

> **B13 — providers.** Wave 2 uses **two** prediction-market providers only. No Wave 2 evidence or demo
> claims three venues; SCAL-01/PERF-02 stay `foundation`.

Scoped to Wave 2. Wave 3 must close it, one of exactly two ways:

| Outcome | Requires |
| --- | --- |
| **A — integrate** | a third independent comparable venue: public terms permitting academic collection, event overlap with the FOMC scope, settlement equivalence shown manually, a **distinct `failure_domain`**, an adapter, a mapping extension at `mapping_version 2`, and a demonstrated three-venue session |
| **B — controlled change** | a raised, reviewed change against **SCAL-01** and **PERF-02** stating that the ≥3-venue commitment is not met, why, and what is claimed instead |

**Neither may be reached by silence.** A two-venue Wave 3 demo with no recorded decision is outcome B
executed without the change request — Build Plan §05's "quiet descope".

**The outcome changes the resilience criterion** (§7, R-1). With two venues, dropping one leaves **one**,
and cross-venue detection cannot continue by definition. So R-1 is outcome-dependent and both forms are
specified.

---

## 6 Coverage diagnosis — four hypotheses, tested separately

`insufficient_coverage` was 30 of 48. **Hypotheses to test, not conclusions.** Each is measured
independently against the **sealed** Wave 2 session — no new provider calls.

| # | Hypothesis | Measurement |
| --- | --- | --- |
| **C-H1** | Timestamp basis — Kalshi books carry **no** provider timestamp, Polymarket does | per-venue `has_provider_ts` counts; `ordering_basis` distribution; how many exclusions involve a mixed pair |
| **C-H2** | Alignment window — 15 s against a 30 s cadence may rarely admit two venues | pairwise `received_ts` and `provider_ts` deltas per `(event, outcome)`; fraction inside 15 s; sensitivity at 15/20/30/45 s **reported, not adopted** |
| **C-H3** | Incomplete books — the 10 `incomplete_outcome_set` exclusions remove one side | which venue and bracket each came from; whether they cluster on one venue |
| **C-H4** | Snapshot cadence asymmetry — Polymarket **30 snapshots from 10 responses**, Kalshi **18 from 28** | snapshots per response per venue; whether it is batch shape or lost markets |

**No tuning in Wave 3.** Alignment and freshness are B2 values approved on measurement; a change needs the
same review. The diagnosis produces evidence for that review, not a new constant.

---

## 7 B7 — the methodology gate, independent

**Implementation does not change.** `cross-venue-range-v1` stays exactly as Wave 2 ships it, with
`screening_label = 'experimental'` and the provisional 0.05 reference. Swapping it would invalidate the
Wave 2 evidence and the real session's 48 recorded decisions.

**The decision is Wave 3 scope.** B7 must produce: the statistic for release (and the stated divergence
from Build Plan §13's clipped log-odds either way); the clipping epsilon and out-of-domain routing to
DET-03; the calibration procedure, its data and freeze point; the FDR family and what multiplicity is
corrected over; and the rule that retires `experimental`, with the evidence that earns it.

**Nothing in Wave 3 claims validated significance.** DET-01, DET-03 and DET-05 stay `foundation`.

---

## 8 Dashboard, contract amendment, and the rehearsed demo

### 8.1 The discrepancy contract must change — B18

Verified: `DiscrepancySummary` and `DiscrepancyDetail` carry
`id, event, outcome, venues, divergence, observed_at, explanation_state, classification`
(+ `attribution`, `metadata`), plus B15's `screening_label` and `threshold_ref`. **There is no episode id,
no revision, no open/closed status, no close reason, and no replay/live mode.** An episode-level feed
cannot be served without inventing fields.

Raised as **B18**, a controlled amendment landing **before** the dashboard work, with everything moving
together in one MR: **OpenAPI, fixtures, `scripts/check_contract.py`, the API reader models, the frontend
types, and the rendering tests.** A contract change whose fixtures lag is how a reader swap passes its own
test and breaks the UI.

Fields added: `episode_id`, `episode_revision`, `episode_state` (`open`/`closed`), `episode_close_reason`
(nullable), `episode_opened_at`, `revision_count`, and `mode` (`live`/`replay`). `mode` is BR-08's
requirement made explicit in the payload rather than inferred by the client.

### 8.2 What Wave 3 adds to the dashboard

The Postgres-backed feed, report and session screens landed in Wave 2. Wave 3's work is:

| Item | Change |
| --- | --- |
| Episode-level feed and report | the feed lists **episodes**; the report shows the episode, its revisions and per-revision provenance |
| Persisted feed health | the Postgres health reader and the history behind `recent_events` |
| `unknown` and unavailable display | `unknown` between sessions; `degraded`/`down`; `rejection_rate` **unavailable** rather than 0% |
| Replay versus live | driven by `mode`; a replay record is never presented as live (BR-08, PROC-03) |
| Experimental screening | retained everywhere (§7) |

### 8.3 The demo is a deliverable with acceptance criteria

The script is tracked at `docs/testing/WAVE-03-DEMO-SCRIPT.md`. These are **criteria, not preparation**:

| # | Criterion |
| --- | --- |
| **S-1** | Every step in order, with **the expected on-screen result of each** |
| **S-2** | A **time budget** per step, and a stated total |
| **S-3** | A named **driver** and a named fallback driver |
| **S-4** | A **fallback for every step**, and for the qualifying-discrepancy step specifically (§8.4) |
| **S-5** | A **dry run on a machine that is not the author's**, from a clean clone, recorded with date, machine and outcome |
| **S-6** | The dry run **repeated after the last code change** in the wave |
| **S-7** | The script matches the **selected third-venue outcome** (§5): a two-venue script must not narrate three |

S-5 exists because Wave 1 shipped a P0 CORS failure that meant no browser on a fresh clone could call the
API, while the acceptance record said the frontend worked.

### 8.4 The qualifying discrepancy is not a live pass condition

The real session produced **zero** qualifying discrepancies.

| Must hold | How |
| --- | --- |
| A qualifying discrepancy with episode provenance and the label | **E-6/E-7 on recorded fixtures.** Deterministic. **Mandatory** |
| Live venues ingest, derive, and the detector records a decision per snapshot | the live step. **Any** of the four decisions counts |
| A qualifying discrepancy is *demonstrated* | the live step if one occurs; otherwise a **clearly labelled replay** |

A criterion that can fail while everything works is a wager on market behaviour, and the predictable
response to failing it an hour before a demo is to loosen the threshold until something fires.

---

## 9 Integrity paths added

Wave 2 ended at 49 entries, highest numeric id **50**.

| Path | Operation refused | Mechanism | Race |
| --- | --- | --- | --- |
| `51` | a second **open** episode for one `(scope, event, outcome)` | CONSTRAINT (partial unique index) | no |
| `52` | UPDATE an episode whose `state = 'closed'` | TRIGGER (close-gated) | **yes** |
| `53` | DELETE any episode | TRIGGER | no |
| `54` | UPDATE an episode's identity columns | TRIGGER | no |
| `55` | INSERT a `discrepancy` whose episode belongs to another scope | CONSTRAINT | no |
| `56` | UPDATE `feed_health_state` as the application role | PRIVILEGE | no |
| `57` | UPDATE/DELETE `feed_health_events` | TRIGGER (append-only) | no |
| `58` | a `feed_health_events` row whose `from_state` equals its `to_state` **and whose reason is not `policy_change`** | CONSTRAINT | no |
| `59` | a projection row with no session and a state other than `unknown` | CONSTRAINT | no |
| `60` | a projection row with zero attempts and a non-null rate, or attempts and a null rate | CONSTRAINT | no |
| `61` | an episode whose `state` disagrees with `closed_at`, `closed_seq` or `close_reason`, or an unlisted reason | CONSTRAINT | no |
| `62` | an episode on a replay scope claiming `is_live`, or the converse | CONSTRAINT (composite FK) | no |
| `63` | concurrent evaluators producing two transitions for one venue at one instant | LOCK | **yes** |
| `64` | INSERT a `detector_inputs` row for a **finalized** scope | TRIGGER | **yes** |
| `65` | UPDATE/DELETE `episode_revisions` or `detector_scope_finalizations` | TRIGGER (append-only) | no |
| `66` | `episode_revisions` revision 1 not `episode_opened`, or revision > 1 claiming `episode_opened` | CONSTRAINT | no |
| `67` | a `discrepancy` naming a revision that does not exist | CONSTRAINT (composite FK) | no |
| `68` | a projection naming another venue's event, or one whose state or policy disagrees | CONSTRAINT (4-column FK) | no |
| `69` | a projection remembering a success with no session | CONSTRAINT | no |
| `70` | an `episodes` row whose `canonical_outcome_id` belongs to a different `event_id` | CONSTRAINT (composite FK) | no |
| `71` | a `rejection_rate` that does not equal its own stored numerator ÷ denominator | CONSTRAINT | no |
| `72` | a projection with zero markets parsed and a non-null `rejection_rate`, or markets parsed and a null rate | CONSTRAINT | no |
| `73` | create a `detector_scopes` row, or process a batch, while the migration holds the exclusive detector advisory lock | LOCK | **yes** |

`episodes` becomes the registry's **third state machine**, with `closed` terminal and an entry
precondition on closing.

---

## 10 Acceptance criteria

### Episodes

| # | Criterion | Evidence |
| --- | --- | --- |
| **E-1** | `insufficient_coverage` **does not close** an open episode and leaves `consecutive_below` unchanged | two `no_discrepancy`, then an `insufficient_coverage`, then a third `no_discrepancy`: closes on the **third comparable** decision, not the third decision |
| **E-2** | `detection_error` likewise | same shape |
| **E-3** | **Three comparable below-threshold decisions close** it with `below_threshold_three_cycles` | closed at 3, open at 2 |
| **E-4** | A later `qualifying` decision after a close **opens a new episode**; nothing transitions `closed → open` | `opened_seq` asserted; a `closed → open` UPDATE refused (path `52`) |
| **E-5** | **Many qualifying discrepancies share one revision**; the detector creates **no** second revision without a B17 rule | three qualifying decisions → one `episode_revisions` row, three `discrepancies` rows |
| **E-6** | A qualifying discrepancy carries its episode and an existing revision | positive plus a nonexistent-revision refusal (path `67`) at a **fresh** `seq` |
| **E-7** | **Replay and live process the same stored sequence into identical episode transitions** | re-derive the sealed Wave 2 session in a replay scope; assert the same ordered opens, revisions and closes |
| **E-8** | Paths `51`–`55`, `61`, `62`, `65`–`67` each refuse **and** the permitted case is accepted | refusal/acceptance pairs, each asserting *which* constraint rejected it |
| **E-9** | Scope finalization closes residual episodes with `scope_finalized`, after asserting nothing eligible is unprocessed | positive, plus refusal when an unprocessed snapshot remains |
| **E-10** | **Finalizer versus detector race**: a `detector_inputs` insert for a finalized scope is refused; concurrent finalize and claim yield one outcome | race test (path `64`) |
| **E-11** | **Backfill parity**: a synthetic multi-decision history backfilled offline produces the same episodes, revisions and close reasons as online processing | the §3.8 migration against a seeded history |
| **E-12** | The state-machine meta-test reads `episodes.state` and matches the registry | meta-test run; the registry's states equal the CHECK literals |
| **E-13** | The meta-test **driver is extended**: a per-machine driver registry, a driver for `episodes`, the lookup still failing for an unregistered machine, and an **omission test proving the extension fails when a machine has no driver** | the driver registry plus the new case in `test_meta_tests_fail_on_omission.py` |
| **E-14** | An episode whose outcome belongs to a different event is refused; the matching pair accepted (path `70`) | pair |
| **E-15** | **Backfill preflight**: each of P1–P4 of §3.8 aborts the migration when violated, and the migration proceeds when all four hold | five tests; P4's case leaves the scope **unfinalized** with its episodes open |
| **E-16** | **A new scope cannot appear during the backfill.** With the migration holding the exclusive advisory lock, a concurrent `consume_batch` blocks before creating a scope; after release it proceeds; two workers do not block each other (path `73`) | concurrency test on two connections, asserting the scope count is unchanged while the lock is held and that the worker succeeds after it |

### Feed health

| # | Criterion | Evidence |
| --- | --- | --- |
| **H-1** | **With no event after a failed feed, the state still transitions `up → degraded → down`** | evaluator on a frozen clock (`time-machine`), no inserts between steps |
| **H-1b** | **The four boundary cases**: 70 → `up`; 70+ε → `degraded`; 140 → `degraded`; 140+ε → `down` | four tests |
| **H-2** | A new session starts `unknown`, **and the venue recovers to `up`** on the next success | the §4.5 latch regression |
| **H-3** | The evaluator is **idempotent**: a second evaluation at the same instant writes no second event | event count across repeated calls |
| **H-4** | Invoked at all four points, including **read refresh** re-evaluating a stale projection | one test per point |
| **H-5** | Zero attempts reports **unavailable with count zero**, never 0% | SQL and API |
| **H-6** | The application role cannot UPDATE `feed_health_state`; the evaluator can (path `56`) | both directions |
| **H-7** | `feed_health_events` is append-only and records **real transitions only, except a `policy_change` event, which may carry `from_state = to_state`** (paths `57`, `58`) | a same-state `elapsed_time` event refused; a same-state `policy_change` event accepted; the projection then adopting the new `policy_ref` through it |
| **H-8** | `policy_ref` carries **id and hash**, is stored on every row, and a policy change does not reinterpret history | two-policy test; the regex CHECK |
| **H-9** | `feed_health_reader` accepts `postgres`; output validates against `VenueHealth` **unchanged** | reader-swap parity; contract test unchanged |
| **H-10** | **A stale success does not survive a session boundary** — `last_success_at` is cleared, and a brand-new session cannot read `up` from an old success | integration test, plus path `69` |
| **H-11** | The §4.6 definitions are implemented as written: in-flight attempts younger than the deadline are in **neither** numerator nor denominator; `no_result_at_seal` counts as a failure after seal | SQL tests per row of the table |
| **H-13** | **`rejection_rate` matches §4.6a's source query exactly**, on the `received_at` time basis, with its numerator and denominator persisted and self-consistent (paths `71`, `72`) | a fixture with known market exclusions; the stored rate compared against the query; `processed_at` shown to give a **different** answer, so the basis is pinned deliberately |
| **H-14** | The market-granularity divergence from Build Plan §10's "quotes" wording is **recorded**, and the dashboard states the field's meaning | the controlled note plus a UI copy test |
| **H-12** | Paths `59`, `60`, `63`, `68` refuse and their permitted cases are accepted | pairs; `63` is a race test |

### Resilience — outcome-dependent

| # | Criterion | Evidence |
| --- | --- | --- |
| **R-1a** | *(outcome A only)* A dropped feed leaves the **surviving comparable pair able to detect** | fault injection with three venues; one disabled; its health reaches `down`; the remaining two continue producing decisions |
| **R-1b** | *(outcome B only)* A dropped feed produces the **correct health transition, no false discrepancy, and an honest `insufficient_coverage`** | fault injection with two venues; assert `down`, assert **zero** discrepancies in the window, assert the decision is `insufficient_coverage` with its reason |
| **R-2** | The health transition is **visible on the dashboard**, not only in the database | UI test against the Postgres reader |
| **R-3** | PROC-01 isolation holds for the full approved venue set | extension of Wave 2's B-3 |

**R-1b is a stronger test of VAL-02 and DET-01 than R-1a**, because the tempting failure is to emit a
discrepancy from one venue's movement alone.

### Third venue, coverage, B7, contract, demo

| # | Criterion | Evidence |
| --- | --- | --- |
| **V-1** | §5 closed as **A or B**, recorded in `DECISIONS.md` with evidence | if A, a demonstrated three-venue session; if B, the raised change against SCAL-01 and PERF-02 |
| **V-2** | No test, report, dashboard or demo claims three venues unless A closed | lint plus a review of the demo script |
| **C-1** | C-H1…C-H4 each measured independently with its number recorded | four reports; **no tuning change applied** |
| **C-2** | The alignment sensitivity sweep is **reported, not adopted** | the report plus the absence of a constant change |
| **B17-1** | The **episode revision material-change policy** is recorded, or explicitly deferred with the consequence that exactly one revision per episode exists | `DECISIONS.md` B17 |
| **B18-1** | The discrepancy contract amendment lands **before** the dashboard work, with OpenAPI, fixtures, contract checker, reader models, frontend types and rendering tests **in one MR** | `check_contract.py` asserts every new field; fixture and UI tests updated |
| **B7-1** | The B7 decision record exists with all five items of §7 | `DECISIONS.md` |
| **B7-2** | `cross-venue-range-v1` **unchanged**; every surface still carries `experimental` | diff plus a C-6-style lint |
| Demo | **S-1** to **S-7** of §8.3 | the tracked script and the recorded dry run |
| **G-1** | `scripts/check --with-services --with-linux-shutdown` passes with all of Wave 3 merged | attached output |

**E-1, E-7, E-11, H-1 and H-2 are the criteria this wave exists to satisfy.** Each prevents a silent
false report: an episode closing on absent evidence; replay disagreeing with live; a backfill inventing a
history; a dead feed shown as healthy; a health view permanently blank.

---

## 11 Requirement IDs — register before use

`tests/requirements.txt` currently lacks **DET-02**, **BR-05** and **PROC-03**, which this record claims.
**They are added at `foundation` in the first Wave 3 MR, before any test carries their markers** —
requirement collection rejects unknown IDs, so a marker added first fails the run.

| ID | Quoted | Level | Why |
| --- | --- | --- | --- |
| **DET-02** | "Repeated qualifying updates in one discrepancy episode shall follow the versioned update/deduplication policy and shall not create unintended duplicate records. Persistence/publication retries shall reuse a stable discrepancy identity." | `foundation` → candidate | episodes implement it; "the versioned policy" is **B17** |
| **BR-05** | *(source requirement behind VAL-02 and MON-01's unknown rule)* | `foundation` | the `unknown` and zero-denominator rules are implemented; comparability stays B2's |
| **PROC-03** | "Historical outputs shall retain their originating run identifier, remain distinct from live records, and never be displayed as live discrepancies." | `foundation` → candidate | `mode`, `episodes.is_live` and the replay/live labels |
| **MON-01** | "**The Quality Plan shall document and version** the criteria for up, degraded and down, applicable staleness limits, the rejection-rate numerator and denominator, and its rolling time window. When current health cannot reliably be determined, EDGEWISE shall report unknown rather than infer a healthy or down state." | `foundation` → candidate | Wave 3 implements the second sentence and supplies the artefact; the first is a requirement **on the Quality Plan** — Sean's document. Wave 1 got this wrong once by claiming it from code |
| DET-01, DET-03, DET-05 | as in the Wave 2 record | `foundation` | **B7** |
| SCAL-01, PERF-02 | as in the Wave 2 record | `foundation` | until §5 closes as A |
| PROC-01 | as quoted | `foundation` → candidate | promotes with R-3 |
| VAL-02 | as quoted | `foundation` | rules remain B2's |

All other Wave 1 and Wave 2 IDs carry forward at `foundation`. Promotions are tracked edits in the MR
that earns them.

---

## 12 Out of scope — binding

| Deferred | Where |
| --- | --- |
| **The general outbox and notification fan-out** — `outbox_events`, `consumer_effects`, `outbox_dead_letters` | **Phase 12** |
| Explanation transport, `explanation_jobs`, LangGraph, G5a | **Phase 9 / Wave 4** |
| Clerk auth, UC14 provisioning | Phase 10 |
| Backtesting, `backtest_runs`, UC3 | Phase 11 |
| Replacing `cross-venue-range-v1` | after **B7** |
| Alignment or freshness retuning | a **B2 revision** on §6's evidence |

**Redis, precisely.** Wave 3 may add a **detector or read projection only**, and only if a measured need
exists — Build Plan §05: "projection added only after a measured need". If added it must be **derived**
from committed Postgres state, with a **recovery test** (lost and rebuilt) and a **parity test**
(projection and Postgres agree). **No notification or explanation transport.** If no measured need
appears, Wave 3 adds no Redis code — the expected outcome.

---

## 13 What has been verified against PostgreSQL 16

Probed before this record was written; each negative case on a **fresh** parent row.

| Checked | Result |
| --- | --- |
| At most one **open** episode per `(scope, event, outcome)` | **refused**; a **new** episode after close **accepted** |
| UPDATE a closed episode; DELETE an episode; decrease a counter | **refused**; final table state confirms none took effect |
| `state` disagreeing with `closed_at` | **refused** |
| **The meta-test's own regex applied to the rendered CHECK** | returns `{open, closed}` — the existing framework **does** read `episodes.state` |
| Three qualifying discrepancies sharing **one** revision | **accepted** — 3 rows on revision 1 |
| Revision 1 claiming `material_change`; revision 2 claiming `episode_opened` | both **refused** |
| A discrepancy naming a nonexistent revision, **at a fresh `seq`** | **refused on the revision FK** |
| `detector_inputs` after finalization | **refused** — confirmed by count (3 inputs, 4th rejected) |
| A replay-scope episode claiming `is_live` | **refused** on `(scope_id, is_live)` |
| A discrepancy citing another scope's episode | **refused** on `(episode_id, scope_id)` |
| **`up → degraded → down` with no event inserted between steps** | **transitions correctly from elapsed time alone** |
| Evaluator idempotence | 7 evaluations → **5** events |
| New session → `unknown`, then recovery to `up` | **works** — only after the §4.5 session-binding fix |
| The §4.5 latch | **reproduced**: before the fix, `unknown` at every step including after a success |
| No-op transition; mutating the event log | both **refused** |
| Projection citing **another venue's** event | **refused** on the 4-column FK |
| Projection whose `state` or `policy_ref` disagrees with its event | both **refused** |
| Projection remembering a success with **no session** | **refused** |
| Zero attempts with `rejection_rate = 0` | **refused** |
| An episode whose outcome belongs to a **different event** | **refused** on `(canonical_outcome_id, event_id)`; the matching pair **accepted** |
| Same-state `elapsed_time` event; same-state `policy_change` event | **refused**; **accepted**, and the projection then adopts the new `policy_ref` |
| `rejection_rate` disagreeing with its own numerator/denominator; zero parsed with a rate; zero parsed with a null rate | **refused**; **refused**; **accepted** |
| **Advisory lock, two concurrent connections** | migration exclusive held: worker shared **fails**, second exclusive **fails**. After release: shared **succeeds**. Worker shared held: second worker shared **succeeds**, migration exclusive **fails** |

**Not yet verified, and therefore still claims:** path `56`'s privilege split, path `63`'s concurrent-
evaluator race, path `64`'s finalizer race under concurrency, the backfill parity of E-11, the evaluator's
four invocation points, and the end-to-end behaviour of E-16 once `worker.py` takes the shared lock - the
lock *semantics* are verified, the detector's use of them is not yet written.

**Five probes in this session were themselves wrong**, all the same way: the negative case failed on a
*different* constraint than the one under test, or on a broken fixture. Two were masked by a reused key
(`UNIQUE (scope_id, seq)` twice), one by a reused primary key, one by a column/value mismatch, one by a
query that did not match PostgreSQL's rendered form. **A negative test that fails for the wrong reason is
not evidence**, and a suite of them is worse than none. Hence: every rejection test is written as a
**pair**, refusal and acceptance together, on a **fresh** parent row, asserting *which* constraint
rejected it.

---

## 14 Merge requests — four, as a dependency graph

Eight was too many for the review capacity this wave has. Four coherent MRs, the first three developed in
parallel from `fix/wave2-detector-ordering`, the fourth combining their reviewed results.

```
                    fix/wave2-detector-ordering
                      │        │        │
        ┌─────────────┘        │        └─────────────┐
   MR-A episodes          MR-B feed-health    MR-C coverage + venue
   + B18 contract         + dashboard health  + third-venue decision
        └─────────────┐        │        ┌─────────────┘
                      MR-D demo + exit (joins reviewed work)
```

| MR | Branch | Contents | Owner | Depends on |
| --- | --- | --- | --- | --- |
| **MR-A** | `feat/wave3-episodes-and-contract` | requirement IDs registered (§11); `episodes`, `episode_revisions`, `detector_scope_finalizations`; the backfill migration **with its P1-P4 preflight**; detector integration; **scope finalization**; the **advisory-lock change to `worker.py`** (§3.8); the **meta-test driver extension** (§3.5); **B18** contract amendment with OpenAPI, fixtures, contract checker, reader models, frontend types and rendering tests; **B17** record; paths `51`-`55`, `61`, `62`, `64`-`67`, `70`, `73`; **E-1 to E-16**, **B17-1**, **B18-1** | Aarnesh | — |
| **MR-B** | `feat/wave3-feed-health` | `feed_health_events`, `feed_health_state`, the evaluator; the health-policy artefact; Postgres reader; **dashboard health view**; fault-injection tests; the `rejection_rate` source query and divergence note (§4.6a); paths `56`-`60`, `63`, `68`, `69`, `71`, `72`; **H-1 to H-14**, **H-1b**, **R-1a**, **R-1b**, R-2 | Jun Hoa | approved health-policy artefact |
| **MR-C** | `feat/wave3-coverage-and-venue-decision` | C-H1 to C-H4 against the sealed session; the third-venue spike; **V-1 closed as A or B**; C-1, C-2, V-1, V-2, R-3 | Jun Hoa + Aarnesh | — |
| **MR-D** | `chore/wave3-demo-exit` | the rehearsed demo script and dry run; **B7** methodology record; episode-level feed and report presentation; exit evidence, level promotions, lessons; **S-1 to S-7**, B7-1, B7-2, G-1 | Aarnesh + Bernard | MR-A, MR-B, MR-C reviewed |

**Two ordering constraints inside MRs**, both cases where the test is the specification:

- in MR-A, **E-1 and E-7 are written before the detector integration**;
- in MR-B, **H-1 and H-2 are written before the evaluator**.

A regression test for a known fault, written afterwards, tests the implementation's idea of the fault.

Each MR links its backlog item and requirement IDs, names the gate or decision it closes, and attaches
`scripts/check` output. Unfinished work stays draft. No self-approval; no merging around a failed check.

**Phase plans are not committed.** This record is the contract.

---

## 15 Exit evidence

Wave 3 is complete when, on the merge commit of MR-D:

1. `scripts/check --with-services --with-linux-shutdown` prints `ALL CHECKS RAN AND PASSED`.
2. The traceability matrix is **full**, not PARTIAL, and every declared level is evidenced.
3. The three meta-tests pass — including the state-machine test now reading `episodes.state` — and their
   negative suite still fails on each introduced omission.
4. Every path in §9 has its rejection test **paired with the acceptance case that proves the refusal was
   the right one**, and every lock-guarded path its race test.
5. **E-1, E-7, E-11, E-16, H-1 and H-2 pass.**
6. **V-1 is closed as A or B** with its evidence, and the demo script matches the outcome (S-7).
7. C-H1…C-H4 each have a recorded number, and no tuning constant changed.
8. **B17** and **B18** are recorded; **B7**'s decision record exists; `cross-venue-range-v1` is unchanged
   and every surface carries `experimental`.
9. The demo script is tracked and its **dry run on another machine** is recorded, dated, after the last
   code change.
10. A mechanical check confirms **every criterion id defined in §10 appears in exactly one MR row in
    §14** - see the standing lesson in §16.

A gate is not claimed without its evidence.

---

## 16 Change log

**2.0 — 12 Oct 2026.** Eleven review defects, plus the MR consolidation.

| # | Defect in 1.0 | Fix |
| --- | --- | --- |
| 1 | A revision per qualifying cycle, unique on `discrepancies`, with Phase 9 billing one explanation per revision — contradicting the plan's own "one or two revisions" cost claim | §3.2: immutable `episode_revisions`; revision 1 at open; further revisions **only** under a versioned material-change policy (**B17**); **many discrepancies may share a revision**; uniqueness moved to `episode_revisions (episode_id, revision)`. Criterion E-5 |
| 2 | "Session seal closes open episodes" — **unreachable**, because Wave 2 runs capture → seal → derive → detect, so no episode exists at seal | §3.6: closure at **detector scope finalization**, with `detector_scope_finalizations`, a lock-and-assert finalizer, `close_reason = 'scope_finalized'`, path `64` and the race test E-10 |
| 3 | "Reopen works" wording | §3.4: a closed episode is immutable; a later qualifying decision creates a **new episode**. "Reopen" removed throughout |
| 4 | `DiscrepancySummary`/`Detail` carry no episode id, revision, state, close reason or replay/live mode | §8.1: **B18**, a controlled amendment landing before the dashboard work, with OpenAPI, fixtures, contract checker, reader models, frontend types and rendering tests **in one MR**. Criterion B18-1 |
| 5 | `last_event_id` could cite another venue's event; window, denominators, policy identity and same-session success all undefined | §4.7: a **4-column FK** binding the projection to its event on venue, state and policy. §4.6: window, live and post-seal denominators, failure numerator including `no_result_at_seal` and overdue in-flight, `policy_ref` as **id@hash**, and `last_success_at` cleared on a session boundary. Criteria H-8, H-10, H-11; paths `68`, `69` |
| 6 | The boundary table and H-1 contradicted each other | §4.3: the table is authoritative; **H-1b** tests 70 → `up`, 70+ε → `degraded`, 140 → `degraded`, 140+ε → `down` |
| 7 | Claimed the state-machine meta-test applies "without new machinery" — it reads a CHECK on a **state column**, which `episodes` did not have | §3.5: `episodes` carries a textual `state` column with three CHECKs tying it to `closed_at`/`closed_seq`/`close_reason`. **Verified**: the meta-test's own regex on the rendered CHECK returns `{open, closed}`. The claim is now true because the schema changed, not because it was asserted. Criterion E-12 |
| 8 | R-1 assumed a surviving comparable pair — impossible under outcome B, where dropping one of two leaves one | §7: **R-1a** (outcome A) and **R-1b** (outcome B — correct health transition, **no false discrepancy**, honest `insufficient_coverage`). S-7 makes the demo script follow the outcome |
| 9 | Relied on `discrepancies` being empty | §3.8: a **deterministic backfill** replaying `detector_inputs` in recorded order as the owning role, with the immutability trigger dropped and re-created, and **E-11 backfill-parity** against online processing |
| 10 | DET-02, BR-05 and PROC-03 claimed but absent from `tests/requirements.txt` | §11: registered at `foundation` **in the first Wave 3 MR, before any marker uses them** — collection rejects unknown IDs |
| 11 | MR19 described as parallel while stacked after MR18 | §14: a **dependency graph**, consolidated to **four** MRs on Aarnesh's decision — review capacity, not eight stacked branches |

Reaffirmed unchanged: `insufficient_coverage` and `detection_error` never advance the close counter;
health evaluated from elapsed time; labelled replay for the demo's qualifying discrepancy; the coverage
diagnosis measurement-led with no tuning; Redis optional and not a dependency; the third venue a forced
A-or-B decision.

**2.1 — 12 Oct 2026.** Four corrections and one definition tightened. All five probed.

| # | Defect in 2.0 | Fix |
| --- | --- | --- |
| 1 | Episode state-machine support was **not** automatic. The textual `state` column satisfies the meta-test's **parser**; the **driver** still admits only `collection_sessions` — `test_integrity_registry.py:95` asserts exactly that, with the message "add a driver for this machine" | §3.5: MR-A extends the driver — a per-machine registry supplying `new`, `advance` and a touch column; a driver for `episodes`; the lookup still failing for an unregistered machine; and an **omission test** proving the extension can fail. Criterion **E-13**. Revision 2.0 conflated parser and driver |
| 2 | A feed-health **policy change was unrecordable**: `policy_change` was a listed reason, yet `from_state IS DISTINCT FROM to_state` forbade a same-state row, while the four-column FK required a matching event before the projection could adopt a new `policy_ref` | §4.7: `CHECK (from_state IS DISTINCT FROM to_state OR reason = 'policy_change')` — one clause, chosen over a separate policy-binding relation, keeping a single append-only history. **H-7 revised** and both halves tested |
| 3 | The backfill dropped the immutability trigger with no preflight, so a partially processed **active** scope could be finalized and given invented history | §3.8: four abort-first assertions — qualifying-input mapping, event/outcome agreement with recorded evidence, checkpoints locked `FOR UPDATE` so no worker can interleave, and finalization **only** behind the normal finalizer's anti-join. A scope failing P4 is left unfinalized. Criterion **E-15** |
| 4 | `episodes` had separate FKs to `events` and `canonical_outcomes`, so an outcome of event B could attach to an episode of event A | §3.5: `FOREIGN KEY (canonical_outcome_id, event_id) REFERENCES canonical_outcomes (id, event_id)`. The supporting `UNIQUE (id, event_id)` already exists in `0007`. Path `70`, criterion **E-14** |
| 5 | `rejection_rate` was distinguished from the attempt-failure rate but had **no named source, no time basis and no stored numerator or denominator** | §4.6a: the exact source query over `market_derivations`; the time basis pinned to the raw response's **`received_at`** rather than `processed_at`; numerator, denominator and window **persisted** with a CHECK tying the rate to them; and the **market-granularity divergence** from Build Plan §10's "quotes" wording recorded rather than papered over. Paths `71`, `72`; criteria **H-13**, **H-14** |

**A sixth probe error, same family.** P4's refused insert consumed a sequence value, so a hardcoded
`last_event_id = 2` pointed at a row that was never created; the projection insert then failed and the
three following assertions ran against **no row**, reporting `UPDATE 0` as though they had been tested.
Re-run with the id looked up rather than assumed, all four behaved. **A negative test can fail for the
wrong reason; a positive test can pass against nothing at all.** Rejection tests in this wave assert the
constraint that fired; acceptance tests assert a row count.

**2.2 - 12 Oct 2026.** Two corrections; no design change beyond the lock mechanism.

| # | Defect in 2.1 | Fix |
| --- | --- | --- |
| 1 | P3 locked **existing** `detector_checkpoints` rows, which cannot stop a worker **creating a new scope** mid-backfill. Confirmed in code: `worker.py` lines 113-127 insert a `detector_scopes` row and its checkpoint inside `consume_batch` with `ON CONFLICT DO NOTHING` - and a row that does not exist cannot be locked | §3.8: a **transaction-scoped advisory lock** on one reserved key - migration exclusive, every detector entry point shared, taken **before** scope creation in the **same** transaction. Semantics verified on two concurrent connections. Transaction scope chosen so a crashed migration cannot wedge the detector; maintenance mode rejected as an out-of-band step that can be forgotten. Path `73`, criterion **E-16**, and `worker.py` becomes an MR-A change |
| 2 | The MR table still said `E-1…E-12` and `H-1…H-12`, omitting E-13 to E-15, H-13 to H-14 and paths `70`-`72` - a delivery-traceability defect that would let a reviewer approve an incomplete implementation | §14: MR-A now reads **E-1 to E-16** with paths `51`-`55`, `61`, `62`, `64`-`67`, `70`, `73`, plus the preflight, the advisory-lock change and the meta-test driver extension; MR-B reads **H-1 to H-14** with paths `56`-`60`, `63`, `68`, `69`, `71`, `72`, plus the `rejection_rate` source query and divergence note |

**The check found eight more gaps than the review did**, on its first run: `B17-1` and `B18-1` (the B17
and B18 *records* were named in MR-A, but not their criterion ids), `H-1b` (a range `H-1 to H-14` cannot
expand to `H-1b`), and `S-2` to `S-6` (MR-D wrote `S-1…S-7` with an ellipsis, which no range expansion
reads). All four MR rows now use explicit `X to Y` ranges and name every irregular id.

**Standing lesson from this review round.** Three times an acceptance-criteria addition has failed to
reach the MR table. Ranges written as `E-1 to E-n` go stale silently every time a criterion is added, and the defect
is invisible because both halves read as correct. Exit evidence item 10 is therefore a **mechanical check
that every criterion id defined in §10 appears in exactly one MR row in §14**, so the table cannot drift
again without the gate failing.
