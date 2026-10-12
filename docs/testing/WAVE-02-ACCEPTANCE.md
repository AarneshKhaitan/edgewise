# Wave 2 acceptance record — ingestion and derivation (Phases 4–6)

Status: **binding once committed and reviewed** — see section 13. Revision **3.4**, 10 Oct 2026.
Owner: Khaitan Aarnesh (Lead Developer). Predecessor: `docs/testing/WAVE-01-ACCEPTANCE.md`.

Revision 3.0 closes four P0 and four P1 defects found in review of 2.0, after 2.0 closed nine from 1.0.
The P0s: canonical identity contradicted mapping versioning, so the "stable" identity changed on every
revision (§3.3, §3.9); provenance could be relabelled across venues while every constraint passed (§3.2);
a detector scope's derivation was mutable and could be repointed (§4.3); and response-level accounting lost
market-level exclusions (§3.7). Every structural fix was probed against PostgreSQL 16 **before** being
written down — §3.14 lists what was verified and what is still a claim.

Revision 3.1 closes three further integrity defects and two reference errors: duplicate **live** detector
scopes were possible because `NULL` run ids compare distinct (§4.3); *"every market was handled"* was
still unprovable without a durable enumeration of the markets actually parsed (§3.7a); and an outcome
membership was not bound to its snapshot's mapped event, so the completeness count could be satisfied by
outcomes of another event (§3.9).

Revision 3.2 closes three more: the read contract has **no truthful value** for a discrepancy with no
explanation job, so D-19 could not have served real data without lying (§4.8); the create-then-lock
sequence hardcoded the live scope and could not initialise a replay one (§4.2); and path `23` and D-6
still described the two-clause completion rule that §3.5 had already grown to five. The change log is
section 14.

This file is the contract. The narrative plan at `docs/design/phases/WAVE-02-ingestion-and-derivation.md`
is working material and is **not committed** (governance note, `docs/quality/DECISIONS.md`). Anything a
merge request must be judged against is here, and it is here *before* the code, for the reason Wave 1
established the hard way: a record written after the implementation documents the implementation rather
than constraining it.

What Wave 2 delivers: **live multi-venue raw capture, an approved mapping and normalisation layer, a
versioned derivation layer, and the thin stateful detector that Lab 3 (week 6) promises.** What it does
not deliver is in section 11, and the exclusions are as binding as the inclusions.

---

## 1 Prerequisites and the gate order

| # | Step | Requires | Owner | Blocks |
| --- | --- | --- | --- | --- |
| 0 | **This record final and circulated for objection** (committed with the first Wave 2 code — §13) | — | Aarnesh → peer + Kelvin | all Wave 2 work, including MR7 |
| 1 | Phase 1 + Wave 1 (G3a) merged to `main` | peer review + Kelvin's approval | Kelvin | **all Wave 2 implementation** |
| 2 | **G1** — venue spike | — | Jun Hoa + Aarnesh | 3, 4, 7 |
| 3 | **B13** — provider quota disposition **and raw polling cadence** | G1 credit + rate-limit measurements | Aarnesh + Aditi | MR8 |
| 4 | **B1** — provider/venue scope and failure domains | G1 overlap + terms evidence | Jun Hoa + Aarnesh | MR8 (`0006` seed) |
| 5 | **G1b-syn** — synthetic capture, fixtures only | G3a | Jun Hoa | G1b-real |
| 6 | **B11** — session-scoped operating model baselined | — | Aditi | G1b-real only |
| 7 | **G1b-real** — live raw capture | G1 + B13 + B1 + B11 + G3a + G1b-syn | Jun Hoa | MR9 real inputs |
| 8 | **G2** — policy sign-off (the §27 dispositions, incl. **B2**) | G1 evidence | Sean + Aditi | MR9, MR10, MR11 |
| 9 | **Derivation + thin detector** — the Lab 3 path | G2 + G1b-real | Aarnesh | Lab 3 |

**Parallelism, stated so it is not inferred.** After G1, **B11 and G2 proceed in parallel**. G1b-real
needs B11 and does *not* need G2 — that is the entire point of the raw-first strategy, and Build Plan §18
says so explicitly. Derivation needs G2. The critical path to Lab 3 is `G1 → G2 → MR9 → MR10 → MR11`,
with `G1 → B11 → G1b-real → MR8` running alongside and joining at MR9.

**G1b-syn does not wait for B11** (step 5 precedes step 6 deliberately). B11's record therefore lands in
**MR8**, where scheduled-session behaviour first appears — not in MR6, which MR7 depends on. Revision 1.0
put B11 in MR6 and thereby blocked synthetic capture on a change it does not need, contradicting its own
step-5 row and Build Plan §18's B11 boundary.

**No step may be claimed before its prerequisite row.** A gate is closed by its evidence, not by the
calendar. If G1 returns measurements that make a later row impossible, the correct action is a change
request, not a redefinition of the gate.

### 1.1 B13 is a scope decision, not a configuration value

The arithmetic is Build Plan §05's and it has not changed: **500 credits/month** on the candidate
aggregator's free tier is about **8.3 active hours/month** at 60-second polling at one credit per request,
and about **17 minutes/month** at the 2-second cycle this plan assumes. Three markets across two regions
is roughly six credits per poll, which cuts the optimistic 60-second allowance to about **83
minutes/month**.

PERF-02 and SCAL-01 both commit to at least three independent venues. SCAL-01 reads:

> SCAL-01 — EDGEWISE shall concurrently ingest and reconcile at least three independent configured venue
> feeds under the defined ingestion workload.

Wave 2 records one of the four §05 dispositions **with the measured credit cost in hand**, and MR8's
provider seed implements exactly the approved one. Until then:

- No test, report or demo claims three venues.
- SCAL-01 and PERF-02 stay **`foundation`** (section 8), reason stated as "unverified, see B13".
- **Two comparable venues is the Wave 2 commitment** (§19 week 6). The third is Wave 3.
- If B13 settles on the two-venue option, that **contradicts PERF-02/SCAL-01 and is a change request**,
  not a quiet descope. The wording is Build Plan §05's and it is retained here deliberately.

### 1.2 B13 also owns the raw polling cadence; B2 owns the comparison windows

Revision 1.0 required adapters to poll at "that provider's **B2 cadence**" while also placing G1b-real
before G2. B2 is approved *at* G2, so the two requirements could not both be met. Build Plan §12's
`cadence_seconds` comment ("per-provider, from B2") carries the same ambiguity.

The split, which MR6 records and G2 confirms:

| Setting | Decided by | Available at | Used for |
| --- | --- | --- | --- |
| Per-provider **polling cadence**, request plan, per-session attempt ceiling | **G1 measurement + B13 quota + B1 scope** | before G1b-real | raw capture |
| **Freshness** limit, **temporal alignment** window, **comparability** rules, **health** deadlines, late-data policy | **B2**, approved at G2 | after G2 | derivation and detection |

Raw capture needs to know how often it may call a provider — a rate-limit and quota question, answerable
from G1 alone. Detection needs to know when two quotes are comparable — a policy question that needs
measured inter-update intervals and a statistical sign-off. Treating both as "B2" is what produced the
contradiction.

**This is a scope clarification to B2, not a reinterpretation of it.** MR6 raises it explicitly for
Sean's and Aditi's confirmation at G2, and flags that Build Plan §12's `cadence_seconds` comment should be
amended to match. Until confirmed, the cadence used by G1b-real is recorded in the **B13** entry with its
measured basis, and no reported detection result depends on it.

---

## 2 What Wave 2 adds to the schema

Wave 1 left five relations: `collection_sessions`, `providers` (**empty — seeding deferred by design**),
`poll_attempts`, `poll_attempt_results`, `poll_responses`, plus the `session_capture_counts` view. Wave 2
adds nineteen, in five migrations, each individually gated.

| Migration | Contents | Gate | MR |
| --- | --- | --- | --- |
| `0006_venues_and_seed` | `venues`; `poll_attempts.venue_id`; `poll_responses.venue_id`; the approved `providers` + `venues` rows | **B1 + B13** | MR8 |
| `0007_mapping_layer` | `events`, `canonical_outcomes`, `provider_markets`, `venue_outcome_map` | **G2** | MR9 |
| `0008_derivation_layer` | `session_derivations`, `response_derivations`, **`response_markets`**, **`market_derivations`**, `market_snapshots`, `venue_observations`, `outcome_quotes`, `derived_quotes`, `quote_confirmations` | **G2** | MR10 |
| `0009_derivation_guards` | the triggers, locks and freezes of section 5 | — | MR10 |
| `0010_detector_state` | **`detector_scopes`**, `detector_inputs`, `detector_checkpoints`, `discrepancies`, `discrepancy_quotes` | **G2 + B7/B9 labelling** | MR11 |

Privilege grants for every new relation are added **in the migration that creates it**, not in a trailing
catch-up migration. Wave 1's `0005` established the split; a new relation nobody granted on is a relation
the application role cannot write, and the coverage meta-test (section 6) is what catches it.

### 2.1 `providers` is seeded under change control

`providers` shipped empty in Wave 1 on purpose: a row in it asserts that a venue has been cleared on
terms, quota and independence, and Wave 1 held none of that evidence. `0006` is the first migration whose
*content* is a decision rather than a structure, so:

- Each seeded row cites the **B1 record** that approved it.
- The application role holds **no** INSERT/UPDATE/DELETE on `providers` (path `22c`, already enforced).
  The seed runs as the owning role, which is what makes it an auditable change rather than data.

### 2.2 Venue identity must be carried through raw capture

`poll_attempts` records `provider_id` and nothing finer. If one provider exposes several venues — and
whether the aggregator counts as "one provider domain or three" is an open G1 question in Build Plan §05's
shortlist table — then per-venue cadence, per-venue failure rate and **per-venue independence cannot be
evidenced from the capture record at all.** SCAL-01's claim is about *independent* feeds, so this is the
difference between evidencing the requirement and asserting it.

It is also load-bearing for provenance (3.2): without a venue on the response, nothing stops a response
from venue A producing a snapshot declared as venue B.

```sql
CREATE TABLE venues (
  id             bigserial PRIMARY KEY,
  provider_id    bigint NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
  slug           text   NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$'),
  display_name   text   NOT NULL,
  failure_domain text   NOT NULL,
  b1_reference   text   NOT NULL,
  created_at     timestamptz NOT NULL,
  UNIQUE (id, provider_id)
);

ALTER TABLE poll_attempts
  ADD COLUMN venue_id bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
  ADD FOREIGN KEY (venue_id, provider_id) REFERENCES venues (id, provider_id),
  ADD UNIQUE (id, venue_id);

ALTER TABLE poll_responses
  ADD COLUMN venue_id bigint NOT NULL,
  ADD FOREIGN KEY (attempt_id, venue_id) REFERENCES poll_attempts (id, venue_id),
  ADD UNIQUE (id, venue_id);
```

The composite FKs stop an attempt pairing a venue with the wrong provider, and a response pairing itself
with a venue other than its attempt's. `poll_responses.venue_id` is denormalised deliberately: it is what
lets the derived layer's FKs reach venue continuity without a join the database cannot constrain.

Both columns are `NOT NULL` with no default and no backfill: there is **no defensible value** for an
existing row, so `0006` asserts `poll_attempts` is empty and fails loudly otherwise. Nothing has captured
yet. If a developer has local rows, the honest action is to drop the local database, not to invent a venue.

`failure_domain` makes SCAL-01's independence claim checkable rather than asserted: **two venues behind one
failure domain are not independent.** A test asserts the seeded set spans at least two distinct
`failure_domain` values whenever more than one venue is seeded.

---

## 3 The derived layer

### 3.1 The boundary is between layers, not between times

| Layer | Written when | Frozen by |
| --- | --- | --- |
| Raw — attempts, results, responses, payload references | at ingestion only | **session seal. Absolute.** |
| Derived — snapshots, quotes, mapping-dependent confirmations | while **its own derivation** is `building` | **that derivation's completion** |

A **sealed session may gain a new derivation at any time.** That is what makes a de-vig correction or a
B2 mapping change survivable instead of a reason to discard a semester of perishable capture. An existing
`complete` derivation is **never modified**; re-derivation produces a new identifier.

### 3.2 Provenance is carried by keys, not by application care

Revision 2.0 proved **session** membership and stopped there. That left three ways for a record to lie
about where it came from while every constraint passed — which would invalidate DET-05 provenance
invisibly:

- a response from venue A producing a snapshot declared as venue B;
- a snapshot's quote membership citing an observation from a different venue or market;
- `discrepancy_quotes.venue_id` unconstrained against the snapshot it quotes.

The chain is now enforced end to end:

```
poll_attempts(venue) → poll_responses(venue) → market_snapshots(venue, market, event)
  → outcome_quotes(venue, market) → venue_observations(venue, market, outcome)
  → derived_quotes → discrepancy_quotes(venue)
```

Each arrow is a composite foreign key sharing the provenance columns. Two FKs sharing a column force
agreement between parents; a chain of them forces agreement along the whole path.

**Two uses of the pattern — one correct, one forbidden.** `session_id`, `venue_id`, `provider_market_key`
and `status` never change once written, so a composite FK enforcing agreement is exactly right. A composite
FK on an `is_building` column would instead guarantee "the parent cannot leave `building` while a child
references it", making completion impossible as soon as the first snapshot is written. The derivation
lifecycle is therefore guarded by a **trigger-acquired `FOR SHARE` lock** on INSERT and an append-only
trigger on UPDATE/DELETE. The pattern is good, it will be copied, and the two cases are one column apart.

### 3.3 `0007` — canonical entities are stable; only the mapping is versioned

Revision 2.0 put `mapping_version` on `events` and `canonical_outcomes` **and** pinned the observation
identity to `canonical_outcomes.id` in order to be stable across mapping versions. Those two cannot both
hold: a new mapping version required new canonical rows with new ids, so the "stable" identity changed on
every revision, and re-derivation under a corrected mapping lost its link to the observations it re-parsed.

The fix is a cleaner separation, and it is the semantically honest one. *"Which outcome of match X"* is a
fact about the world. *"Which provider listing means that outcome"* is the heuristic. BR-10 says so:

> Cross-venue event/outcome mapping is inherently heuristic… EDGEWISE addresses this as a documented,
> versioned normalisation method (BR-10) rather than a fixed lookup table

It is the **method** that is versioned, not its target. So canonical entities carry **no**
`mapping_version`; the mapping artefacts carry it.

```sql
CREATE TABLE events (
  id               bigserial PRIMARY KEY,
  slug             text NOT NULL UNIQUE,
  description      text NOT NULL,
  scheduled_start  timestamptz,
  settlement_basis text NOT NULL,
  created_at       timestamptz NOT NULL,
  retired_at       timestamptz
);

CREATE TABLE canonical_outcomes (
  id         bigserial PRIMARY KEY,
  event_id   bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
  slug       text   NOT NULL,
  ordinal    int    NOT NULL CHECK (ordinal >= 0),
  retired_at timestamptz,
  UNIQUE (event_id, slug),
  UNIQUE (event_id, ordinal),
  UNIQUE (id, event_id)
);

CREATE TABLE provider_markets (
  id                  bigserial PRIMARY KEY,
  venue_id            bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
  provider_market_key text   NOT NULL,
  event_id            bigint REFERENCES events(id) ON DELETE RESTRICT,
  mapping_version     int    NOT NULL,
  mapping_state       text   NOT NULL CHECK (mapping_state IN ('mapped','unmapped','ambiguous')),
  ambiguity_reason    text,
  UNIQUE (venue_id, provider_market_key, mapping_version),
  UNIQUE (id, mapping_version),
  UNIQUE (id, venue_id),
  UNIQUE (id, event_id),
  UNIQUE (id, venue_id, provider_market_key),
  CHECK ((mapping_state = 'mapped')    = (event_id IS NOT NULL)),
  CHECK ((mapping_state = 'ambiguous') = (ambiguity_reason IS NOT NULL))
);

CREATE TABLE venue_outcome_map (
  id                   bigserial PRIMARY KEY,
  provider_market_id   bigint NOT NULL,
  provider_outcome_key text   NOT NULL,
  canonical_outcome_id bigint NOT NULL,
  event_id             bigint NOT NULL,
  mapping_version      int    NOT NULL,
  UNIQUE (provider_market_id, provider_outcome_key),
  UNIQUE (provider_market_id, canonical_outcome_id),
  UNIQUE (provider_market_id, provider_outcome_key, canonical_outcome_id),
  FOREIGN KEY (provider_market_id, mapping_version)
    REFERENCES provider_markets   (id, mapping_version) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, event_id)
    REFERENCES provider_markets   (id, event_id)        ON DELETE RESTRICT,
  FOREIGN KEY (canonical_outcome_id, event_id)
    REFERENCES canonical_outcomes (id, event_id)        ON DELETE RESTRICT
);
```

The last two FKs are **stronger than the version-matching they replace**: a map row cannot point at an
outcome belonging to a different event than the market maps to. Revision 2.0's version-matching permitted
exactly that whenever both rows happened to share a version number.

`UNIQUE (provider_market_id, canonical_outcome_id)` stops two of a venue's outcomes collapsing onto one
canonical outcome, which would make a de-vig outcome set silently wrong rather than visibly incomplete.

**Correcting a canonical entity is not a mapping version.** Canonical rows are append-only; a wrong one is
`retired_at`-stamped and a new row created. Identities already computed against the retired row remain
valid historical facts and are not rewritten — the same rule as `identity_version`.

The whole layer is **read-only to the application role** (path `31`). A mapping version is a G2-approved
artefact; a role that can edit `venue_outcome_map` can change the meaning of every historical comparison
without a change record.

### 3.4 `session_derivations`

```sql
CREATE TABLE session_derivations (
  id                 bigserial PRIMARY KEY,
  session_id         bigint NOT NULL REFERENCES collection_sessions(id) ON DELETE RESTRICT,
  derivation_version int    NOT NULL,
  mode               text   NOT NULL CHECK (mode IN ('live','batch')),
  mapping_version    int    NOT NULL,
  transform_version  int    NOT NULL,
  identity_version   int    NOT NULL DEFAULT 2 CHECK (identity_version = 2),
  state              text   NOT NULL CHECK (state IN ('building','complete','abandoned')),
  started_at         timestamptz NOT NULL,
  settled_at         timestamptz,
  abandon_reason     text,
  UNIQUE (session_id, derivation_version),
  UNIQUE (id, session_id),
  CHECK ((state = 'building')  = (settled_at IS NULL)),
  CHECK ((state = 'abandoned') = (abandon_reason IS NOT NULL)),
  CHECK (settled_at IS NULL OR settled_at >= started_at)
);
```

`mode` is not cosmetic: `live` derivation runs **alongside** capture in an `active | closing | draining`
session — Lab 3 requires exactly that — while `batch` derivation is created against a `sealed` session.

### 3.5 `complete` means "every response and every market was handled"

`building → complete` carries an **entry precondition**, enforced by trigger under the derivation's lock:

1. the session is `sealed`; **and**
2. every `poll_response` of that session has exactly one `response_derivations` row in this derivation; **and**
3. every `response_derivations` row with `status = 'derived'` has **at least one** `response_markets` row; **and**
4. every `response_markets` row has **exactly one** `market_derivations` row; **and**
5. every `market_derivations` row with `status = 'derived'` has **exactly one** `market_snapshots` row.

Clause 4 is the one added in revision 3.1, and it is the clause that makes the guarantee real. Clauses 3
and 5 compare the accounting against **itself**: they prove that whatever the deriver chose to account for
was handled consistently. Only clause 4 compares the accounting against an **independently recorded source
set** — the markets actually parsed out of the response (3.7a). Without it, a deriver that parsed a
two-market payload and wrote one accounting row satisfied every rule.

Together the five mean a backtest run pinning a complete derivation knows **no response, and no market
inside a response, was silently skipped.**

`building → abandoned` is always legal and requires a reason. `complete` and `abandoned` are **terminal
and frozen**.

### 3.6 `response_derivations` — response-level accounting

```sql
CREATE TABLE response_derivations (
  derivation_id    bigint NOT NULL,
  session_id       bigint NOT NULL,
  poll_response_id bigint NOT NULL,
  status           text   NOT NULL CHECK (status IN ('derived','excluded')),
  exclusion_reason text,
  processed_at     timestamptz NOT NULL,
  is_derived       boolean GENERATED ALWAYS AS (status = 'derived') STORED,
  PRIMARY KEY (derivation_id, poll_response_id),
  UNIQUE (derivation_id, poll_response_id, is_derived),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (poll_response_id, session_id)
    REFERENCES poll_responses (id, session_id) ON DELETE RESTRICT,
  CHECK ((status = 'excluded') = (exclusion_reason IS NOT NULL))
);
```

`status = 'derived'` means **the payload parsed and its markets were enumerated** — not that every market
succeeded. `excluded` means the payload was unusable as a whole.

There is deliberately **no `snapshot_count`**. Revision 1.0 had one and it was an unverified claim: nothing
tied it to the actual snapshots, and a stored count that can disagree with reality reads as corroboration.
Removing the failure mode beats detecting it.

### 3.7 `market_derivations` — per-market accounting, because one response carries many markets

**This was a P0 in revision 2.0.** One HTTP response commonly contains many markets. With accounting only
at response level, a response containing one good market and one ambiguous market was recorded as
`derived`, and **the ambiguous market's exclusion left no durable record at all.** VAL-01 requires a
recorded reason, and the completion precondition proved only that responses were handled, not markets.

```sql
CREATE TABLE market_derivations (
  derivation_id      bigint NOT NULL,
  poll_response_id   bigint NOT NULL,
  provider_market_id bigint NOT NULL,
  provider_market_key text  NOT NULL,
  venue_id           bigint NOT NULL,
  status             text   NOT NULL CHECK (status IN ('derived','excluded')),
  exclusion_reason   text,
  processed_at       timestamptz NOT NULL,
  is_derived         boolean GENERATED ALWAYS AS (status = 'derived') STORED,
  is_resp_derived    boolean NOT NULL CHECK (is_resp_derived),
  PRIMARY KEY (derivation_id, poll_response_id, provider_market_id),
  UNIQUE (derivation_id, poll_response_id, provider_market_id, is_derived),
  FOREIGN KEY (derivation_id, poll_response_id, provider_market_key)
    REFERENCES response_markets
      (derivation_id, poll_response_id, provider_market_key) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, venue_id, provider_market_key)
    REFERENCES provider_markets (id, venue_id, provider_market_key) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, poll_response_id, is_resp_derived)
    REFERENCES response_derivations (derivation_id, poll_response_id, is_derived) ON DELETE RESTRICT,
  FOREIGN KEY (poll_response_id, venue_id)
    REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, venue_id)
    REFERENCES provider_markets (id, venue_id) ON DELETE RESTRICT,
  CHECK ((status = 'excluded') = (exclusion_reason IS NOT NULL))
);
```

`is_resp_derived NOT NULL CHECK (is_resp_derived)` with the composite FK means **a market row can only
exist under a response that parsed** — an `excluded` response cannot own market rows. The two venue FKs
mean the market and the response must agree about the venue.

**The exclusion vocabulary splits by level**, which it did not in earlier revisions:

| Level | Reasons |
| --- | --- |
| Response | `malformed_payload`, `no_markets_in_payload`, `empty_order_book` (proposed 3.5) |
| Market | `unmapped_market`, `ambiguous_mapping`, `incomplete_outcome_set`, `unsupported_price_format`, `mixed_timestamp_basis` |

A test asserts both sets and that neither accepts the other's values. A reason column that accepts anything
records nothing aggregable, and a reason recorded at the wrong level is not aggregable per market.

### 3.7a `response_markets` — the enumeration that makes completion provable

**This was the second P0 of the 3.0 review, and it is the same class of defect as the deleted
`snapshot_count`:** an accounting relation whose *source set* is not recorded proves only self-consistency.
`market_derivations` records the markets the deriver chose to account for. A loop that breaks early, an
exception swallowed per market, or a parser that silently skips a nested entry all produce accounting that
is internally consistent and *incomplete* — and VAL-01's recorded reason never exists for the markets that
vanished.

```sql
CREATE TABLE response_markets (
  derivation_id       bigint  NOT NULL,
  poll_response_id    bigint  NOT NULL,
  provider_market_key text    NOT NULL,
  venue_id            bigint  NOT NULL,
  parser_version      int     NOT NULL,
  enumerated_at       timestamptz NOT NULL,
  is_resp_derived     boolean NOT NULL CHECK (is_resp_derived),
  PRIMARY KEY (derivation_id, poll_response_id, provider_market_key),
  FOREIGN KEY (derivation_id, poll_response_id, is_resp_derived)
    REFERENCES response_derivations (derivation_id, poll_response_id, is_derived) ON DELETE RESTRICT,
  FOREIGN KEY (poll_response_id, venue_id)
    REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT
);
```

`market_derivations` gains `provider_market_key` and a composite FK to this relation, so **a market cannot
be accounted for unless it was enumerated**, and clause 4 of 3.5 proves the converse. The two together are
a bijection between what the response contained and what the derivation handled.

**The enumeration is written in its own transaction, before any market is accounted for.** That ordering is
what catches the early-break bug: the enumeration is already durable when the accounting loop fails
part-way, so completion refuses. If enumeration and accounting were written together, the same bug would
truncate both.

**Why derivation-scoped rather than raw-layer.** Enumerating market keys needs only parsing, not mapping, so
it could plausibly be written at ingestion and frozen with the session. Rejected, for three reasons:
ingestion deliberately stores bytes without parsing them, which is what lets G1b-real precede G2 (Build Plan
§12: "Before G2, collection may stop there and seal the raw session"); a parser fix would otherwise require
re-capturing perishable data that cannot be re-captured; and enumeration genuinely *is* parser-dependent, so
a payload with nested or ambiguous structure may legitimately enumerate differently under a corrected
parser. `parser_version` is stored for that reason. Recorded as a decision in MR10.

**What this does and does not prove, stated plainly.** It proves the accounting covers the enumeration. It
does **not** prove the enumeration is itself complete — a parser that under-enumerates under-enumerates
both. That residual is evidenced by **golden parse fixtures**: recorded payloads with an asserted market
count and key set (criterion D-21). Schema integrity and parser correctness are different problems, and
claiming the first settles the second is how the `snapshot_count` defect happened.

### 3.8 `market_snapshots`

```sql
CREATE TABLE market_snapshots (
  id                   bigserial PRIMARY KEY,
  derivation_id        bigint  NOT NULL,
  session_id           bigint  NOT NULL,
  poll_response_id     bigint  NOT NULL,
  provider_market_id   bigint  NOT NULL,
  venue_id             bigint  NOT NULL,
  provider_market_key  text    NOT NULL,
  event_id             bigint  NOT NULL,
  mapping_version      int     NOT NULL,
  transform_version    int     NOT NULL,
  is_derived           boolean NOT NULL CHECK (is_derived),
  received_ts          timestamptz NOT NULL,
  provider_ts          timestamptz,
  has_provider_ts      boolean     GENERATED ALWAYS AS (provider_ts IS NOT NULL) STORED,
  provider_ts_or_epoch timestamptz GENERATED ALWAYS AS
                         (coalesce(provider_ts, '-infinity'::timestamptz)) STORED,
  ordering_basis       text    NOT NULL CHECK (ordering_basis IN ('provider_ts','received_ts')),
  outcome_set_state    text    NOT NULL CHECK (outcome_set_state IN ('complete','incomplete')),
  exclusion_reason     text,
  UNIQUE (derivation_id, poll_response_id, provider_market_id),
  UNIQUE (id, derivation_id),
  UNIQUE (id, venue_id),
  UNIQUE (id, event_id),
  UNIQUE (id, poll_response_id),
  UNIQUE (id, provider_market_id),
  UNIQUE (id, venue_id, provider_market_key),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (poll_response_id, session_id)
    REFERENCES poll_responses (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (poll_response_id, venue_id)
    REFERENCES poll_responses (id, venue_id) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, poll_response_id, provider_market_id, is_derived)
    REFERENCES market_derivations
      (derivation_id, poll_response_id, provider_market_id, is_derived) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, venue_id, provider_market_key)
    REFERENCES provider_markets (id, venue_id, provider_market_key) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, event_id)
    REFERENCES provider_markets (id, event_id) ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, mapping_version)
    REFERENCES provider_markets (id, mapping_version) ON DELETE RESTRICT,
  CHECK ((outcome_set_state = 'incomplete') = (exclusion_reason IS NOT NULL)),
  CHECK (ordering_basis =
         CASE WHEN provider_ts IS NULL THEN 'received_ts' ELSE 'provider_ts' END)
);
```

`UNIQUE (derivation_id, poll_response_id, provider_market_id)` permits a **new** snapshot for a new
derivation of the same raw response while absorbing retries **within** one derivation.

**The order key is declarative, verified against PostgreSQL 16.** Build Plan §09 fixes it as

```
order_key = ( has_provider_ts        boolean      -- false sorts below true
            , provider_ts_or_epoch   timestamptz NOT NULL
            , received_ts            timestamptz NOT NULL
            , snapshot_id            bigint      NOT NULL )
```

`NULLS LAST` is an `ORDER BY` clause, not a comparator — inside a row comparison a NULL yields *unknown*,
not *last* — so the key is explicitly non-null. `coalesce(provider_ts, '-infinity'::timestamptz)` is
accepted in a stored generated column, and an untimestamped row sorts below a timestamped one.

**The order key is for alignment, freshness and tie-breaking within a comparison. It is not the detector's
consumption order** (§4.2). Conflating the two was a defect in revision 1.0.

If timestamp presence changes mid-feed, **B2's exclusion-or-reset policy applies**; until B2 answers, the
mixed case is excluded with reason `mixed_timestamp_basis` rather than resolved by guess.

### 3.9 Observation identity lives on a shared, stable relation

**Revision 1.0's most serious defect** put `UNIQUE (identity_version, observation_identity)` — a *global*
constraint — on `outcome_quotes`, a *derivation-scoped* relation, making a second derivation fail on insert
and criterion D-5 unsatisfiable. Revision 2.0 moved it to a shared relation but left `provider_market_id`
on that relation, which is **itself mapping-version-scoped** — so a new mapping version produced a row with
the same identity and a different market id, and the collision came straight back.

The shared relation therefore carries only **stable** columns: `venue_id`, the provider's market key as
**text**, and `canonical_outcome_id` (stable, per 3.3). No `provider_market_id`, no `mapping_version`.

```sql
CREATE TABLE venue_observations (
  id                     bigserial PRIMARY KEY,
  venue_id               bigint NOT NULL REFERENCES venues(id) ON DELETE RESTRICT,
  provider_market_key    text   NOT NULL,
  canonical_outcome_id   bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
  provider_outcome_key   text   NOT NULL,
  provider_ts            timestamptz,
  price_format           text   NOT NULL
                           CHECK (price_format IN ('decimal','probability','american')),
  decimal_odds           numeric(18,6),
  bid                    numeric(18,6),
  ask                    numeric(18,6),
  last                   numeric(18,6),
  volume                 numeric(24,6),
  depth                  numeric(24,6),
  quote_digest           bytea  NOT NULL CHECK (octet_length(quote_digest) = 32),
  identity_version       int    NOT NULL DEFAULT 2 CHECK (identity_version = 2),
  observation_identity   bytea  NOT NULL CHECK (octet_length(observation_identity) = 32),
  first_seen_response_id bigint NOT NULL REFERENCES poll_responses(id) ON DELETE RESTRICT,
  first_seen_at          timestamptz NOT NULL,
  UNIQUE (identity_version, observation_identity),
  UNIQUE (id, venue_id, provider_market_key, canonical_outcome_id),
  CHECK (decimal_odds IS NULL OR decimal_odds > 1),
  CHECK (coalesce(
    (price_format = 'decimal' AND (decimal_odds > 1 OR bid > 1 OR ask > 1 OR last > 1)) OR
    (price_format = 'probability' AND
      ((bid > 0 AND bid < 1) OR (ask > 0 AND ask < 1) OR (last > 0 AND last < 1))) OR
    (price_format = 'american' AND
      ((abs(bid) >= 100 AND bid = trunc(bid)) OR
       (abs(ask) >= 100 AND ask = trunc(ask)) OR
       (abs(last) >= 100 AND last = trunc(last))))
  , false)),
  CHECK (bid IS NULL OR ask IS NULL OR bid <= ask)
);

Wave 2 defaults to `identity_version = 2`; existing v1 identities remain unchanged and no existing
observation migration is needed because `venue_observations` has not been committed. V2 includes
`price_format` and distinct `decimal_odds` in the quote digest as specified in B16 and Build Plan §09.
Rows without a usable price for their format are quarantined before insertion and cannot receive an
identity.

CREATE TABLE outcome_quotes (
  market_snapshot_id   bigint NOT NULL,
  canonical_outcome_id bigint NOT NULL,
  venue_observation_id bigint NOT NULL,
  venue_id             bigint NOT NULL,
  provider_market_key  text   NOT NULL,
  provider_market_id   bigint NOT NULL,
  provider_outcome_key text   NOT NULL,
  event_id             bigint NOT NULL,
  PRIMARY KEY (market_snapshot_id, canonical_outcome_id),
  FOREIGN KEY (market_snapshot_id, venue_id, provider_market_key)
    REFERENCES market_snapshots (id, venue_id, provider_market_key) ON DELETE RESTRICT,
  FOREIGN KEY (venue_observation_id, venue_id, provider_market_key, canonical_outcome_id)
    REFERENCES venue_observations
      (id, venue_id, provider_market_key, canonical_outcome_id) ON DELETE RESTRICT,
  -- revision 3.1: the membership must be the outcome the APPROVED MAP assigns, for THIS snapshot's event
  FOREIGN KEY (market_snapshot_id, event_id)
    REFERENCES market_snapshots   (id, event_id)           ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, provider_market_id)
    REFERENCES market_snapshots   (id, provider_market_id) ON DELETE RESTRICT,
  FOREIGN KEY (canonical_outcome_id, event_id)
    REFERENCES canonical_outcomes (id, event_id)           ON DELETE RESTRICT,
  FOREIGN KEY (provider_market_id, provider_outcome_key, canonical_outcome_id)
    REFERENCES venue_outcome_map
      (provider_market_id, provider_outcome_key, canonical_outcome_id) ON DELETE RESTRICT
);

CREATE TABLE derived_quotes (
  market_snapshot_id   bigint NOT NULL,
  canonical_outcome_id bigint NOT NULL,
  raw_implied          numeric(18,12) NOT NULL CHECK (raw_implied > 0),
  overround            numeric(18,12) NOT NULL CHECK (overround > 0),
  implied_probability  numeric(18,12) NOT NULL
                         CHECK (implied_probability > 0 AND implied_probability < 1),
  transform_version    int NOT NULL,
  PRIMARY KEY (market_snapshot_id, canonical_outcome_id),
  FOREIGN KEY (market_snapshot_id, canonical_outcome_id)
    REFERENCES outcome_quotes (market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT
);
```

`outcome_quotes`' composite FKs are 3.2's provenance link, and revision 3.1 extends them from *venue and
market* agreement to **mapped-outcome** agreement. Before: the membership's venue and market had to match
both its snapshot's and its observation's. That left two holes the completeness trigger could not see,
because **a trigger that counts memberships cannot tell whether they are the right ones**:

- a membership citing an outcome of a **different event** — two such rows satisfy a count of two;
- a membership citing an outcome of the right event that the approved map does **not** assign to that
  provider outcome key.

Both are now refused declaratively. The last FK is the strong one: the pair
`(provider_outcome_key, canonical_outcome_id)` must be a row of `venue_outcome_map` **for this snapshot's
provider market**, so the membership is the outcome the approved mapping assigns and nothing else.
Verified: outcome 2 claimed under key `H` when the map says `H → 1` is refused; an unmapped key is refused;
both correct pairs are accepted.

Derivation 2 **finds** the existing `venue_observations` row rather than inserting a duplicate, and creates
its own memberships and derived quotes. Derivation 1's rows are untouched. The schema makes the point of
3.10 literally visible: **the raw observation row is shared; the derived rows are not.**

`implied_probability` is strictly inside `(0, 1)`: a de-vigged probability of exactly 0 or 1 has no logit,
and clamping to an extreme is what DET-03 forbids. The clipping epsilon is **B7's** and lives in the
detector; the constraint only refuses to store a value the statistic cannot consume.

**`outcome` in the preimage is pinned to `canonical_outcomes.id`, and recorded.** §09 says "decimal
integer" without naming the relation, and `venue_outcome_map.id` would also fit. The choice changes dedup
semantics, so it is a decision: `canonical_outcomes.id` is correct because `venue` is already in the
preimage and distinguishes the venues, which makes the identity stable across mapping versions that *agree*
about meaning — the property 3.3 now actually delivers. MR9 records it (criterion C-4).

### 3.10 Derived identity is not raw identity — the case that proves it

| Snapshot | A decimal | B decimal | de-vigged P(A) |
| --- | --- | --- | --- |
| first | 1.72 | 2.30 | 0.572139303 |
| second | 1.72 | **2.10** | **0.549738220** |

A's raw digest is identical in both; its correct derived value is not. Keying derived quotes by raw
observation identity would absorb the second derivation as a re-observation of the first and **silently
lose a real price movement**. A new transform version produces the same collision even when provider
timestamps are present.

So `derived_quotes` is keyed `(market_snapshot_id, canonical_outcome_id)` and identity uniqueness lives on
`venue_observations`. **Both rows are a required test** (criterion D-4), with `implied_probability` asserted
to twelve places and A's two snapshots asserted to share **one** `venue_observations` row.

### 3.11 `outcome_set_state = 'complete'` must be proved, not asserted

Revision 2.0 stored `outcome_set_state` and constrained only its agreement with `exclusion_reason`.
Nothing checked it. A snapshot could claim `complete` while covering one of three outcomes, and the
de-vig would run on a partial set and produce a confidently wrong probability — the exact failure VAL-04
and Build Plan §12 forbid.

The complete mutually exclusive outcome set is **defined by the approved mapping**: it is every
non-retired `canonical_outcomes` row of the snapshot's `event_id`. The natural enforcement point is the
`derived_quotes` insert, because de-vig is the operation that needs the whole set:

```sql
CREATE FUNCTION assert_outcome_set_complete() RETURNS trigger AS $$
DECLARE ev bigint; want int; have int;
BEGIN
  SELECT event_id INTO ev FROM market_snapshots WHERE id = NEW.market_snapshot_id FOR SHARE;
  SELECT count(*) INTO want FROM canonical_outcomes
    WHERE event_id = ev AND retired_at IS NULL;
  SELECT count(*) INTO have FROM outcome_quotes
    WHERE market_snapshot_id = NEW.market_snapshot_id;
  IF have <> want THEN
    RAISE EXCEPTION 'snapshot % covers %/% canonical outcomes: cannot de-vig an incomplete set',
      NEW.market_snapshot_id, have, want;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
```

Verified in both directions: refused at one of two outcomes, accepted once the second membership exists.
A snapshot whose set cannot be completed is recorded `incomplete` with `incomplete_outcome_set` at market
level (3.7) and produces no derived quotes — excluded with a reason, never guessed.

**This trigger counts; it does not judge.** On its own, two memberships from another event would satisfy it.
It is sound only because §3.9's FKs independently force every membership to be the mapped outcome of the
snapshot's own event. Count plus membership-correctness together prove the set; either alone does not, and
revision 3.0 had only the count. Criterion D-22 is the negative case where **the count is right and one
outcome belongs to another event**.

### 3.12 `quote_confirmations`

```sql
CREATE TABLE quote_confirmations (
  id                   bigserial PRIMARY KEY,
  derivation_id        bigint NOT NULL,
  session_id           bigint NOT NULL,
  market_snapshot_id   bigint NOT NULL,
  canonical_outcome_id bigint NOT NULL,
  poll_response_id     bigint NOT NULL,
  confirmed_at         timestamptz NOT NULL,
  value_changed        boolean NOT NULL,
  UNIQUE (market_snapshot_id, canonical_outcome_id),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, derivation_id)
    REFERENCES market_snapshots (id, derivation_id) ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, poll_response_id)
    REFERENCES market_snapshots (id, poll_response_id) ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, canonical_outcome_id)
    REFERENCES outcome_quotes (market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT
);
```

The `(market_snapshot_id, poll_response_id)` FK is new in 3.0 and **enforces that a confirmation's response
is its snapshot's response.** Revision 2.0 required only that both sit in the same session, which permitted
a confirmation attributed to a response that did not produce the snapshot it confirms.

**Cross-response confirmation is not a semantic this system has**, and that is now stated rather than left
open: each poll produces its own snapshot per market, so the confirmation for response *R* belongs to *R*'s
snapshot. `poll_response_id` is retained because the uniqueness key
`(derivation_id, poll_response_id, canonical_outcome_id)` is what absorbs retries at response level.

**The uniqueness key is `(market_snapshot_id, canonical_outcome_id)`, not
`(derivation_id, poll_response_id, canonical_outcome_id)`.** Revision 3.0 used the latter and it **rejected
a legitimate confirmation**: one provider response can carry two distinct markets that map to the same
canonical outcome, and the second was refused as a duplicate. Keying on the snapshot fixes it, because each
market of a response gets its own snapshot. Verified: both markets confirm the same canonical outcome, and a
retry of the same snapshot and outcome is still absorbed.

**Retry versus re-observation is distinguished by the response, not the quote** (§09). A retry reuses
`poll_response_id`, which maps to the same snapshot under
`UNIQUE (derivation_id, poll_response_id, provider_market_id)`, so uniqueness still absorbs it.
A **new poll appends a row even when the quote is unchanged**
— `value_changed = false` — which separates *"the provider returned nothing"* from *"the provider returned
the same value again"*. That is PROC-05's rule:

> A cycle returning no new observation shall not artificially refresh the timestamp of the last accepted
> observation.

Freshness is computed from the latest confirmation **visible at the detector's recorded checkpoint**, not
from the latest in the table; reading the table directly leaks later observations into replay.

### 3.13 Golden vectors

Build Plan §09's v1 and v2 preimages are implemented verbatim in `app/ingest/identity.py` and are **not
restated here in paraphrase** — paraphrase is how Wave 1's requirement levels went wrong. Wave 2 writes
v2 only; `golden_v1.json` remains the unchanged historical regression fixture. Both use separator U+001F;
`market` percent-encoded per RFC 3986 with **UPPERCASE** hex over every octet outside
`A–Z a–z 0–9 - . _ ~`; `ts` as RFC 3339 UTC with `Z` and **exactly 6** fractional digits or `''` when
absent; numeric digest fields use canonical decimals with no exponent, no leading `+`, at most one leading
`0` before the point, no trailing fraction zeros, no trailing point, and zero rendering exactly `0`.

**Golden vectors ship with the spec and are asserted in the gate**, as
`tests/fixtures/identity/golden_v1.json` and `golden_v2.json`. V1 covers absent-field cases, uppercase
percent-encoding, literal `%`, canonical decimals and rejected sub-microsecond timestamps. V2 additionally
proves 1.72→2.10 with absent provider time changes identity, repeated derivation remains stable,
`decimal_odds` differs from `last`, format changes identity even with the same numbers, and no price fields
is rejected. A canonical decimal is never empty, so `''` is unambiguous as *absent*; a test asserts no
canonical rendering returns the empty string.

### 3.14 What has been verified against PostgreSQL 16, and what has not

Revision 3.0's structure was probed on the running PostgreSQL 16 **before** this record was written,
because revision 1.0's central defect was a constraint that would have failed only when D-5 ran, and
revision 2.0's was one that would have failed only on the second mapping version.

| Checked | Result |
| --- | --- |
| **Identity stable across mapping v1 and v2** (3.3, 3.9) | **1 observation row, 2 memberships, 1 distinct observation.** Both collisions gone |
| `coalesce(provider_ts, '-infinity'::timestamptz)` in a stored generated column | accepted; untimestamped sorts below timestamped |
| `ordering_basis` CHECK over a `CASE` on another column | accepted; refuses the disagreeing row |
| Snapshot claiming venue B while its response came from venue A | **refused** on `(poll_response_id, venue_id)` |
| Membership citing an observation from another venue | **refused** on the four-column observation key |
| Market accounting row whose market belongs to another venue | **refused** on `(provider_market_id, venue_id)` |
| Map row pointing at an outcome of a different event | **refused** on `(canonical_outcome_id, event_id)` |
| Snapshot under an `excluded` **market** row | **refused**; and **accepted** under a `derived` row |
| Snapshot under an `excluded` **response** row | **refused**; and **accepted** under a `derived` row |
| De-vig at one of two canonical outcomes (3.11 trigger) | **refused**; and **accepted** once the set is covered |
| Detector input citing a snapshot from another derivation | **refused** on `(scope_id, derivation_id)` |
| `screening_label <> 'experimental'` | **refused** by CHECK |
| `is_live = false` on a live scope, **at a fresh `seq`** | **refused** on `(scope_id, is_live)` |
| Discrepancy at a `seq` with no `detector_inputs` row | **refused** |
| `detector_checkpoints` columns | `scope_id, last_seq, epoch` — **no derivation to repoint** |
| Duplicate `(identity_version, observation_identity)` | **refused** |
| A **second live** `detector_scopes` row under `UNIQUE (scope_key, derivation_id, run_id)` | **accepted — the defect demonstrated.** Under the partial index: **refused** |
| Two distinct replay scopes beside the live one; a duplicate replay scope for one run | **accepted**; **refused** |
| `UNIQUE NULLS NOT DISTINCT` as the alternative | works on PG16; **rejected** for the reason in §4.3 |
| Membership citing an outcome of **another event** while the count would still reach two | **refused** on `(canonical_outcome_id, event_id)` |
| Membership citing an outcome the approved map does **not** assign to its provider outcome key | **refused** on the `venue_outcome_map` triple; an unmapped key **refused**; both correct pairs **accepted** |
| `run_id IS NULL` vs `IS NOT DISTINCT FROM` for the scope lookup | `IS NULL` finds only the live scope; `=` never matches; `IS NOT DISTINCT FROM` matches both — **§4.2 corrected** |
| Two markets of one response confirming the same canonical outcome | under the 3.0 key: **refused — the defect demonstrated.** Under `(market_snapshot_id, canonical_outcome_id)`: **accepted**, and a retry still **absorbed** |

**Not yet verified, and therefore still claims:** the derivation-lock triggers (paths `16`, `17`, `18`),
the append-only triggers (`19`, `45`), the completion entry precondition (`23`, now five clauses), the
terminal freeze (`24`), the scope-immutability freeze (`36`), path `29`'s gapless advance, the
initial-checkpoint race (`47`), and the privilege split for the new relations (`31`). Those are MR10 and MR11 work and get the same treatment: a probe before the record is
relied upon, and a rejection test in both directions before the MR is attached.

**Four probes in this session were themselves wrong**, and all four in the same way: the negative case
failed on a *different* constraint than the one under test, or on a broken fixture.

| Probe | Failed on | Should have failed on |
| --- | --- | --- |
| path `33` | the session chain — the fixture's response belonged to another session | the market-accounting FK |
| `is_live` on a live scope | `UNIQUE (scope_id, seq)` — the `seq` was reused | the `(scope_id, is_live)` FK |
| the `venue_outcome_map` triple | the primary key — the pair was already inserted by the positive case | the triple FK |
| the same, re-run | a missing snapshot — the fixture had a column/value mismatch | the triple FK |

Each was caught only by asserting the **positive** case alongside, and the third needed a *fresh* parent
row so nothing earlier could mask it. **A negative test that fails for the wrong reason is not evidence**,
and a passing suite of such tests is worse than none, because it reports protection that does not exist.
Every rejection test in this wave is therefore specified as a pair — the refusal **and** the acceptance —
written at the same time, and a rejection test must assert *which* constraint rejected it.

---

## 4 The thin detector (MR11)

### 4.1 "Thin" does not mean "reads the latest value"

Lab 3 promises *working ingestion with live discrepancy detection*, and Build Plan §18 requires "a tested
thin stateful detector and two live comparable derived feeds by week 6". The temptation is a detector
that, on each accepted snapshot, reads the current latest quote per venue and compares. **That design is
already known to be wrong**, and the fault is in §13:

```
1.  detection falls behind;  A → 0.70  while  B = 0.50     ← a qualifying discrepancy EXISTS
2.  before the backlog clears, both settle to 0.50
3.  the observation is redelivered, reads the latest pair (0.50, 0.50)
    → no discrepancy recorded.  It never appears in history.
```

This happens in **ordinary backlog**, not only after an outage, and no amount of cache correctness fixes
it. Running the same pure statistic in live and in batch cannot make two different input sequences
equivalent.

**So the recorded processing order is in from the start.** It is the one part of the full detector that
cannot be retrofitted, because retrofitting means every discrepancy recorded beforehand was computed
against the wrong input set. What is deferred to Wave 3 is episodes, calibration and the FDR family — not
the ordering contract.

### 4.2 The consumption order, defined — not left to MR11's judgement

Revision 1.0 stored the four-field **order key** in the checkpoint and left discovery unspecified. That is
broken in two ways, and both were found in review:

- A newly accepted snapshot whose provider-time key falls **at or below** the checkpoint sorts below the
  watermark and is **skipped forever**. Late arrivals are normal, not exceptional.
- Even ordering by `id`, a watermark scan can skip a row that committed after a higher `id` became
  visible. "A bare sequence is not a committed-order watermark" is the v0.5 lesson, and revision 1.0
  misapplied it: the answer is not "use provider time", it is **do not use a watermark for discovery at
  all — record the consumed set.**

**The rule.** The detector owns a dense, detector-assigned order. Discovery is by **absence from
`detector_inputs`**, under the checkpoint's row lock:

```sql
SELECT ... FROM detector_checkpoints WHERE scope = :s FOR UPDATE;   -- one consumer per scope

SELECT ms.* FROM market_snapshots ms
 WHERE ms.derivation_id = :d
   AND NOT EXISTS (SELECT 1 FROM detector_inputs di
                    WHERE di.scope = :s AND di.market_snapshot_id = ms.id)
 ORDER BY ms.id
 LIMIT :batch;
```

An anti-join has no watermark to fall below, so a snapshot that commits late — in provider time or in
wall-clock order — is simply picked up on the next pass. `seq` is assigned at claim time and is **dense**;
`detector_checkpoints.last_seq` is the replay pin.

**The first pass has no checkpoint row to lock, and that is a race.** `FOR UPDATE` on a row that does not
exist locks nothing, so two workers starting together would both find no checkpoint, both create one, and
both proceed to discovery. The sequence is therefore **create-then-lock**, conflict-safe, and in this order:

```sql
INSERT INTO detector_scopes (...) VALUES (...) ON CONFLICT DO NOTHING;      -- partial index arbitrates
SELECT id INTO scope FROM detector_scopes
  WHERE scope_key     = :scope_key
    AND derivation_id = :derivation_id
    AND run_id IS NOT DISTINCT FROM :run_id;     -- matches live (NULL) and replay alike
INSERT INTO detector_checkpoints (scope_id, last_seq, epoch, updated_at)
  VALUES (scope, 0, 0, now()) ON CONFLICT (scope_id) DO NOTHING;            -- idempotent
SELECT * FROM detector_checkpoints WHERE scope_id = scope FOR UPDATE;       -- now there is a row
```

**`IS NOT DISTINCT FROM`, not `IS NULL`.** Revision 3.1's example hardcoded `run_id IS NULL`, which always
finds the live scope: a replay worker would initialise the wrong scope or find none. `=` is equally wrong,
because `run_id = NULL` is never true. `IS NOT DISTINCT FROM` is the one predicate that treats the
parameter uniformly for both cases, and it is the read-side counterpart of the two partial indexes that
arbitrate the write.

Discovery happens **only after** that `FOR UPDATE` returns. Criterion D-23 is the race test, and it must
cover **both a live and a replay scope**: two workers starting simultaneously on a fresh scope yield one
scope row, one checkpoint row, and each snapshot claimed exactly once.

**Provider time is retained for alignment and freshness inside the comparison, and is not the consumption
order.** This is Build Plan §09's "ordering is separate from identity" and §13's "receipt and confirmation
chronology stay separate from provider-time ordering". PROC-05's rule — a late observation never replaces
a newer accepted live quote — is applied by the **order key** within the comparison, while the late
snapshot is still *consumed* in claim order. Both properties hold at once, which is the whole point of
separating them.

### 4.3 `0010` — the detector's state, with scope identity frozen

Revision 2.0 made `scope` the primary key of `detector_checkpoints` and hung a **mutable**
`derivation_id` beside it. A single UPDATE could then repoint a scope that already held dense sequence
history at a different derivation, corrupting the recorded order and the replay pin — silently, because
every constraint still passed.

The fix removes the mutable field rather than freezing it: **the scope is an entity whose identity
includes its derivation and its replay context**, and the checkpoint stores no derivation at all.

```sql
CREATE TABLE detector_scopes (
  id            bigserial PRIMARY KEY,
  scope_key     text   NOT NULL,
  derivation_id bigint NOT NULL REFERENCES session_derivations(id) ON DELETE RESTRICT,
  run_id        bigint,
  is_live       boolean GENERATED ALWAYS AS (run_id IS NULL) STORED,
  created_at    timestamptz NOT NULL,
  UNIQUE (id, derivation_id),
  UNIQUE (id, is_live)
);

-- revision 3.1: at most ONE live scope per (scope_key, derivation). A plain
-- UNIQUE (scope_key, derivation_id, run_id) does NOT give this, because NULLs compare
-- distinct, so two live scopes were accepted and each would consume the same snapshots
-- independently and emit duplicate live discrepancies.
CREATE UNIQUE INDEX uq_live_detector_scope
  ON detector_scopes (scope_key, derivation_id) WHERE run_id IS NULL;
CREATE UNIQUE INDEX uq_replay_detector_scope
  ON detector_scopes (scope_key, derivation_id, run_id) WHERE run_id IS NOT NULL;

CREATE TABLE detector_inputs (
  scope_id           bigint NOT NULL,
  seq                bigint NOT NULL,
  market_snapshot_id bigint NOT NULL,
  derivation_id      bigint NOT NULL,
  decision           text   NOT NULL CHECK (decision IN
                       ('qualifying','no_discrepancy','insufficient_coverage','detection_error')),
  decision_reason    text,
  claimed_at         timestamptz NOT NULL,
  PRIMARY KEY (scope_id, seq),
  UNIQUE (scope_id, market_snapshot_id),
  FOREIGN KEY (scope_id, derivation_id)
    REFERENCES detector_scopes (id, derivation_id) ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, derivation_id)
    REFERENCES market_snapshots (id, derivation_id) ON DELETE RESTRICT,
  CHECK ((decision IN ('insufficient_coverage','detection_error')) = (decision_reason IS NOT NULL))
);

CREATE TABLE detector_checkpoints (
  scope_id   bigint PRIMARY KEY REFERENCES detector_scopes(id) ON DELETE RESTRICT,
  last_seq   bigint NOT NULL CHECK (last_seq >= 0),
  epoch      bigint NOT NULL CHECK (epoch >= 0),
  updated_at timestamptz NOT NULL
);

CREATE TABLE discrepancies (
  id                   bigserial PRIMARY KEY,
  scope_id             bigint NOT NULL,
  seq                  bigint NOT NULL,
  event_id             bigint NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
  canonical_outcome_id bigint NOT NULL REFERENCES canonical_outcomes(id) ON DELETE RESTRICT,
  statistic            numeric(18,12) NOT NULL,
  detector_method      text   NOT NULL,
  threshold_ref        text   NOT NULL,
  screening_label      text   NOT NULL CHECK (screening_label = 'experimental'),
  detected_at          timestamptz NOT NULL,
  is_live              boolean NOT NULL,
  UNIQUE (scope_id, seq),
  FOREIGN KEY (scope_id, seq)     REFERENCES detector_inputs (scope_id, seq)  ON DELETE RESTRICT,
  FOREIGN KEY (scope_id, is_live) REFERENCES detector_scopes (id, is_live)    ON DELETE RESTRICT
);

CREATE TABLE discrepancy_quotes (
  discrepancy_id       bigint NOT NULL REFERENCES discrepancies(id) ON DELETE RESTRICT,
  venue_id             bigint NOT NULL,
  market_snapshot_id   bigint NOT NULL,
  canonical_outcome_id bigint NOT NULL,
  implied_probability  numeric(18,12) NOT NULL,
  provider_ts          timestamptz,
  received_ts          timestamptz NOT NULL,
  PRIMARY KEY (discrepancy_id, venue_id),
  FOREIGN KEY (market_snapshot_id, canonical_outcome_id)
    REFERENCES derived_quotes (market_snapshot_id, canonical_outcome_id) ON DELETE RESTRICT,
  FOREIGN KEY (market_snapshot_id, venue_id)
    REFERENCES market_snapshots (id, venue_id) ON DELETE RESTRICT
);
```

**The partial indexes are the fix, and the obvious one-liner is not.** `UNIQUE (scope_key,
derivation_id, run_id)` reads as though it covers both cases; it does not, because SQL treats `NULL`s as
distinct in a unique constraint. Demonstrated: under that constraint a **second live scope was accepted**.
PostgreSQL 16 does offer `UNIQUE NULLS NOT DISTINCT (…)`, which also works and was probed — it is rejected
anyway, because it is a four-word modifier whose removal in a later edit silently reopens the hole, and
because the partial-index form states the two rules separately and matches the pattern Build Plan §10
already uses for *at most one open episode per `(scope, event, outcome)`*.

Five things this buys, each verified:

- **At most one live scope per `(scope_key, derivation_id)`**, with any number of distinct replay scopes
  beside it, and no duplicate replay scope for one run.
- **A scope cannot be repointed**, because there is nothing to repoint: `detector_checkpoints` is
  `(scope_id, last_seq, epoch, updated_at)`. `detector_scopes` is append-only and frozen (path `36`).
- **Every input belongs to the scope's derivation.** The two FKs on `detector_inputs` share
  `derivation_id`, so a snapshot from another derivation is refused.
- **A discrepancy cannot exist outside the recorded order** — `(scope_id, seq)` references
  `detector_inputs`.
- **BR-08's live/replay separation is structural.** `discrepancies.is_live` is forced to agree with its
  scope's, so a replay scope cannot emit a live-flagged discrepancy and vice versa. Verified at a fresh
  `seq` so uniqueness could not mask it.

`discrepancy_quotes` is DET-05's "compared observation snapshot" — the comparison inputs, stored:

> DET-05 — Each committed qualifying discrepancy shall retain the compared observation snapshot, relevant
> timestamps, computed divergence/statistic, detector method and threshold/configuration reference, and
> detection time required to reconstruct why the discrepancy was flagged.

Its `(market_snapshot_id, venue_id)` FK closes the last provenance hole of 3.2: a quoted venue must be the
venue of the snapshot it is quoting.

`CHECK (screening_label = 'experimental')` means a flag **cannot be stored unlabelled** — B9 enforced by
the schema rather than by a test somebody must remember to write.

### 4.4 One transaction, four writes

Per processed snapshot, **one transaction** commits all of: the `detector_inputs` row with its decision;
the `discrepancy_quotes` comparison inputs; any `discrepancies` row; and the advanced checkpoint. If any
part fails, none is visible and the snapshot is re-claimed on the next pass. **Ingestion never advances
detector state**, and the comparison never reads an ingestion-maintained global latest map.

The eligibility gate records **four distinguishable decisions**, because DET-01 forbids collapsing them:

> DET-01 — When too few eligible comparable observations exist to evaluate the configured detection rule,
> EDGEWISE shall record insufficient comparison coverage instead of reporting no discrepancy. Live
> processing shall await a later eligible update; historical replay shall mark the observation ineligible
> and continue.

`insufficient_coverage` is **not** `no_discrepancy`, and `detection_error` is DET-03's state for a
statistic that cannot be computed — out-of-domain values route there rather than being clamped.

### 4.4a The read contract has no truthful value for an unexplained discrepancy

**This blocks D-19, and it is not a schema nicety.** Wave 2 produces discrepancies and defers
`explanation_jobs` entirely (section 11). The Wave 1 contract makes `explanation_state` **required** on
both `DiscrepancySummary` and `DiscrepancyDetail`, and `$ref`s an enum with five values and no null:

```yaml
ExplanationJobState:
  type: string
  enum: [queued, running, done, failed, deferred]
```

Not one of them is true of a Wave 2 discrepancy:

| Value | Why it would be a lie |
| --- | --- |
| `queued` | says work was scheduled. Nothing was; there is no queue |
| `running` | says an attempt is in flight |
| `deferred` | says **the budget or concurrency guard fired** — a specific, meaningful event that did not happen |
| `failed` | says an attempt was made and failed |
| `done` | impossible without a result |

`classification: null` does not help: it is already nullable and describes the *result*, while the required
field describes the *job state*. So a Postgres-backed reader must either emit a false state or fail the
contract — and criterion D-19 requires the swap with **no response-shape change**, which is precisely the
constraint that makes fabrication tempting.

**The ruling: a new state, `not_requested`, not a nullable field.** The review left both open and preferred
nullability; I am choosing the named state, for reasons that are about Bernard's code as much as honesty:

- A non-null required field keeps the frontend's handling **exhaustive**. A TypeScript `switch` over a
  string union fails to compile when a new state appears; `null` is handled by whatever happens to be the
  fallback branch, silently.
- "No explanation has been requested" is a **state**, not an absent value. `Classification`'s nullability is
  genuinely different — there, null means "no result yet because the job is not `done`".
- UC2 and OUT-05 require every explanation state to be rendered and labelled. `not_requested` has an obvious
  on-screen rendering; `null` needs prose in the spec to say which of *missing*, *unknown* and *not
  applicable* it means.
- The "less invasive" argument for nullability is illusory: adding `null` to a required field's type is at
  least as breaking as adding an enum value, and more likely to crash a renderer than an unknown string is.

**Nothing fabricates a job to satisfy the schema.** No `explanation_jobs` row is written in Wave 2, and a
lint asserts that no Wave 2 code path emits `queued`, `running`, `done`, `failed` or `deferred`.

**This is a change to a baselined artefact, so it goes through change control**, together with the two
fields criterion C-5 already needs. Raised as **B15** in `DECISIONS.md`: `screening_label`, `threshold_ref`
and `explanation_state: not_requested` as one amendment, approved once, landed in **MR9**, before MR11
needs any of it. Fixtures, `scripts/check_contract.py` and the frontend rendering move with it — a contract
change whose fixtures lag is how a reader-swap passes its own test and breaks the UI.

### 4.5 Labelling is not optional

No approved frozen calibration exists and none will before week 6. Every flag MR11 produces is labelled
**experimental screening** under **B9**, using the **pre-registered provisional threshold**, and the API
and any demo surface carry that label. Build Plan §13 is explicit that "Lab 3 and Week 8 cannot imply a
completed calibration". A demo showing an unlabelled flag fails this record regardless of whether the
statistic is correct — and now fails at the database too (4.3).

### 4.6 One pure function, two paths

`detect.py` exposes one pure function over arrays, applied to a single row live and to a frame in batch,
with a **shared-fixture test proving both paths flag identically** (criterion D-7). The Polars path is
optional acceleration behind that parity test and is not required by Wave 2.

**Implementation discrepancy recorded for B7 review:** the current executable thin detector uses an
absolute range of de-vigged probabilities as its provisional statistic. Build Plan §13 specifies a
range of clipped log-odds. These are not interchangeable, and this implementation does not replace or
approve the Build Plan method. The absolute-range path exists only to exercise deterministic
synthetic plumbing; no threshold, reported result, or external gate may treat it as approved until B7
resolves the statistic and clipping policy. D-7 establishes consumer parity, not statistical validity.

### 4.7 What "thin" is allowed to defer

| Deferred to Wave 3 | Why it is safe to defer |
| --- | --- |
| `episodes` and DET-02 dedup | one row per qualifying comparison is a superset; episodes aggregate it later without recomputation |
| frozen calibration, FDR family (B7) | the provisional threshold is pre-registered and every flag is labelled |
| explanation and notification outbox | no consumer exists until Phase 9 |
| feed-health **state machine** | the inputs are produced in MR8 (section 9); the state machine is week 8 |
| the third venue | B13, and §19 places it in week 7 |

**Not deferrable:** the recorded consumption order of 4.2, the four-decision vocabulary, DET-05
provenance, and the B9 label.

---

## 5 In-scope integrity paths added by Wave 2

Appended to `app/models/integrity.py`'s `PATHS`. Wave 1 used `11`–`15g`, `20`–`22c`; `16`–`19` were left
free for the derived layer, as Build Plan §10 anticipated.

| Path | Operation refused | Mechanism | Race test |
| --- | --- | --- | --- |
| `16` | INSERT `quote_confirmations` into a derivation that is not `building` | LOCK | **yes** |
| `17` | INSERT `market_snapshots` into a derivation that is not `building` | LOCK | **yes** |
| `18` | INSERT `outcome_quotes` / `derived_quotes` into a derivation that is not `building` | LOCK | **yes** |
| `19` | UPDATE/DELETE any derived row, `venue_observations` included | TRIGGER | no |
| `23` | `complete` a derivation failing **any** of the five clauses of 3.5: session not sealed; a response unaccounted; a `derived` response with no enumeration; an enumerated market with no accounting row; a `derived` market with no snapshot | TRIGGER (entry predicate) | **yes** |
| `24` | UPDATE/DELETE a `complete` or `abandoned` derivation | TRIGGER (terminal freeze) | no |
| `25` | INSERT a mapping row mixing two `mapping_version`s | CONSTRAINT (composite FK) | no |
| `26` | INSERT a `derived_quote` with no corresponding `outcome_quote` | CONSTRAINT (composite FK) | no |
| `27` | INSERT a second `venue_observations` row with the same `(identity_version, observation_identity)` | CONSTRAINT | no |
| `28` | INSERT `derived_quotes` for an `incomplete` outcome set | TRIGGER | no |
| `29` | advance `detector_checkpoints.last_seq` non-monotonically, past a non-existent `seq`, or over a gap | TRIGGER | **yes** |
| `30` | INSERT a second `detector_inputs` row for one `(scope, market_snapshot_id)` | CONSTRAINT | no |
| `31` | INSERT/UPDATE/DELETE `events`, `canonical_outcomes`, `provider_markets`, `venue_outcome_map` as the application role | PRIVILEGE | no |
| `32` | INSERT a derived row whose response, snapshot or derivation belongs to **another session** | CONSTRAINT (composite FK) | no |
| `33` | INSERT a `market_snapshot` under an `excluded` **market**-accounting row | CONSTRAINT (composite FK) | no |
| `34` | INSERT a `discrepancy` with no `detector_inputs` row, or `screening_label <> 'experimental'`, or `is_live` disagreeing with its scope | CONSTRAINT | no |
| `35` | INSERT an `outcome_quote` whose venue, market or canonical outcome differs from its observation's or its snapshot's | CONSTRAINT (composite FK) | no |
| `36` | UPDATE/DELETE a `detector_scopes` row — repointing a scope's derivation or replay context | TRIGGER (freeze) | no |
| `37` | INSERT a `market_derivations` row whose market belongs to a different venue than its response | CONSTRAINT (composite FK) | no |
| `38` | INSERT a `market_derivations` row under an `excluded` **response**-accounting row | CONSTRAINT (composite FK) | no |
| `39` | INSERT a `venue_outcome_map` row pointing at an outcome of a different event than its market maps to | CONSTRAINT (composite FK) | no |
| `40` | INSERT a `market_snapshot` whose declared venue differs from its response's venue | CONSTRAINT (composite FK) | no |
| `41` | INSERT a `discrepancy_quote` whose venue is not the venue of the snapshot it quotes | CONSTRAINT (composite FK) | no |
| `42` | INSERT a `quote_confirmation` whose response is not its snapshot's response | CONSTRAINT (composite FK) | no |
| `43` | INSERT a **second live** `detector_scopes` row for one `(scope_key, derivation_id)` | CONSTRAINT (partial unique index) | no |
| `44` | INSERT a `market_derivations` row for a market that was never enumerated in `response_markets` | CONSTRAINT (composite FK) | no |
| `45` | UPDATE/DELETE a `response_markets` row | TRIGGER (append-only) | no |
| `46` | INSERT an `outcome_quote` whose canonical outcome is not the mapped outcome of its snapshot's event and provider outcome key | CONSTRAINT (composite FK) | no |
| `47` | advance a `detector_checkpoint` created concurrently by two workers, or claim a snapshot twice across them | LOCK | **yes** |
| `48` | INSERT a `venue_observation` with no usable price component | CONSTRAINT | no |
| `49` | INSERT a Wave 2 `venue_observation` with `identity_version <> 2` | CONSTRAINT | no |
| `50` | INSERT into `response_markets` after market accounting has begun | TRIGGER | no |

Path `28` is VAL-04's enforcement point:

> VAL-04 — EDGEWISE shall compare only observations mapped to semantically equivalent event/outcome
> contracts whose settlement conditions, event scope and timing satisfy active versioned comparability
> rules. Ambiguous equivalence shall be excluded from detection.

An incomplete outcome set **cannot be de-vigged**, so the comparison is excluded with a reason, never
guessed. Build Plan §12 says exactly this; path `28` makes it true of the database rather than of the
parser.

Path `29` is what makes "skipped forever" structurally impossible: the trigger asserts
`NEW.last_seq > OLD.last_seq`, that a `detector_inputs` row exists at `NEW.last_seq`, and that the
advance covers **no gap** — the count of `detector_inputs` rows in `(OLD.last_seq, NEW.last_seq]` equals
the difference. A dense claimed order plus a gapless advance means every claimed snapshot is accounted
for.

**Every path with `Mechanism.LOCK` gets a race test, and the list is derived from the guard column** — the
third meta-test, unchanged from Wave 1. Adding path `16` without a race test fails the suite; nobody has
to remember.

---

## 6 Meta-tests — what changes and what does not

The three meta-tests from Wave 1 are reused unmodified. Their coverage grows:

1. **Table coverage per operation.** Each of the nineteen new relations declares a disposition for INSERT,
   UPDATE and DELETE. A relation added without one fails the run. `EXEMPT` gains no new entries.
2. **State-machine coverage.** `session_derivations` is the second state machine: terminal UPDATE/DELETE
   rejection for `complete` and `abandoned`; the entry precondition for `complete` (path `23`); and, as no
   state is GC-eligible, no deletion right to justify.
3. **Race coverage derived from the guard column.** Five new lock-guarded paths, five new race tests.

The one addition is the **meta-test negative suite** growing with them: each checker must still be
*observed to fail* when its class of omission is introduced. A meta-test that has never been seen to fail
protects nothing.

---

## 7 Acceptance criteria

Every criterion is a command whose output is attached to its MR. "Reviewed and looks right" is not
evidence.

### Phase 4 — G1 preparation and synthetic capture

| # | Criterion | Evidence |
| --- | --- | --- |
| A-1 | G1 evidence pack per shortlisted venue: availability, quota and credit-use headers **verbatim**, auth, **ToS and access approval**, bid/ask/depth, event overlap, settlement equivalence, closing quotes, retention, **measured inter-update intervals** | `docs/quality/G1-EVIDENCE.md`, one section per venue, each field present or explicitly "not offered" |
| A-2 | **B13 recorded**: measured credit cost per request, the chosen §05 disposition, **and the raw polling cadence with its basis** (§1.2) | `DECISIONS.md` B13 row |
| A-3 | **B1 recorded**: venue scope and `failure_domain` per venue, with the independence argument | `DECISIONS.md` B1 row |
| A-4 | The `Adapter` protocol with **two** implementations and a per-provider request plan accounting separately for discovery, pagination, bulk quotes and depth | a test asserting neither one call nor a uniform cadence is assumed |
| A-5 | A fixture recorder captures real responses with credentials redacted **before** persistence, in headers **and the URL query string** | recorder test; a test asserting no fixture matches the credential patterns |
| A-6 | **G1b-syn**: a full lifecycle `planned → active → closing → draining → sealed` driven from fixtures, writing real raw rows, with **no network access** | integration test plus a socket guard, not a convention |
| A-7 | `scripts/check` passes with Phase 4 merged | attached output |

A-6's socket guard is not ceremony. "Fixtures only; enacts no collection schedule" is the **B11 boundary**,
and a synthetic test that quietly reached a provider would breach a gate condition while reporting success.

### Phase 5 — live raw capture

| # | Criterion | Evidence |
| --- | --- | --- |
| B-1 | `0006` creates `venues`, adds `poll_attempts.venue_id`, and seeds exactly the B1-approved rows as the owning role | migration test; a test asserting the application role still cannot write `providers` or `venues`; a test asserting `0006` refuses a non-empty `poll_attempts` |
| B-2 | The worker polls per-provider at the **B13-recorded cadence** (§1.2), never a global constant | config test over `FEED_CONFIG_PATH`; a two-provider test with different cadences |
| B-3 | **PROC-01 isolation**: one venue failing does not block another | fault injection — provider A times out for the whole window while provider B's attempts and responses continue |
| B-4 | Capture counts reconcile **against the Wave 1 `session_capture_counts` view**, which already models the no-result case: `attempts = results + no_result_at_seal`; `responses = ok results`; `failures = non-ok results + no_result_at_seal` | SQL test over a sealed session containing at least one attempt with no result |
| B-5 | `Accept-Encoding: identity` on every adapter request, plus the gzip round-trip fallback test | request-header test; existing round-trip test extended to the live adapters |
| B-6 | Payload bytes written **before** the DB commit | failure injection: kill between blob write and commit; assert an orphan blob and **no dangling reference** |
| B-7 | **MON-01 inputs** computable with correct denominators (section 9), including the **zero-attempt window** | SQL test; the empty window returns *unavailable with count zero*, never 0% |
| B-8 | **Per-venue** attempt, failure and cadence figures are derivable, and the seeded set spans ≥2 `failure_domain` values when >1 venue is seeded | SQL test grouping by `venue_id` |
| B-9 | **G1b-real**: a real session captured end to end under the approved schedule, sealed, raw rows immutable afterwards | session record plus the path `11`–`15g` rejection tests run against it |
| B-10 | No live-provider call occurs in `scripts/check` | socket guard over the default suite |
| B-11 | A per-session **attempt ceiling** is enforced, so a retry loop cannot spend the month's quota | unit test; the ceiling recorded in B13 |
| B-12 | `scripts/check --with-services` passes with Phase 5 merged | attached output |

B-4 was wrong in revision 1.0: it asserted `poll_attempts = poll_attempt_results`, which contradicts both
MON-01 and the repository's own `session_capture_counts` view, where `no_result_at_seal` is already a
column. An attempt whose process died has no result, and it is a **failure**, not an absence.

B-6 restates Wave 1's rule because it is load-bearing and easy to invert: **an orphan blob is recoverable
garbage; a dangling reference is an unreconstructible record.** Bytes first, always.

### Phase 6 — mapping, normalisation, derivation, thin detection

| # | Criterion | Evidence |
| --- | --- | --- |
| C-1 | `0007` creates the mapping layer; the application role is read-only on it (path `31`) | privilege test |
| C-2 | A mapping version is **G2-approved**, recorded, and referenced by every snapshot; two versions cannot be mixed (path `25`) | `DECISIONS.md` G2 row; rejection test for a mixed-version map row |
| C-3 | An ambiguous mapping is **quarantined with a reason** and never compared (VAL-01, VAL-04) | a fixture with two plausible canonical mappings; assert `ambiguous_mapping` and no `derived_quotes` |
| C-4 | The preimage's `outcome` field is pinned to `canonical_outcomes.id` and recorded | `DECISIONS.md` entry; identity test |
| D-1 | De-vig matches Build Plan §12's worked example to twelve places: `A 1.72 / B 2.30 → p(A) = 0.5721…` | unit test with the literal values |
| D-2 | An **incomplete outcome set** is excluded with a reason, never de-vigged (path `28`) | rejection test |
| D-3 | Golden identity vectors pass, including uppercase-hex, literal-`%`, canonical-decimal and sub-microsecond cases | `golden_v1.json` asserted in the gate |
| D-4 | **The 1.72/2.30 → 1.72/2.10 case**: both snapshots share **one** `venue_observations` row for A, and their `implied_probability` differs | the test in 3.10 — this is the one that proves the keys are right |
| D-5 | A **sealed** session gains a **second** derivation; the first stays byte-identical; the shared observation rows are **not** duplicated | integration test comparing all derived rows of derivation 1 before and after, plus an observation-row count |
| D-6 | `building → complete` is refused for **each** of the five clauses of 3.5 independently, and accepted once all five hold (path `23`) | **five refusal cases plus one acceptance**, each asserting the clause that rejected it: (a) session not `sealed`; (b) a `poll_response` with no `response_derivations` row; (c) a `derived` response with no `response_markets` row; (d) a `response_markets` row with no `market_derivations` row; (e) a `derived` `market_derivations` row with no snapshot |
| D-7 | **Dual-path equivalence**: the pure statistic flags identically live and in batch over one shared fixture | parity test |
| D-8 | The detector commits input identity, decision, comparison inputs, discrepancy and checkpoint in **one** transaction | integration test; plus a crash-between test asserting the snapshot is re-claimed and not double-counted |
| D-9 | **The backlog case of 4.1 produces a discrepancy.** Feed the 0.70/0.50 snapshot, let both settle to 0.50, then process the backlog — the discrepancy is recorded | the regression test for the §13 fault; **non-negotiable**, and written **before** the detector |
| D-10 | **The late-arrival case of 4.2 is consumed.** A snapshot committing after the checkpoint has passed its provider-time position is claimed on the next pass, exactly once | anti-join test; plus path `29`'s gapless-advance rejection test |
| D-11 | `insufficient_coverage`, `no_discrepancy` and `detection_error` are three distinct recorded decisions (DET-01, DET-03) | three tests, one per decision |
| D-12 | A discrepancy **cannot** be stored unlabelled or outside the recorded order (path `34`) | two rejection tests; plus an API response test showing the label |
| D-13 | Cross-**session** provenance is refused: a derivation of session A cannot reference a response, snapshot or confirmation of session B (path `32`) | one rejection test per relation |
| C-5 | **B15 landed**: the contract and fixtures carry `screening_label`, `threshold_ref` and `explanation_state: not_requested` before MR11 needs them | amendment in MR9; `check_contract.py` asserts all three on `DiscrepancySummary` and `DiscrepancyDetail`; fixtures updated; frontend rendering updated; Bernard notified |
| C-6 | **No fabricated explanation state.** A lint asserts no Wave 2 code path emits `queued`, `running`, `done`, `failed` or `deferred`, and no `explanation_jobs` row is written | lint plus a reader test asserting `not_requested` on a real Postgres-backed discrepancy |
| D-14 | **Two comparable live derived feeds** are ingested and the detector records a decision for each processed snapshot | an end-to-end live run with `detector_inputs` rows; a **qualifying** discrepancy is **not** required live — see below |
| D-15 | Cross-venue provenance is refused at every link of 3.2's chain, and the valid chain is accepted end to end | one rejection test per link, plus **one positive end-to-end provenance test** |
| D-16 | A scope cannot be repointed to another derivation, and an input from another derivation is refused (paths `36`, and `detector_inputs`' paired FKs) | two rejection tests |
| D-16b | A **second live scope** for one `(scope_key, derivation_id)` is refused, while distinct replay scopes are accepted (path `43`) | rejection test plus the positive replay case |
| D-17 | A market excluded inside an otherwise-derived response leaves a **durable per-market record with a reason**, and the derivation cannot complete without it (3.7, 3.5 clauses 3–4) | integration test over a two-market response, one good and one ambiguous |
| D-18 | `outcome_set_state = 'complete'` is **proved**: de-vig is refused at a partial canonical set and accepted at a full one (3.11) | both directions |
| D-19 | The live read routes serve **Postgres** rather than fixtures, selected by configuration, with no response-shape change **beyond B15** | reader-swap parity test; the contract test passes against the B15 contract; **blocked until C-5 and C-6 pass** |
| D-21 | **Golden parse fixtures**: recorded payloads with an asserted market count and key set, so the enumeration of 3.7a is evidenced and not assumed | one fixture per adapter, including a multi-market payload and a nested or ambiguous one |
| D-22 | An outcome membership from **another event** is refused **even when the completeness count is correct**, and the unmapped-outcome case is refused too (path `46`) | three tests: wrong event, right event but unmapped key, and the accepted correct pair |
| D-23 | **Initial-checkpoint race**: two workers starting simultaneously on a fresh scope yield one scope row, one checkpoint row, and each snapshot claimed exactly once (path `47`) | race test under the create-then-lock sequence of 4.2 |
| D-24 | A market excluded inside a derived response is enumerated, accounted and reasoned: `response_markets` has it, `market_derivations` marks it `excluded` with a market-level reason, and completion refuses until it does | integration test over a two-market payload |
| D-20 | `scripts/check --with-services --with-linux-shutdown` passes with all of Wave 2 merged | attached output, the wave's exit evidence |

**D-9 and D-10 are the criteria this wave exists to satisfy.** The others can be re-run later; a detector
shipped without them silently loses discrepancies — D-9 by comparing against the present, D-10 by never
comparing at all — and every record written before the fix is suspect.

### 7.1 A live qualifying discrepancy cannot be a pass condition

Revision 2.0's D-14 and exit criterion 7 required a **live provider** to produce a **qualifying**
discrepancy. That is not something we control: two venues may simply agree throughout the demo window, and
a correct system would then produce no flag. A criterion that can fail while everything works is not a
criterion — it is a wager on market behaviour, and the predictable response to failing it is to loosen the
threshold until something fires, which corrupts the measurement to pass the test.

The split:

| Must hold | How |
| --- | --- |
| A qualifying discrepancy is detected, with episode-free provenance and the label | **D-9**, on recorded fixtures. Deterministic. **Mandatory** |
| Two live venues ingest, derive, and the detector records a decision per snapshot | **D-14**, live. Any of the four decisions counts, including `no_discrepancy` |
| A qualifying discrepancy is *demonstrated* at Lab 3 | the live run if one occurs; otherwise a **clearly labelled replay** of the D-9 fixture |

Labelling the fallback is not a formality: presenting replay as live is a **BR-08 violation**, and §19
already requires that any fixture replay be labelled replay rather than called live. Exit criterion 7 is
reworded to match.

---

---

## 8 Requirement levels

`foundation` means the tests exercise what the requirement will later be measured on and **the requirement
is not satisfied by this wave**; `covered` means the tests establish the requirement itself.
`tests/requirements.txt` declares the level, every test carries `@pytest.mark.req(ids=..., level=...)`, and
the run **fails when a declared level is not evidenced**.

Each requirement below is **quoted from the SRS**, not paraphrased. Wave 1's `covered` claims were all
wrong precisely because that record stated levels from paraphrase. Quoting is the fix, and it is cheap.

### 8.1 Declared `foundation` at the start of Wave 2

| ID | The requirement, quoted | Why `foundation` |
| --- | --- | --- |
| **SCAL-01** | "EDGEWISE shall concurrently ingest and reconcile at least three independent configured venue feeds under the defined ingestion workload." | Wave 2 commits to **two**. **Unverified, see B13** |
| **PERF-02** | "End-to-end ingestion latency (≥3 venues) < 5 seconds" | Same three-venue dependency; the measurement boundary is B2's |
| **PERF-03** | "Live discrepancy flagged after triggering update — within 1 ingestion cycle" | The thin detector makes it measurable; the cadence is B13's and the cycle definition B2's |
| **MON-01** | "**The Quality Plan shall document and version** the criteria for up, degraded and down, applicable staleness limits, the rejection-rate numerator and denominator, and its rolling time window…" | A requirement **on the Quality Plan**, not on code. Wave 1 got this wrong once. Wave 2 produces the inputs (section 9) |
| **DET-01** | "When too few eligible comparable observations exist… record insufficient comparison coverage instead of reporting no discrepancy." | Implemented, but "the configured detection rule" is **B7's** and not approved |
| **DET-03** | "If the configured detection statistic is invalid or cannot be computed… record the detection error or ineligible state and shall not issue a discrepancy flag." | Same B7 dependency |
| **DET-05** | "Each committed qualifying discrepancy shall retain the compared observation snapshot, relevant timestamps, computed divergence/statistic, detector method and threshold/configuration reference, and detection time…" | Provenance is complete and schema-enforced, but `threshold_ref` points at a **provisional** threshold |
| **VAL-02** | "EDGEWISE shall not treat missing or unavailable input as zero, healthy status, or confirmed evidence; it shall compare only observations satisfying the active temporal alignment, freshness and comparability rules." | Those rules are **B2's** |
| **VAL-04** | "EDGEWISE shall compare only observations mapped to semantically equivalent event/outcome contracts… Ambiguous equivalence shall be excluded from detection." | Enforcement exists (path `28`); "active versioned comparability rules" is G2's |
| **DATA-04** | "EDGEWISE shall retain accepted normalised market observations, timestamps, provenance and stored market-status/closing data required to replay UC6 across the full semester evaluation period." | A full-semester retention claim cannot be evidenced in week 6 |
| **PROC-05** | "A valid late or out-of-order observation shall be retained as historical data under **the active ordering policy** and shall not replace a newer accepted live observation. A cycle returning no new observation shall not artificially refresh the timestamp of the last accepted observation. Storage and publication retries shall reconcile by stable observation identity…" | All three clauses implemented, but "the active ordering policy" is **B2's** |
| **IN-01** | "Each raw provider observation shall carry sufficient venue-specific event, outcome, price and observation-time data to identify it. EDGEWISE shall map accepted input to a documented common event/outcome identity and normalised comparable price before cross-venue detection." | Implemented in MR9; the mapping document is **G2's** |
| **PROC-01** | "EDGEWISE shall ingest, validate, reconcile and store observations from every configured venue through independent polling cycles or supported incoming provider updates. A failure in one venue shall not block ingestion from another." | Evidenced by B-3 for two venues; "every configured venue" is B13-dependent |
| **VAL-01** | "EDGEWISE shall quarantine malformed observations or ambiguous event/outcome mappings with a recorded reason." | Fully implemented in MR9/MR10; promotes — see 8.2 |

Carried forward unchanged from Wave 1, all `foundation`: **OPS-01, SEC-07, DATA-01, DATA-02, BR-03,
BR-04, PERF-08**.

### 8.2 Promotions this wave may earn, and what earns them

A conditional level cannot be expressed in `tests/requirements.txt` — the file declares one level and the
run fails if it is not evidenced. So **everything starts at `foundation`**, and a promotion is a tracked
edit inside the wave, in the MR that earns it, with the test named.

| ID | Promotes to `covered` when | Earned by | Unblocked by |
| --- | --- | --- | --- |
| **VAL-01** | quarantine is evidenced for all six `exclusion_reason` values, each asserted not to produce a derived quote | C-3 plus one test per reason | **G2** |
| **PROC-05** | the ordering policy is baselined and all three clauses are evidenced: late-but-retained, no-artificial-refresh, retry-reconciles-by-identity | D-3, D-8, D-10, plus the `value_changed = false` test | **B2** at G2 |
| **PROC-01** | venue isolation is evidenced for the **approved** venue set, whatever B13 settles | B-3 and B-8 extended to every seeded venue | **B13 + B1** |
| **DET-01** | — | — | **B7.** Stays `foundation` through Wave 2 |

If a promotion's gate does not close inside Wave 2, the requirement stays `foundation` and the reason is
recorded. **A level is never promoted to make a matrix look better.**

### 8.3 The traceability matrix

Unchanged mechanics: a filtered run marks the matrix **PARTIAL**, and only a full run may be attached as
MR evidence. The matrix is generated, never hand-written.

---

## 9 Feed-health inputs — produced here, consumed in Wave 3

Wave 2 makes MON-01's numbers **computable**; it does not implement the feed-health state machine. The
definitions are Build Plan §10's, corrected in revision 2.0 for the no-result case that Wave 1's view
already models:

```
attempts                   = terminal results + no_result_at_seal
responses                  = ok results
failures                   = non-ok results + no_result_at_seal
attempt-failure rate       = failures / attempts
observation-rejection rate = quotes rejected or quarantined / quotes parsed from accepted responses
```

An attempt with **no result at seal** is a failure, not an absence: the request was initiated and never
reached a terminal outcome. Counting only `poll_attempt_results` rows in the denominator — as revision 1.0
did — understates the failure rate by exactly the cases where the system itself broke, which is the worst
possible direction for a health metric to be wrong in.

The rejection rate's denominator is **quotes parsed from accepted responses**, not all quotes and not all
responses. A quote inside a response that never arrived was never parsed and does not belong in it.

**Zero attempts in the window means *unavailable with count zero*, never 0%.** BR-05 and VAL-02 both
forbid treating missing input as a healthy value, and a rate of 0% over an empty denominator reads as
perfect health when the truth is no information. Criterion B-7 tests the empty window specifically.

All figures must also be derivable **per venue**, not only per provider — criterion B-8, and the reason
`poll_attempts` gains `venue_id` in 2.2.

---

## 10 Merge requests

Stacked, following the Phase 1 decision: one branch per MR, each branched from the previous, with the
dependency stated in the MR description. Each targets `main`; Kelvin controls the merge.

| MR | Branch | Contents | Owner | Depends on |
| --- | --- | --- | --- | --- |
| **MR6** | — *folded into MR7* | this record; **B15**; W1-08; Build Plan §25 row; G1 evidence; B13 (incl. cadence), B1 | Aarnesh + Jun Hoa | — |
| **MR7** | `feat/adapter-protocol` | **MR6's documents**, then the `Adapter` protocol, two adapters, fixture recorder, G1b-syn | Jun Hoa + Aarnesh | branches from `chore/wave-1-exit`; **Wave 1 merged** before it merges |
| **MR8** | `feat/live-raw-capture` | `0006`; capture worker; session scheduling, drain, seal; **B11 record**; MON-01 inputs; G1b-real | Jun Hoa + Kelvin | MR7 + **B11** |
| **MR9** | `feat/mapping-and-normalisation` | `0007`; `normalise.py`; identity + golden vectors; the C-4 decision; **the B15 contract amendment (C-5, C-6)** | Aarnesh + Jun Hoa | MR8 + **G2** |
| **MR10** | `feat/derivation-layer` | `0008`, `0009`; guards; paths `16`–`28`, `32`, `33`, `35`, `37`–`40`, `42`, `44`–`46`; the 3.7a decision | Aarnesh | MR9 |
| **MR11** | `feat/thin-detector` | `0010`; recorded order; paths `29`, `30`, `34`, `36`, `41`, `43`, `47`; reader swap | Aarnesh | MR10 |
| **MR12** | `chore/wave-2-exit` | exit evidence, requirement-level promotions, lessons | Aarnesh | MR11 |

**MR6 is folded into MR7** (§13). The controlled documents are the **first commits** of that branch, so
the MR's history shows the record landing before the code it governs even though both are reviewed
together. The branch is cut from `chore/wave-1-exit`, because `DECISIONS.md` does not exist on `main` yet.

Each MR description links its backlog item and requirement/use-case IDs, names the gate or decision it
closes, and attaches acceptance evidence, test results and migration/rollback impact. Unfinished work
stays **draft**. No self-approval; no merging around a failed check. `scripts/check` output is the MR
evidence while the project has no runner, labelled a local run and never called a pipeline.

**Phase plans are not committed.** `docs/design/phases/WAVE-02-ingestion-and-derivation.md` is
gitignored; this record is the committed contract.

---

## 11 Out of scope — binding

| Deferred | Where it lands |
| --- | --- |
| `episodes`, DET-02 dedup policy, episode open/close/reopen | Wave 3 / G3b, week 7 |
| Frozen calibration, the FDR family, EW-D1 as approved (B7) | Wave 3, after G2's statistical sign-off |
| Feed-health **state machine** and `feed_health_events` | Wave 3, week 8 |
| The **third venue** | Wave 3, week 7, subject to B13 |
| LLM explanation, LangGraph, `explanation_jobs`, G5a | Phase 9. **Consequence:** every Wave 2 discrepancy reads `explanation_state: not_requested` — §4.4a |
| Backtesting, `backtest_runs`, manifests, UC3 | Phase 11 |
| Notification, outbox fan-out, `consumer_effects` | Phase 12 |
| Clerk integration, `PRIVILEGED_USER_IDS`, UC14 provisioning | Phase 10 |
| Redis detector projection | only after a **measured** need (Build Plan §05) |
| Native partitioning or Timescale | rejected: both force the partition key into every unique constraint, conflicting with the single-column observation identity in §09 |

The last row is a standing rejection, not an open option; DATA-01's mention of TimescaleDB is covered by
the **B3** record.

---

## 12 Exit evidence

Wave 2 is complete when, on the merge commit of MR12:

1. `scripts/check --with-services --with-linux-shutdown` passes and prints `ALL CHECKS RAN AND PASSED`.
2. The traceability matrix is **full**, not PARTIAL, and every declared level is evidenced.
3. The three meta-tests pass, and their negative suite still fails on each introduced omission.
4. Every path in section 5 has its rejection test **paired with the acceptance case that proves the
   refusal was the right one**, and every lock-guarded path its race test.
5. **D-9 and D-10 pass** — the backlog case produces a discrepancy, and the late arrival is consumed once.
6. G1, B13, B1, B11, G1b-syn, G1b-real and G2 each have their evidence recorded, or an explicit
   non-closure with a reason.
7. Two comparable live derived feeds have ingested, derived, and produced **recorded detector decisions**
   (D-14). A qualifying discrepancy is evidenced by **D-9 on fixtures**; if the live window produced one it
   is reported as live, and otherwise the Lab 3 demonstration uses a **clearly labelled replay** (7.1).

Raw gate output is attached to MR12. A gate is not claimed without it.

---

## 13 Binding status

A record that is uncommitted is not binding, and one reviewed after the code it governs is a description.

**Revision 3.3 changes how this is achieved, on Aarnesh's decision of 10 Oct 2026**, and the change is
recorded rather than quietly absorbed because it weakens a guarantee this section previously made.

Revisions 3.0 to 3.2 required a **separate docs-only MR6, branched from `main`**, reviewed and approved
before any Wave 2 code branch existed. That is not what we are doing. Two reasons, one practical and one
that was a genuine defect in the plan:

- **It could not be done as written.** `docs/quality/DECISIONS.md` does not exist on `origin/main` at all —
  Wave 1 is 57 commits ahead and unmerged. A branch off `main` carrying this record plus the B15 and W1-08
  entries would have transplanted Wave 1's entire decision log onto a Wave 2 docs MR, and conflicted when
  Wave 1 merges. The instruction to cut from `main` was mine and it was wrong.
- A separate review cycle for a document nobody can act on until Wave 1 merges buys a sequence guarantee at
  the cost of a round trip, on a six-person project where the same two people review both.

So:

1. This record, the **B15** entry, the **W1-08** entry and the Build Plan §25 row are committed **together
   with the first Wave 2 code**, on a branch cut from **`chore/wave-1-exit`**, not from `main`.
2. That MR is reviewed and approved — peer review plus Kelvin — **before it merges**, and the review covers
   the record and the code it governs together.
3. Revisions after approval are themselves MRs against this file, with the change log in section 14.

**What this costs, stated plainly.** The record is no longer approved *before* the code it constrains
exists; it is approved *with* it. A reviewer who disagrees with a clause in section 3 or 5 is then
disagreeing with code already written against it, which is a weaker position than disagreeing with a
specification. The mitigation is that the record is final and reviewable **now** — it has been through four
review rounds and is unchanged by this decision — so any objection can be raised against the document
before implementation starts, independently of when it is committed.

**What is unchanged:** Wave 2 implementation does not begin until Wave 1 is merged, and no gate in section
1 may be claimed before its evidence exists. Step 0 of the gate table is reworded to match.

---

## 14 Change log

**2.0 — 10 Oct 2026.** Nine review defects closed.

| # | Defect in 1.0 | Fix |
| --- | --- | --- |
| 1 | No DDL for the mapping layer or the detector's relations; paths `25`, `29`, `30` had no implementable mechanism | §3.3 and §4.3 added, with `detector_inputs`, `discrepancies`, `discrepancy_quotes` and the comparison-input provenance |
| 2 | Global `UNIQUE (identity_version, observation_identity)` on a derivation-scoped relation made **D-5 unsatisfiable** | §3.9: shared immutable `venue_observations` holds the identity; `outcome_quotes` becomes a membership. Refinement: the identity is mapping-dependent, so the relation is derived-layer, not raw |
| 3 | Cross-session provenance unenforced — a derivation of session A could reference a response from session B | §3.2: `session_id` plus paired composite FKs across the whole chain; path `32` |
| 4 | `snapshot_count` was an unverifiable claim; an `excluded` row could own snapshots | §3.7: column removed; composite FK on `is_derived` (path `33`); completion clause 3 |
| 5 | No late-arrival policy; a snapshot below the checkpoint was skipped forever | §4.2: anti-join discovery, dense detector-assigned `seq`, path `29`'s gapless advance, criterion D-10 |
| 6 | B-2 required a "B2 cadence" while G1b-real precedes G2 | §1.2: cadence belongs to G1/B13/B1; B2 keeps freshness, alignment, comparability and health. Raised for G2 confirmation, with a Build Plan §12 amendment flagged |
| 7 | B-4 asserted `poll_attempts = poll_attempt_results`, contradicting MON-01 **and** Wave 1's own `session_capture_counts` view | §9 and B-4 corrected to count `no_result_at_seal` as a failure |
| 8 | `poll_attempts` recorded no venue, so per-venue cadence, failure and independence were not evidenceable | §2.2: `venues` moves to `0006`; `poll_attempts.venue_id` added with a composite FK; criterion B-8 |
| 9 | B11 sat in MR6, so MR7 inherited a dependency G1b-syn does not have | B11 moves to MR8; gate steps 5 and 6 reordered; MR6 made docs-only and independent of Wave 1 |

Also: a per-session attempt ceiling (B-11), `mixed_timestamp_basis` as an exclusion reason, the
`screening_label` CHECK making B9 schema-enforced, and section 13.

**3.0 — 10 Oct 2026.** Four P0 and four P1 review defects closed. Every structural fix below was probed
against PostgreSQL 16 before being written down (§3.14).

| # | Defect in 2.0 | Fix |
| --- | --- | --- |
| P0-1 | Canonical identity contradicted mapping versioning: `mapping_version` on `canonical_outcomes` meant a revised mapping produced new ids, so the "stable" identity changed on every revision | §3.3: canonical events and outcomes are **stable semantic entities with no `mapping_version`**; only the mapping artefacts are versioned. Event-agreement FKs replace version-matching and are strictly stronger. **Second-order fix:** `venue_observations` also had to drop `provider_market_id`, which is itself version-scoped, or the collision returned — §3.9 |
| P0-2 | Provenance could be relabelled across venues: response from A → snapshot declared B; membership citing another venue's observation; `discrepancy_quotes.venue_id` unconstrained | §3.2: `venue_id` carried through `poll_responses` and the full chain, with paired composite FKs at every link. Paths `37`, `40`, `41`, `35`. Criterion D-15 adds **a positive end-to-end provenance test**, not only refusals |
| P0-3 | `detector_checkpoints.derivation_id` was mutable, so a scope with dense history could be repointed | §4.3: `detector_scopes` holds the derivation as part of scope identity and is frozen (path `36`); the checkpoint keeps **no derivation to repoint**. `discrepancies.is_live` is forced to agree with its scope, making BR-08 structural |
| P0-4 | Response-level accounting lost market-level exclusions: one response with one good and one ambiguous market was recorded `derived`, and the ambiguity left no record | §3.7: `market_derivations` per market, with the exclusion vocabulary **split by level**; completion clauses 3–4 prove every market was handled. Criterion D-17 |
| P1-a | A confirmation's response could differ from its snapshot's, needing only a shared session | §3.12: `(market_snapshot_id, poll_response_id)` FK enforces equality; cross-response confirmation documented as **not** a semantic of this system. Path `42` |
| P1-b | `outcome_set_state = 'complete'` was asserted and never checked, so de-vig could run on a partial set | §3.11: trigger proving coverage of the event's full non-retired canonical set at `derived_quotes` insert. Verified both directions. Criterion D-18 |
| P1-c | The Wave 1 contract has no `screening_label` or `threshold_ref`, while D-12 required an API test showing the label | Criterion **C-5**: contract and fixture amendment in **MR9**, before MR11 needs it, with a `check_contract.py` assertion. Verified absent: `DiscrepancySummary` and `DiscrepancyDetail` carry neither field today |
| P1-d | D-14 and exit criterion 7 required a **live** qualifying discrepancy — nondeterministic, and the predictable response to failing it is to loosen the threshold | §7.1: D-9 on fixtures is the mandatory proof; the live run must show ingestion and recorded decisions; a qualifying discrepancy is demonstrated by **clearly labelled replay** if the live window produces none |

Unchanged and reaffirmed: **D-9 exactly as written**, the layer boundary, the `building → complete` entry
precondition, the declarative order key, the owner-written mapping layer, and starting every requirement at
`foundation`.

**3.1 — 10 Oct 2026.** Three integrity defects and two reference errors. All five structural fixes probed
before being written down.

| # | Defect in 3.0 | Fix |
| --- | --- | --- |
| 1 | `UNIQUE (scope_key, derivation_id, run_id)` permitted **multiple live scopes**, because `NULL`s compare distinct — each consuming the same snapshots and emitting duplicate live discrepancies | §4.3: two **partial unique indexes**, one per case. The defect was demonstrated under the old constraint before the fix was written. `UNIQUE NULLS NOT DISTINCT` probed and rejected with the reason. Path `43`, criterion D-16b |
| 2 | *"Every market was handled"* was still unprovable: `market_derivations` records what the deriver **chose** to account for, so an early loop break produced self-consistent, incomplete accounting with no VAL-01 reason for the vanished markets | §3.7a: `response_markets`, an immutable per-response enumeration written in its own transaction **before** any accounting; `market_derivations` FKs to it; completion clause 4 proves the bijection. Residual stated plainly — parser correctness is a different problem, evidenced by golden parse fixtures (D-21). Paths `44`, `45`, criterion D-24 |
| 3 | An outcome membership was not bound to its snapshot's mapped event, and **the completeness trigger counts without judging** — two outcomes of another event satisfied a count of two | §3.9: `outcome_quotes` carries `event_id`, `provider_market_id`, `provider_outcome_key` and four more FKs, the strongest being the `venue_outcome_map` triple, so a membership must be the outcome the approved map assigns. §3.11 now states that the count is sound only *because* of those FKs. Path `46`, criterion D-22 |
| 4 | `quote_confirmations` keyed `(derivation_id, poll_response_id, canonical_outcome_id)` **rejected a legitimate confirmation** when one response carried two markets mapping to the same canonical outcome | §3.12: keyed `(market_snapshot_id, canonical_outcome_id)`. Retry absorption still holds, because a retry maps to the same snapshot. Both halves verified |
| 5 | `D-16` was used twice — detector-scope integrity and the full check command | The check command is now **D-20**. New criteria D-21 to D-24 |

Also added: the **create-then-lock** initial-checkpoint sequence (§4.2), because `FOR UPDATE` on a
nonexistent row locks nothing and two workers would both create a checkpoint and both proceed to discovery
— path `47`, criterion D-23.

**A process change, not a content change.** Four of this session's probes were wrong in the same way: the
negative case failed on a different constraint than the one under test. Every rejection test in this wave
is now specified as a **pair** — refusal and acceptance, written together — and must assert *which*
constraint rejected it. §3.14 has the four cases, and exit criterion 4 carries the requirement.

**3.2 — 10 Oct 2026.** Three corrections; the first was blocking an acceptance criterion.

| # | Defect in 3.1 | Fix |
| --- | --- | --- |
| 1 | **D-19 could not have served real data truthfully.** `explanation_state` is required and its enum has five values, none of which describes a discrepancy with no explanation job — `deferred` in particular asserts the budget guard fired. A Postgres-backed reader had to lie or fail the contract | §4.4a: new state **`not_requested`**, chosen over nullability with the reasoning stated (exhaustive frontend handling; it is a state, not an absent value; nullability is no less breaking). Folded with `screening_label` and `threshold_ref` into one change request, **B15**, landed in MR9. Criteria C-5 widened, **C-6** added to forbid fabricating a state, and D-19 blocked until both pass |
| 2 | The create-then-lock example selected the scope with `run_id IS NULL`, so it always found the live scope and could not initialise a replay one | §4.2: `run_id IS NOT DISTINCT FROM :run_id` — `=` never matches NULL and `IS NULL` matches only live. D-23 must now cover a live **and** a replay scope |
| 3 | Path `23` and D-6 still described the two-clause completion rule after §3.5 had grown to five, so the record **understated its own guarantee** | Both rewritten to name all five clauses; D-6 now requires **five refusal cases plus one acceptance**, each asserting the clause that rejected it |

At this revision, this record is a draft on `chore/wave-1-exit`; it becomes binding after the baseline
commit is reviewed and approved. The previous revision's instruction to cut a separate MR6 from
`origin/main` is superseded by revision 3.3 below.

**3.5 (proposed, pending peer review and Kelvin's approval) — 11 Oct 2026.** Response-level vocabulary
gains `empty_order_book`. Live Kalshi books for multivariate combo markets were well-formed but had no
resting levels and were recorded as `malformed_response`, conflating a liquidity fact with a format
defect. Migration `0013` widens the response CHECK (now named
`response_derivations_exclusion_reason_check`); market-level values remain refused. A structurally
invalid book is still `malformed_payload`. Not binding until this revision is reviewed.

**3.4 — 10 Oct 2026.** B16 defines Identity v2: v1 remains immutable; Wave 2 observations require
`identity_version = 2`; the digest includes format and distinct decimal odds; malformed price-less
observations are rejected before identity assignment. Golden v2 vectors cover value, repeatability,
field distinction, format distinction, and empty-price rejection.

**3.3 — 10 Oct 2026.** One process change, no technical change.

MR6 is **folded into MR7** rather than being a separate docs-only MR branched from `main`. Decided by
Aarnesh. The record's own instruction to cut from `main` was not executable: `docs/quality/DECISIONS.md`
does not exist on `origin/main`, which is 57 commits behind `chore/wave-1-exit`, so that branch would have
carried Wave 1's whole decision log onto a Wave 2 docs MR and conflicted on Wave 1's merge.

Section 13 is rewritten to say what we are doing and **what it costs** — the record is approved *with* the
first code rather than *before* it — along with the mitigation: the document is final now and can be
objected to before implementation starts. Gate step 0, gate step 1 and the section 10 MR table are reworded
to match. No clause in sections 2 to 12 changes.
