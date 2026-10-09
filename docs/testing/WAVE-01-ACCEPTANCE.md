# Wave 1 — binding scope, contracts and acceptance

**Tracked and reviewable. Created before implementation, not at the wave exit.**\
Covers Phase 2 (API contract and routes) and Phase 3 / G3a (raw-capture foundation).\
Governing baseline: **UCM v1.8** · **SRS v1.8** · **QP v0.10** · **Build Plan** · decisions in `docs/quality/DECISIONS.md`

Phase plans are working documents and are not committed, so everything binding lives here: the endpoint inventory, the raw-capture lifecycle and its transition matrix, the in-scope integrity registry, MR ownership and dependencies, the acceptance tests, and the D6 disposition. The narrative and rationale sit in `docs/design/phases/WAVE-01-api-and-g3a.md`.

---

## 1. Prerequisites

| Prerequisite | State |
| --- | --- |
| **Phase 1 merged** | Branch `feat/phase-1-bootstrap` is **pushed and up to date with origin**. The blockers are **peer review, independent clean-clone evidence, and the release manager's approval** — not unpushed work |
| Independent clean-clone check (Phase 1 criterion 1) | **Open, and cannot be author-run.** Fresh clone, follow the README, `scripts/check --with-services --with-linux-shutdown`, attach |
| **PR-01** · **B3** · **B14** | Merged / approved 9 Oct |
| **B11** session-scoped operation | Not baselined. **Not a Wave 1 blocker** — §3 is a storage primitive and enacts no schedule |
| **G2** policy sign-off | Not held. **Not a Wave 1 blocker** — derivation is excluded |
| **D6** backup target | **Open, and now a gating decision.** See §7 |

---

## 2. Endpoint operation inventory

**A0 adds 17 operations** across 12 paths. Existing: 5 paths / 5 operations. **Wave 1 total: 17 paths, 22 operations.**

| # | Operation | UC | Implemented in |
| --- | --- | --- | --- |
| 1 | `GET /health` | — | Phase 1 ✓ |
| 2 | `GET /ready` | — | Phase 1 ✓ |
| 3 | `GET /api/discrepancies` | UC1 | **A1** |
| 4 | `GET /api/discrepancies/{id}` | UC2 | **A1** |
| 5 | `GET /api/feeds/health` | UC10 | **A1** |
| 6 | `GET /api/sessions` | — | **A1** |
| 7 | `GET /api/sessions/{id}` | — | **A1** |
| 8 | `GET /api/me` | UC14 | **A1** (shape); Clerk in Phase 10 |
| 9 | `GET /api/backtests` | UC3 | Wave 4 |
| 10 | `GET /api/backtests/{id}` | UC3 | Wave 4 |
| 11 | `POST /api/backtests` | UC3 | Wave 4 |
| 12 | `GET /api/analytics` | UC4 | Wave 4 |
| 13 | `GET /api/exports/{run_id}.csv` | UC9 | Wave 5 |
| 14 | `GET /api/config` | UC8 | Wave 5 |
| 15 | `PUT /api/config` | UC8 | Wave 5 |
| 16 | `GET /api/prefs` | UC16 | Wave 5 |
| 17 | `PUT /api/prefs` | UC16 | Wave 5 |
| 18 | `GET /api/eval-datasets` | UC12 | Wave 4 |
| 19 | `GET /api/eval-datasets/{id}` | UC12 | Wave 4 |
| 20 | `POST /api/eval-datasets` | UC12 | Wave 4 |
| 21 | `POST /api/eval-datasets/{id}/freeze` | UC12 | Wave 4 |
| 22 | `GET /api/eval-datasets/{id}/packet` | UC12 | Wave 4 |

**A0-0 is machine-checked**: a test asserts the contract contains exactly these 22 operations, so the inventory and the document cannot drift.

### 2.1 Authentication — resolving a three-way contradiction

Build Plan §16 says *"Every route is behind Clerk."* The published contract says **nothing at all** about security — no scheme, no `security` block — although §19 requires it to express authorization failures, and the 401/403 fixtures exist without a scheme to produce them. The Wave 1 plan said the routes were unauthenticated. **Three sources, three stories.**

**Resolution, and it is not "defer auth".**

1. **A0 declares the scheme.** `securitySchemes.bearerAuth` (HTTP bearer, JWT), applied to **every `/api/*` operation**, with `401` and `403` responses. The contract then matches Build Plan §16, and the frontend knows to send a token.
2. **A1 implements a fail-closed boundary**, not Clerk. One dependency on every `/api/*` route:
   - `EDGEWISE_AUTH_MODE=required` is the **default**. With no verifier configured — Clerk is Phase 10 — a protected route answers **`501 Not Implemented`**, never `200`.
   - `EDGEWISE_AUTH_MODE=disabled` serves the fixture routes anonymously, and is the Wave 1 development setting.
   - **Startup refuses `disabled` when `EDGEWISE_ENVIRONMENT != "development"`**, alongside the existing privilege assertion. Deployed configuration cannot serve `/api/*` without auth.
3. **Phase 10 replaces the verifier only.** Route code and contract do not change.

So the default is deny, the bypass is explicit, development-only and enforced at startup — and nothing ships anonymously while claiming to be protected.

---

## 3. Raw-capture lifecycle

### 3.1 The defect this replaces

Revision 2.0 declared one `poll_attempts` row per request **initiated**, carrying a `NOT NULL outcome` constrained to `ok｜timeout｜http_error｜rate_limited`. **At initiation that outcome is unknowable.** Writing the row only on completion loses crashed and in-flight attempts — which destroys the MON-01 denominator the design exists to provide. The lifecycle was impossible as specified.

Revision 2.0 also required the session to be `active` for **every** capture write, which would reject a legitimate response arriving during `closing` or `draining` — states the operating model defines precisely so accepted work can finish.

### 3.2 Three append-only relations, no `UPDATE` anywhere

```sql
CREATE TABLE providers (
  id           bigserial PRIMARY KEY,
  slug         text NOT NULL UNIQUE,        -- stable key used by config and fixtures
  display_name text NOT NULL,
  domain       text NOT NULL,               -- failure-domain grouping for B1's topology
  created_at   timestamptz NOT NULL DEFAULT now()
);

-- (1) The initiation fact. Immutable the instant it exists.
CREATE TABLE poll_attempts (
  id             bigserial PRIMARY KEY,
  session_id     bigint NOT NULL REFERENCES collection_sessions(id) ON DELETE RESTRICT,
  provider_id    bigint NOT NULL REFERENCES providers(id) ON DELETE RESTRICT,
  requested_at   timestamptz NOT NULL,
  request_digest bytea NOT NULL CHECK (octet_length(request_digest) = 32),
  UNIQUE (id, session_id)
);

-- (2) The terminal outcome. Zero or one per attempt; absence means unresolved.
CREATE TABLE poll_attempt_results (
  attempt_id   bigint PRIMARY KEY REFERENCES poll_attempts(id) ON DELETE RESTRICT,
  session_id   bigint NOT NULL,
  outcome      text NOT NULL CHECK (outcome IN ('ok','timeout','http_error','rate_limited')),
  completed_at timestamptz NOT NULL,
  http_status  int,
  error_class  text,
  UNIQUE (attempt_id, session_id),
  FOREIGN KEY (attempt_id, session_id)
    REFERENCES poll_attempts (id, session_id) ON DELETE RESTRICT,
  CHECK ((outcome = 'ok') = (http_status IS NOT NULL))
);

-- (3) The body. Only for a result whose outcome is 'ok'.
CREATE TABLE poll_responses (
  id               bigserial PRIMARY KEY,
  attempt_id       bigint NOT NULL UNIQUE REFERENCES poll_attempt_results(attempt_id)
                     ON DELETE RESTRICT,
  session_id       bigint NOT NULL,
  received_at      timestamptz NOT NULL,
  body_sha256      bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
  payload_ref      text  NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
  content_encoding text,
  UNIQUE (id, session_id),
  FOREIGN KEY (attempt_id, session_id)
    REFERENCES poll_attempt_results (attempt_id, session_id) ON DELETE RESTRICT,
  -- The reference and the digest cannot disagree: one is derived from the other.
  CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
);
```

**Splitting initiation from outcome keeps the whole raw layer append-only.** No column is ever updated, so "raw capture is immutable" is an absolute rather than "immutable except one field" — and the alternative, a one-time `initiated → terminal` transition on the attempt row, would have made `poll_attempts` mutable and needed its own state machine.

**MON-01, now computable.** Denominator: every `poll_attempts` row. Failures: results with `outcome <> 'ok'`, **plus attempts with no result at seal time** — crashed or in-flight — reported distinctly as `no_result_at_seal` rather than folded into a provider failure. Zero attempts in a window is **unavailable with count zero**, never 0% (BR-05).

### 3.3 Write admissibility, by session state

| Write | `planned` | `active` | `closing` | `draining` | `sealed` | `failed` |
| --- | --- | --- | --- | --- | --- | --- |
| `poll_attempts` INSERT | ✗ | **✓** | ✗ | ✗ | ✗ | ✗ |
| `poll_attempt_results` INSERT | ✗ | **✓** | **✓** | **✓** | ✗ | ✗ |
| `poll_responses` INSERT | ✗ | **✓** | **✓** | **✓** | ✗ | ✗ |
| any `UPDATE` or `DELETE` on the three | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

Two lock helpers, because one predicate cannot express both rules:

```sql
-- attempts: new work, active only
CREATE FUNCTION assert_session_active() RETURNS trigger AS $$
DECLARE s text;
BEGIN
  SELECT state INTO s FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
  IF s IS NULL THEN RAISE EXCEPTION 'session % does not exist', NEW.session_id; END IF;
  IF s <> 'active' THEN
    RAISE EXCEPTION 'session % is %: new attempts are not accepted', NEW.session_id, s;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

-- results and responses: finishing accepted work, through drain
CREATE FUNCTION assert_session_not_sealed() RETURNS trigger AS $$
DECLARE s text;
BEGIN
  SELECT state INTO s FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
  IF s IS NULL THEN RAISE EXCEPTION 'session % does not exist', NEW.session_id; END IF;
  IF s NOT IN ('active','closing','draining') THEN
    RAISE EXCEPTION 'session % is %: captures are closed', NEW.session_id, s;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
```

**The sealing race.** The insert triggers take `FOR SHARE` on the session row. The sealing `UPDATE collection_sessions SET state='sealed'` takes an exclusive row lock as a matter of course, which conflicts with `FOR SHARE` — so sealing **waits** for in-flight inserts to commit, and once it holds the row, a later insert blocks, then re-reads `sealed` and is refused. No explicit `FOR UPDATE` is required in the sealing trigger; the `UPDATE` already provides it.

Only two serialisations are admissible, and both are tested (§6, B-2):

| Order | Insert | Session ends | Invariant |
| --- | --- | --- | --- |
| Insert commits first | **succeeds** | `sealed`, capture included | holds |
| Seal commits first | **refused** | `sealed`, capture absent | holds |

In both: **no capture row exists whose session was not in an admissible state when it was written.**

### 3.4 `collection_sessions` transition matrix

The diagram was not a specification. This is.

| Target state | Legal origins | Required on entry | Forbidden |
| --- | --- | --- | --- |
| `planned` | *(insert only)* | `planned_start`, `planned_end`, `planned_end > planned_start` | Any `opened_at`, `closed_at`, `sealed_at`, `drain_outcome`, `failure_reason` |
| `active` | `planned` | `opened_at` set | `closed_at`, `sealed_at`, `drain_outcome`, `failure_reason` |
| `closing` | `active` | `closed_at` set | `sealed_at`, `drain_outcome`, `failure_reason` |
| `draining` | `closing` | — | `sealed_at`, `drain_outcome`, `failure_reason` |
| `sealed` | **`draining` only** | `sealed_at` set, `drain_outcome ∈ complete｜incomplete` | `failure_reason` |
| `failed` | `active`, `closing`, `draining` — **never `planned`, never `sealed`** | `failure_reason` non-empty | `drain_outcome` |

Additional invariants, each with a test:

- **`sealed` and `failed` are terminal**: no `UPDATE` of any column, including a same-state write.
- **Timestamps are write-once.** Once `opened_at`, `closed_at` or `sealed_at` is non-null it cannot change or be nulled.
- **`failure_reason` is write-once** and only on the transition into `failed`.
- **`drain_outcome` is write-once** and only on the transition into `sealed`.
- `is_sealed` is `GENERATED ALWAYS AS (state = 'sealed') STORED`, with `UNIQUE (id, is_sealed)` — the target of the Wave 4 composite foreign key that makes **path 1** impossible.
- **`failed` can never become `sealed`**, so by that key a failed session can never be run input.

### 3.5 `providers` policy

- **`slug` is unique and immutable** (trigger), because configuration and fixtures reference it.
- **Deletion:** `ON DELETE RESTRICT` from `poll_attempts`; the application role has no `DELETE`, and no `INSERT` or `UPDATE` either — providers are configuration, not application data.
- **Seeding is change-controlled and deferred.** `0003` creates the table **empty**. A separate `0006_seed_providers` lands with B1's approved topology, because provider identity is exactly what B1 and the G1 spike decide. Tests create their own rows; local development seeds through `make seed`.
- **Grants:** `SELECT` to the application role; everything else to the owning role.

### 3.6 Payload provenance

- **Format and agreement are enforced in the schema.** `payload_ref ~ '^sha256:[0-9a-f]{64}$'`, `octet_length(body_sha256) = 32`, and `payload_ref = 'sha256:' || encode(body_sha256,'hex')` — so the reference and the digest **cannot disagree**, which removes the mismatch class rather than testing for it.
- **Bytes are written to the content-addressed store before the database commit.** If the commit then fails, the result is an **orphan blob** — harmless, content-addressed, and collectable. The reverse order would leave a **dangling reference**, which is corruption.
- **Reject on read** when a referenced blob is missing, or when its bytes do not hash to its reference.
- **Orphan sweep**: an operator task deleting unreferenced blobs older than a configured age, run only against a non-active store, never inside a session. Privileged.
- **The restore drill verifies every database reference resolves and hashes correctly**, not merely that row counts match.

---

## 4. In-scope integrity registry

**Revision 2.0 claimed "all 35 paths are registered now." That was documentation presented as coverage** — most of those paths belong to relations later waves create, so the registry would have asserted protection that no test could exercise. Replaced by a rule:

1. **Every operation on every relation that exists in the current migration has a disposition** — `guarded-by-lock`, `guarded-by-trigger`, `guarded-by-constraint`, `guarded-by-privilege`, or `unrestricted-by-design` with a written reason.
2. **Every later MR adding a relation adds its dispositions plus behavioural and race tests.** The table-coverage meta-test fails otherwise, so this is enforced rather than requested.
3. **Future paths stay in the Build Plan as planned, not covered.** The design document lists all 35; the registry lists what exists.

### Wave 1 in-scope paths

| Path | Write | Guard |
| --- | --- | --- |
| 11 (raw half) | `UPDATE`/`DELETE` raw captures of a non-active session | trigger |
| 12 | `UPDATE`/`DELETE` `poll_responses` | trigger — append-only, always |
| 13 | `INSERT` `poll_responses` after seal | **lock** (`assert_session_not_sealed`) |
| 14 | `UPDATE`/`DELETE` `poll_attempts` | trigger — append-only, always |
| 15 | `INSERT` `poll_attempts` outside `active` | **lock** (`assert_session_active`) |
| **15b** | `INSERT` `poll_attempt_results` after seal | **lock** (`assert_session_not_sealed`) — *new in 2.1* |
| **15c** | `UPDATE`/`DELETE` `poll_attempt_results` | trigger — append-only |
| **15d** | `INSERT` a result or response whose attempt belongs to another session | composite FK sharing `session_id` |
| **15e** | `INSERT` a `poll_response` for a result whose outcome is not `ok` | FK to `poll_attempt_results` + `CHECK` |
| 20 | Repoint a `payload_ref` or `body_sha256` | trigger + the agreement `CHECK` |
| 21 | Delete payload bytes | privilege |
| 22 | `TRUNCATE` any relation | privilege |
| **22b** | `UPDATE` `providers.slug` | trigger |
| **22c** | `INSERT`/`UPDATE`/`DELETE` `providers` as the application role | privilege |

Session-state transitions are covered by the matrix in §3.4 and its tests.

---

## 5. MRs, ownership and dependencies

| Type | MR | Branch | Owner | Depends on |
| --- | --- | --- | --- | --- |
| Prerequisite documentation | **A0** — OpenAPI and fixtures only | `docs/api-contract-v2` | Aarnesh | Phase 1 merged |
| **Phase 2 implementation** | **A1** — reader protocols, fixture-backed routes, auth boundary, contract tests | `feat/phase-2-api-contract` | Aarnesh | A0 |
| **G3a implementation** | **B1** — migrations, raw capture, integrity, privileges | `feat/g3a-data-foundation` | Aarnesh (+ Jun Hoa payload store, Kelvin privileges/backup) | Phase 1 merged |
| Frontend | **D1** — delegated, fixture-driven | `feat/frontend-views` | delegate | **A0 only** |
| Integration and acceptance | **C1** — Postgres session-reader swap, wave evidence | `chore/wave-1-exit` | Aarnesh | A1 + B1 + D1 |

**A0 merges first and fast** — spec and JSON, reviewable in under an hour, and it unblocks the delegate. Then **B1, A1 and D1 run in parallel.**

Within B1 the commit order is `0002` sessions → `0003` providers and raw capture → `0004` integrity guards → `0005` privileges → meta-tests. **The migration revisions are the pre-agreed split points** if review finds B1 too large, decided now rather than mid-review.

---

## 6. Acceptance criteria

### A0 — contract

**A0-0** the contract contains **exactly the 22 operations** in §2, machine-checked. **A0-1** `openapi.yaml` validates. **A0-2** every fixture validates against its schema. **A0-3** fixtures exist for: every explanation job state and both result classifications; empty feed; `analytics.unavailable` and `analytics.insufficient`; `me.analyst`, `me.privileged`, `me.pending`; `evaldataset.draft`, `.frozen`, `.packet` (showing the excluded fields and manifest digest); backtest `queued｜running｜completed｜partial｜failed｜aborted`; sessions `list｜sealed｜failed`; errors `401｜403｜404｜409｜422｜503`. **A0-4** `securitySchemes.bearerAuth` is declared and applied to every `/api/*` operation, each with `401` and `403`. **A0-5** version metadata appears in every response whose meaning depends on it. **A0-6** no route code in the diff.

### A1 — routes

**A-1** every implemented route validates against the contract, response **and** error shapes. **A-2** each fixture round-trips through its route unchanged. **A-3** cursor pagination: stable order, no duplicates or gaps, opaque cursor. **A-4** filters behave; an unknown filter is a client error, not silently ignored. **A-5** the feed filters on `is_live` (BR-08). **A-6** `/api/feeds/health` reports `unknown` for a venue with no data (BR-05). **A-7** `/api/sessions` matches the contract against the fixture reader. **A-8** `GET /api/me` renders all three outcomes including `pending`. **A-9** **no migration and no write path in the diff — asserted, not assumed.** **A-10** auth is fail-closed: with `AUTH_MODE=required` and no verifier a protected route answers `501`; with `disabled` it serves; **startup refuses `disabled` outside development.**

### B1 — G3a

**B-1** a rejection test per in-scope path in §4. **B-2** race tests for **13, 15 and 15b**: two concurrent transactions, one writing a capture and one sealing; the outcome is **one of exactly the two serialisations in §3.3**, and in both **no capture exists whose session was not in an admissible state when written**. **B-3** the full transition matrix of §3.4: every legal origin accepted, every illegal origin refused, required fields enforced, forbidden fields refused, timestamps and `failure_reason` and `drain_outcome` write-once, both terminal states immutable. **B-4** attempt completion: a result may be inserted during `active`, `closing` and `draining`, refused after `sealed` or `failed`, and **no second result for the same attempt**. **B-5** a response is refused when its result's outcome is not `ok`, and when its attempt belongs to another session. **B-6** attempts without a result at seal are counted and reported as `no_result_at_seal`, distinct from a provider failure. **B-7/8/9** the three meta-tests, **each verified to fail** when its class of omission is introduced. **B-10** migration round-trip twice for `0002`–`0005`. **B-11** schema assertions pinned to **these revisions**, not `head`. **B-12** privileges: `TRUNCATE`, session `DELETE`, `DISABLE TRIGGER`, `DROP`, and any write to `providers` all refused as the application role. **B-13** payload store: write-once; bytes written before commit; a missing or mismatched blob rejected on read; `payload_ref`/`body_sha256` immutable; the agreement `CHECK` rejects a disagreeing pair. **B-14** gzip round-trip. **B-15** orphan sweep deletes an unreferenced blob and **never** a referenced one.

### D1 — frontend

**Mandatory for the wave exit:** feed (UC1), report (UC2), feed health (UC10), sessions. Each with loading, error and empty states; all five job states and both result classifications rendering distinctly with **`unresolved` not reading as an error**; `unavailable` never zero; cached or demo data labelled (BR-08); `401`/`403` handled as states; nothing suggesting acting on a price (BR-01); a Vitest test per view covering a happy path and one failure or empty state; `npm run build` clean.

**Optional, and explicitly not blocking the exit:** analytics, backtests, config, dataset administration and the write-form stubs. Fixture shells if time allows. Where built, analytics must show coverage and accuracy as **separate** figures with denominators (EVAL-11), and the dataset freeze must require explicit confirmation showing what will be frozen (EVAL-01).

### C1 — wave exit

**C-1** `/api/sessions` on the **Postgres** reader satisfies the same contract tests that passed against the fixture reader, **with no route change**. **C-2** full gate green — `scripts/check --with-services --with-linux-shutdown`, attached as a local run on a named machine, **generated after the final commit**. **C-3** traceability shows **DATA-01, BR-03/04, SEC-07, PROC-05 at `covered`**. **C-4** frontend smoke against the running API for the four mandatory views. **C-5** this record updated with evidence. **C-6** ERD matches the migrated schema.

---

## 7. D6 disposition — backup, split

Revision 2.0 required a backup and restore drill as B1 evidence while **D6 has not chosen a backup target.** A drill against no agreed target cannot evidence DATA-02. Split:

| | Scope | When | Claims |
| --- | --- | --- | --- |
| **B-16a** | **Local disposable restore drill.** `pg_dump` and restore into a fresh disposable database; row counts, primary keys and `body_sha256` match; **every `payload_ref` resolves and hashes correctly** | **B1 evidence** | That the schema and payload store round-trip. **Does not claim DATA-02** |
| **B-16b** | **Real backup and restore drill** against the D6 target, with the recovery-point and recovery-time objectives measured | **After D6**, before real capture | DATA-02 and QP M10 |

**D6 is therefore a predecessor of real capture, not of B1.** DATA-02 stays at `foundation` in the traceability matrix until B-16b passes, and the matrix fails if a declared level is not evidenced — so the claim cannot be made early by accident.

---

## 8. Requirement levels claimed

| ID | Level | Basis |
| --- | --- | --- |
| **DATA-01** | **covered** | The raw-capture schema exists and is authoritative |
| **BR-03 / BR-04** | **covered** (capture only) | Attempt, result, response and payload provenance recorded and immutable |
| **SEC-07** | **covered** (capture path) | Metadata redacted before persistence; credential-in-body is an incident; auth fail-closed |
| **PROC-05** | **covered** (capture only) | `requested_at`, `completed_at`, `received_at` are three columns, never collapsed |
| **MON-01** | **covered** (denominator) | The attempt/result split makes the rate computable, including `no_result_at_seal` |
| **DATA-02** | foundation | Until **B-16b** against the D6 target |
| **OPS-01** | foundation | Capture failures now have identifiers worth logging |
| **PROC-04** | foundation | `GET /api/me` shape and the `pending` state; provisioning itself is Phase 10 |

These are the project's first `covered` claims. The traceability run fails if a declared level is not evidenced, so each is a commitment rather than a label.
