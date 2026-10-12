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

**A0 adds 17 operations** across 13 paths. Existing: 5 paths / 5 operations. **Wave 1 total: 18 paths, 22 operations.** (Revision 1 said 12 and 17 paths; the table below has 13 new paths, and the operation list is what A0-0 binds.)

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

### 2.1 Pagination

Specified here because a client that guesses is a client that breaks, and because Track D builds against it before any route exists.

| Aspect | Rule |
| --- | --- |
| `limit` | Default **50**, maximum **200**. A larger value is **`422`**, not silently clamped — clamping tells the client something untrue about what it asked for |
| Ordering | `(detected_at DESC, id DESC)` for the feed; `(planned_start DESC, id DESC)` for sessions. **The `id` is the tie-breaker**, so pages cannot repeat or skip a row when timestamps collide |
| Cursor | Opaque base64 of the ordering tuple. The client must not parse it; parsing it would make our ordering a public interface |
| Cursor scope | **A cursor is bound to the filter set and ordering that produced it.** Presenting it with different filters is **`422`**, because silently honouring it would skip rows without saying so |
| Invalid or stale cursor | **`422`** with code `invalid_cursor`, never an empty page — an empty page reads as "no more data" |
| Live versus replay | The feed is **live only** (`is_live`). Replay is never paginated into it, and the cursor carries no replay scope (BR-08) |

### 2.2 `ResponseMetadata`

A shared schema, because a figure whose versions are unknown cannot be compared with another figure — CFG-01 and evaluation compatibility both depend on it.

```yaml
ResponseMetadata:
  generated_at:        string   # RFC 3339 UTC
  config_version:      string
  derivation_version:  string | null   # null until Wave 2
  identity_version:    string | null   # null until Wave 2
  detector_version:    string | null   # null until Wave 3
  run_id:              integer | null  # present on run-scoped responses
  manifest_ref:        string | null   # present on run-scoped responses
```

**Carried by** `GET /api/discrepancies`, `/{id}`, `/api/feeds/health` (its `degraded` threshold is configuration, so the version matters), `/api/analytics`, `/api/sessions`, `/{id}`, `/api/backtests`, `/{id}`, `/api/config`, `/api/eval-datasets`, `/{id}`, `/{id}/packet` — **twelve operations.**

**Not carried by** `/health`, `/ready`, `/api/me`, `/api/prefs` — liveness, identity and a user's own settings do not depend on an analysis version — nor by `GET /api/exports/{run_id}.csv`, which carries the same fields **inside the CSV** because a downloaded file must be self-describing once separated from its response.

### 2.3 Error codes

One envelope, a closed set of machine-readable codes, and a fixture for each. A client switching on prose is a client that breaks on a reworded message.

| Status | `code` | Raised when |
| --- | --- | --- |
| `401` | `unauthenticated` | No token, or a token that does not verify |
| `403` | `forbidden` | **Authenticated but not authorised**, which covers two conditions: a principal whose EDGEWISE profile is **pending or absent** (PROC-04, SEC-08, and see §2.4), and a principal **lacking privilege** on UC8 or UC12. Reveals nothing about whether the resource exists (SEC-03). Producible on every protected operation **except `GET /api/me`**, which must stay reachable so a pending principal can learn it is pending |
| `404` | `not_found` | No such resource |
| `409` | `conflict` | A state transition that is already done or not permitted — **freezing an already-frozen dataset** (EVAL-01), re-sealing a session |
| `422` | `validation_failed`, `unknown_filter`, `invalid_cursor`, `limit_too_large` | Malformed or inadmissible request |
| `501` | `not_implemented` | **`AUTH_MODE=required` with no verifier configured** (§2.4), and a write route specified but not yet implemented |
| `503` | `dependency_unavailable` | A required dependency is down. Mirrors `/ready`'s `unavailable`, and carries **no host, port or driver detail** |

Fixtures: `error.unauthenticated`, `error.forbidden`, `error.not_found`, `error.conflict`, `error.validation`, `error.invalid_cursor`, `error.not_implemented`, `error.unavailable`.

### 2.4 Authentication — resolving a three-way contradiction

Build Plan §16 says *"Every route is behind Clerk."* The published contract says **nothing at all** about security — no scheme, no `security` block — although §19 requires it to express authorization failures, and the 401/403 fixtures exist without a scheme to produce them. The Wave 1 plan said the routes were unauthenticated. **Three sources, three stories.**

**Resolution, and it is not "defer auth".**

1. **A0 declares the scheme.** `securitySchemes.bearerAuth` (HTTP bearer, JWT), applied to **every `/api/*` operation**, with `401` and `403` responses. The contract then matches Build Plan §16, and the frontend knows to send a token.
2. **A1 implements a fail-closed boundary**, not Clerk. One dependency on every `/api/*` route:
   - `EDGEWISE_AUTH_MODE=required` is the **default**. With no verifier configured — Clerk is Phase 10 — a protected route answers **`501 Not Implemented`** with code `not_implemented`, never `200`. The contract documents that response and ships `error.not_implemented.json`, so the state is specified rather than discovered.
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
  -- Stored and generated, so a response can reference the OUTCOME, not merely the row.
  is_ok        boolean GENERATED ALWAYS AS (outcome = 'ok') STORED,
  UNIQUE (attempt_id, session_id),
  UNIQUE (attempt_id, session_id, is_ok),
  FOREIGN KEY (attempt_id, session_id)
    REFERENCES poll_attempts (id, session_id) ON DELETE RESTRICT,
  -- Only a timeout has no status. http_error (5xx) and rate_limited (429) keep theirs,
  -- and Wave 3's feed health needs those codes.
  CHECK ((http_status IS NULL) = (outcome = 'timeout')),
  CHECK (http_status IS NULL OR http_status BETWEEN 100 AND 599),
  -- A failure says why; a success has nothing to explain.
  CHECK ((outcome = 'ok') = (error_class IS NULL))
);

-- (3) The body. Exists only for a result whose outcome is 'ok' -- enforced by the
--     composite foreign key below, not by a CHECK on the other table.
CREATE TABLE poll_responses (
  id               bigserial PRIMARY KEY,
  attempt_id       bigint NOT NULL UNIQUE,
  session_id       bigint NOT NULL,
  is_ok            boolean NOT NULL CHECK (is_ok),
  received_at      timestamptz NOT NULL,
  body_sha256      bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
  payload_ref      text  NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
  content_encoding text,
  UNIQUE (id, session_id),
  -- One key, three guarantees: the result exists, it belongs to the same session, and
  -- its outcome is 'ok'. A result can never leave 'ok' because the whole layer is
  -- append-only, so the reference cannot be invalidated after the fact.
  FOREIGN KEY (attempt_id, session_id, is_ok)
    REFERENCES poll_attempt_results (attempt_id, session_id, is_ok) ON DELETE RESTRICT,
  -- The reference and the digest cannot disagree: one is derived from the other.
  CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
);
```

**Why the generated column rather than a `CHECK`.** Revision 2.1 put `CHECK ((outcome = 'ok') = (http_status IS NOT NULL))` on `poll_attempt_results` and a plain foreign key on `poll_responses`, and claimed between them that a response exists only for an `ok` result. **They cannot do that.** The foreign key proves a result row *exists*; it says nothing about that row's `outcome`, and a `CHECK` can only see the columns of its own table. A response referencing a `timeout` result would have been accepted.

`is_ok` is `GENERATED ALWAYS AS (outcome = 'ok') STORED` with a unique key including it, and `poll_responses.is_ok` is `NOT NULL CHECK (is_ok)` pointing at it through a composite foreign key. The database then refuses the row rather than a test catching it later. It is the same pattern the Build Plan uses for `is_sealed` on sessions and `is_live` on discrepancies — reused rather than invented.

**Verified against PostgreSQL 16, not asserted.** The DDL above was executed in a scratch schema and each case exercised:

| Case | Result |
| --- | --- |
| Response for an `ok` result | **accepted** |
| Response for a `rate_limited` result | **refused** — `poll_responses_attempt_id_session_id_is_ok_fkey` |
| `timeout` carrying an `http_status` | **refused** |
| `payload_ref` disagreeing with `body_sha256` | **refused** |
| `rate_limited` retaining `429`, `ok` retaining `200` | **retained** |

The second row is the hole revision 2.1 left open. B-5 turns these into tests over the real migrations.

**And the status rule was wrong.** `(outcome = 'ok') = (http_status IS NOT NULL)` forced `http_status` to be null for `http_error` and `rate_limited`, discarding the 5xx and 429 codes those outcomes exist to record — which Wave 3's feed health and MON-01's rejection reporting both need. Only a **timeout** has no status, because no response arrived.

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
| `sealed` | **`draining` only** | `sealed_at` set, `drain_outcome ∈ complete｜incomplete`, **and every `ok` result in the session has its response** | `failure_reason` |
| `failed` | `active`, `closing`, `draining` — **never `planned`, never `sealed`** | `failure_reason` non-empty | `drain_outcome` |

Additional invariants, each with a test:

- **`sealed` and `failed` are terminal**: no `UPDATE` of any column, including a same-state write.
- **Timestamps are write-once.** Once `opened_at`, `closed_at` or `sealed_at` is non-null it cannot change or be nulled.
- **`failure_reason` is write-once** and only on the transition into `failed`.
- **`drain_outcome` is write-once** and only on the transition into `sealed`.
- `is_sealed` is `GENERATED ALWAYS AS (state = 'sealed') STORED`, with `UNIQUE (id, is_sealed)` — the target of the Wave 4 composite foreign key that makes **path 1** impossible.
- **`failed` can never become `sealed`**, so by that key a failed session can never be run input.
- **Sealing requires every `ok` result to have its response.** The trigger on the transition into `sealed` counts results where `is_ok` and no `poll_responses` row exists for that session, and refuses if any remain. Without it a session could seal holding a successful attempt whose bytes were never persisted — an attempt that provably succeeded with nothing to replay, which is a provenance hole rather than an inconvenience.
- **A session whose bytes genuinely cannot be persisted goes to `failed`, not `sealed`.** `draining` is the window for finishing accepted work; if a payload write cannot be completed in it, capture integrity cannot be established for that session, which is exactly what `failed` is for. That path has a test.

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
| **15e** | `INSERT` a `poll_response` for a result whose outcome is not `ok` | **composite FK on `(attempt_id, session_id, is_ok)`** + `CHECK (is_ok)` |
| **15f** | Seal a session holding an `ok` result with no response | trigger — entry precondition on `sealed` |
| **15g** | `INSERT` a result with a status contradicting its outcome, or a non-`timeout` result with no status | `CHECK` |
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

**A0-0** the contract contains **exactly the 22 operations** in §2, machine-checked. **A0-1** `openapi.yaml` validates. **A0-2** every fixture validates against its schema. **A0-3** fixtures exist for: every explanation job state and both result classifications; empty feed; `analytics.unavailable` and `analytics.insufficient`; `me.analyst`, `me.privileged`, `me.pending`; `evaldataset.draft`, `.frozen`, `.packet` (showing the excluded fields and manifest digest); backtest `queued｜running｜completed｜partial｜failed｜aborted`; sessions `list｜sealed｜failed`; errors `401｜403｜404｜409｜422｜503`. **A0-4** `securitySchemes.bearerAuth` is declared and applied to every `/api/*` operation, each documenting `401` **and `501`** (§2.4), and **`403` on every one of them except `GET /api/me`** — where a pending principal is answered `200` with `pending` precisely so it can learn its own state, leaving nothing to produce a `403`. The contract lint enforces both directions.

*This criterion was briefly rewritten during review to put `403` only on privileged operations, on the grounds that `403` meant "not privileged". That was wrong, and it was §2.3's definition that was too narrow rather than the contract: §2.4 already denies a pending principal, which is also a `403`. The gate rejected the change within one run. Recorded because the near-miss is instructive — a definition written loosely in one section was enforced against a correct implementation in another.* **A0-5** `ResponseMetadata` is defined once and referenced by **exactly the twelve operations listed in §2.2**, machine-checked, with `GET /api/exports/{run_id}.csv` carrying the same fields inside the CSV. **A0-6** pagination is specified per §2.1 — `limit` default and maximum, the ordering tuple and its tie-breaker, the cursor's opacity and filter scope, and the `422` cases. **A0-7** every error code in §2.3 has a documented response and a fixture, including `409`, `501` and `503`. **A0-8** no route code in the diff.

### A1 — routes

**A-1** every implemented route validates against the contract, response **and** error shapes. **A-2** each fixture round-trips through its route unchanged. **A-3** cursor pagination per §2.1: stable order under colliding timestamps, no duplicates or gaps across pages, opaque cursor, **`limit` above the maximum is `422` rather than clamped**, a cursor presented with changed filters is `422`, and a stale cursor is `422` rather than an empty page. **A-3b** `ResponseMetadata` is present on exactly the twelve operations of §2.2 and absent from the others. **A-3c** every error code **a Wave 1 route can produce** is produced by a real condition, with the body carrying the machine `code` and no host, port or driver detail. **Codes reachable only through later-wave routes are documented with a fixture and validated against the envelope schema, not against a live condition.** One such gap remains and is tested as a gap rather than faked: **`409`** arises only from `PUT /api/config` and the dataset freeze, and Wave 1 has no write path. (`GET /api/me`'s `403` was the other; it is resolved by removing the response, since nothing could produce it.) Each gap closes in the wave that implements its route. **A-4** filters behave; an unknown filter is a client error, not silently ignored. **A-5** the feed filters on `is_live` (BR-08). **A-6** `/api/feeds/health` reports `unknown` for a venue with no data (BR-05). **A-7** `/api/sessions` matches the contract against the fixture reader. **A-8** `GET /api/me` renders all three outcomes including `pending`. **A-9** **no migration and no write path in the diff — asserted, not assumed.** **A-10** auth is fail-closed: with `AUTH_MODE=required` and no verifier a protected route answers `501`; with `disabled` it serves; **startup refuses `disabled` outside development.**

### B1 — G3a

**B-1** a rejection test per in-scope path in §4. **B-2** race tests for **13, 15 and 15b**: two concurrent transactions, one writing a capture and one sealing; the outcome is **one of exactly the two serialisations in §3.3**, and in both **no capture exists whose session was not in an admissible state when written**. **B-3** the full transition matrix of §3.4: every legal origin accepted, every illegal origin refused, required fields enforced, forbidden fields refused, timestamps and `failure_reason` and `drain_outcome` write-once, both terminal states immutable. **B-4** attempt completion: a result may be inserted during `active`, `closing` and `draining`, refused after `sealed` or `failed`, and **no second result for the same attempt**. **B-5** a response is refused when its result's outcome is not `ok` — **attempted against each of `timeout`, `http_error` and `rate_limited`**, since the composite key is what enforces it — and when its attempt belongs to another session. **B-5b** a session **cannot seal** while an `ok` result has no response, and the same session **can** reach `failed`; both tested. **B-5c** status and outcome agree: `timeout` has no status, `ok`/`http_error`/`rate_limited` each **retain** theirs, and a contradicting pair is refused. **B-6** attempts without a result at seal are counted and reported as `no_result_at_seal`, distinct from a provider failure. **B-7/8/9** the three meta-tests, **each verified to fail** when its class of omission is introduced. **B-10** migration round-trip twice for `0002`–`0005`. **B-11** schema assertions pinned to **these revisions**, not `head`. **B-12** privileges: `TRUNCATE`, session `DELETE`, `DISABLE TRIGGER`, `DROP`, and any write to `providers` all refused as the application role. **B-13** payload store: write-once; bytes written before commit; a missing or mismatched blob rejected on read; `payload_ref`/`body_sha256` immutable; the agreement `CHECK` rejects a disagreeing pair. **B-14** gzip round-trip. **B-15** orphan sweep deletes an unreferenced blob and **never** a referenced one.

### D1 — frontend

**Mandatory for the wave exit:** feed (UC1), report (UC2), feed health (UC10), sessions. Each with loading, error and empty states; all five job states and both result classifications rendering distinctly with **`unresolved` not reading as an error**; `unavailable` never zero; cached or demo data labelled (BR-08); `401`/`403` handled as states; nothing suggesting acting on a price (BR-01); a Vitest test per view covering a happy path and one failure or empty state; `npm run build` clean.

**Optional, and explicitly not blocking the exit:** analytics, backtests, config, dataset administration and the write-form stubs. Fixture shells if time allows. Where built, analytics must show coverage and accuracy as **separate** figures with denominators (EVAL-11), and the dataset freeze must require explicit confirmation showing what will be frozen (EVAL-01).

### C1 — wave exit

**C-1** `/api/sessions` on the **Postgres** reader satisfies the same contract tests that passed against the fixture reader, **with no route change**. **C-2** full gate green — `scripts/check --with-services --with-linux-shutdown`, attached as a local run on a named machine, **generated after the final commit**. **C-3** traceability matches §8 exactly — **every Wave 1 level is `foundation`**, each against the quoted requirement, and the run fails if a declared level is not evidenced. **C-4** frontend smoke against the running API for the four mandatory views. **C-5** this record updated with evidence. **C-6** ERD matches the migrated schema.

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

**Every level in Wave 1 is `foundation`. The five `covered` claims in the previous version of this section were wrong**, and the error was in this document rather than in the implementation: the levels were written from paraphrase, so tests were built and tagged against a description of each requirement rather than the requirement. Each is quoted here, so the mistake cannot repeat.

| ID | Baselined wording, quoted | Wave 1 contributes | `covered` needs |
| --- | --- | --- | --- |
| **DATA-01** | *"PostgreSQL … shall be EDGEWISE's authoritative persistent system of record for application/domain state, **including observations, discrepancies, evidence and explanations, backtests**…"* | Raw capture is stored and authoritative | Discrepancies, evidence, explanations and backtests also stored — Waves 3 and 4 |
| **BR-03** | *"Market observations and evidence **used in an explanation** must retain source identifiers and timestamps."* | Captures retain provider identity and timestamps | An explanation exists whose inputs retain them — Wave 4 |
| **BR-04** | *"**Completed historical results** must remain linked to immutable versions of the source data, detection method, explanation-pipeline configuration, model/prompt configuration, evidence snapshot, and evaluation dataset."* | Immutable source data, and the sealed-session key a run will reference | A completed run linked to all six — Wave 4 |
| **MON-01** | *"**The Quality Plan shall document and version** the criteria for up, degraded and down, applicable staleness limits, the rejection-rate numerator and denominator, and its rolling time window."* | `poll_attempts` makes the denominator computable, including `no_result_at_seal` | **A Quality Plan change, not code** — Sean, after B2's measurements |
| **PROC-05** | *"A valid late or out-of-order observation shall be retained as historical data under the active ordering policy and shall not replace a newer accepted live observation."* | Receipt time is captured, which the ordering key needs | The ordering policy and late-observation handling — Waves 2 and 3 |
| **SEC-07** | Secrets reside in server-side deployment configuration | Metadata redacted before persistence; credential-in-body is an incident | The auth boundary in A1, then Clerk in Phase 10 |
| **DATA-02** | Retain the full semester's history | Storage and the local restore drill | **B-16b** against the D6 target |
| **OPS-01** · **PERF-08** | — | Logger with correlation ids; the `@timed` decorator | Failures worth logging; an auth path to measure |

**Three things this changes about how levels are used.**

**A requirement scoped to a later artefact cannot be covered early.** BR-03 says *used in an explanation*; BR-04 says *completed historical results*. Building the storage those will rest on is foundation by definition, however complete the storage is.

**Some requirements are not satisfiable by code at all.** MON-01 is a requirement on the Quality Plan. No schema, however good, can discharge it — and tagging tests `covered` against it would have put a false row in the matrix that a reviewer might reasonably have trusted.

**A level is a claim about a quoted requirement, not about effort.** B1 is the largest and most careful unit in the project so far, and it still claims nothing beyond foundation. That is the mechanism working: the matrix fails when a declared level is not evidenced, so the honest reading is that Wave 1 builds foundations very thoroughly.

---

## 9. Wave 1 exit evidence

**Re-run after the review fixes, on `f5dbf94`**, `2026-10-09T15:23:19Z`: **627 backend tests 0 skipped, 52 frontend across 9 files**, 22 operations and 44 fixtures, Linux SIGTERM 5 passed, all nine requirements at `foundation`. Raw output attached to the merge request.

**A P0 found in review invalidated C-4 as it was first recorded.** The client called `http://127.0.0.1:8000` while the dev server runs on `5173`, and `EDGEWISE_CORS_ORIGINS` is empty in `.env.example`, so no CORS middleware was registered and **no browser on a fresh clone could call the API**. The browser smoke could only have passed with an undocumented local change. The dev server now proxies, the client calls relative paths, and the README documents the two-process startup — so C-4 is reproducible rather than asserted. Five further fixes are in `f5dbf94`: exhaustive status/outcome agreement, query-string redaction in the request digest, a live-only detail route (BR-08), an `http(s)` allowlist for evidence links, and bigint ids accepted by value.

**Earlier, re-run independently on the branch tip `383a935`**, on `LAPTOP-5CUTNN56` (Windows 11, Git Bash, Docker Desktop), 9 October 2026, `2026-10-09T14:51:01Z`. **A local run, not a pipeline**: it proves this machine passed, not that a clean checkout does.

| Check | Result |
| --- | --- |
| Backend | **605 passed, 0 skipped** |
| Lint and format | clean |
| Contract | 22 operations on 18 paths, 44 fixtures, 37 states, 12 metadata carriers, 10 error codes |
| Frontend | **47 passed across 7 files**, build clean |
| Linux SIGTERM | 5 passed |
| Requirement levels | **all nine at `foundation`**, 0 failed |

The first evidence named `0287541`, with the tip one docs-only commit ahead. That is the staleness this project's own contributing guide tells a reviewer to reject, and the fact that the commit could not change an outcome is not the point — the rule exists so nobody has to judge that. Re-run on the tip rather than argued about.

```
scripts/check --with-services --with-linux-shutdown
  backend   605 passed, 0 skipped      lint and format clean
  contract  22 operations on 18 paths, 44 fixtures valid, 37 states covered,
            12 metadata carriers, 10 error codes
  frontend  47 tests passed, build clean
  linux     5 passed (SIGTERM shutdown in python:3.11-slim)
  ALL CHECKS RAN AND PASSED (local run, not a pipeline)
```

The commit after `0287541`, `383a935`, changes only this file — which is why the re-run above was cheap rather than why it was unnecessary. An earlier run on `5d9713a` was red (2 failed, 603 passed): the A-9 structural test had not allowed for the new read-only Postgres reader, and a config test depended on an environment variable the gate exports. Both were test faults, fixed in `0287541`; the evidence above is from the green run on a clean tree.

### Branch stack

Nothing is pushed. Each unit branches from the previous tip because Phase 1 is not merged.

| Unit | Branch | Tip | Depends on |
| --- | --- | --- | --- |
| Phase 1 | `feat/phase-1-bootstrap` | `df4e411` | not merged |
| A0 contract | `docs/api-contract-v2` | `aaf5155` | Phase 1 |
| B1 G3a | `feat/g3a-data-foundation` | `df4e411` | A0 |
| A1 routes | `feat/phase-2-api-contract` | `f66d9cd` | B1 |
| D1 frontend | `feat/frontend-views` | `bdb7b65` | A1 (+ correction `a6a7e17`) |
| C1 exit | `chore/wave-1-exit` | `0287541` | D1 |

### Criteria

| Criterion | Result | Evidence |
| --- | --- | --- |
| **A0-0 to A0-8** | Pass | `scripts/check_contract.py`: 22 operations, bearer auth with 401/403/501 on every `/api/*` operation, `ResponseMetadata` on exactly twelve, closed set of ten codes with a fixture each; no route code in the A0 diff. Four deliberate breaks each failed the lint |
| **A-1 to A-10** | Pass, with two rescopes | `tests/api`. A-3c: codes reachable only through later-wave routes are validated against the envelope schema; **`409 conflict` has no producing route until a write route exists** and is a tested gap. `GET /api/me` documents no `403`: a pending principal gets `200 pending`. A-9 is a structural test (no driver or write statement under `app/api` apart from the probe and the read-only reader, and every non-GET operation a 501 stub) |
| **B-1 to B-16a** | Pass | `tests/integration/g3a`, `tests/meta`. Races force both admissible serialisations against real PostgreSQL. Seven classes of omission were introduced on purpose and each meta-test failed. **B-16b is open** |
| **D-1 to D-10** | Pass for the four mandatory views | Feed, report, feed health, sessions, each with loading, error and empty states; all five job states and both results distinct; `unavailable` never zero; demonstration data labelled; `401`/`403`/`pending` handled. **Optional views not built**: analytics, backtests, configuration, dataset administration and the write-form stubs (so D-6b, the freeze confirmation and packet export, does not apply) |
| **C-1** | Pass | `tests/api/test_sessions_reader_swap.py`: one dataset, written through the real state machine into PostgreSQL and given to the fixture reader; 28 checks, including identical bodies. A reversed tie-break failed three of them |
| **C-2** | Pass | The run above |
| **C-3** | Pass | Every Wave 1 level is `foundation` (section 8); the matrix has no `covered` row |
| **C-4** | Pass | Run by hand in Chrome: the API served with `AUTH_MODE=disabled` and `SESSION_READER=postgres` against a seeded scratch database, the Vite dev server, and the four views. The feed rendered six distinct explanation states; the report showed prices, attribution and source-linked evidence; feed health showed a venue with no data as "No data" and "Unavailable"; sessions listed twelve sessions in numeric tie-break order, and session 9 showed attempts 5, results 3, responses 2, failed 1, no result at seal 2 |
| **C-5** | This section | |
| **C-6** | Pass | `docs/design/ERD.md` is generated from the migrated schema and a test regenerates and compares it |

### Open

- **Phase 1 criterion 1**, the independent clean-clone check, remains open and cannot be author-run. Nothing here replaces it.
- **B-16b**, the real restore drill against the D6 target, is open. `DATA-02` stays `foundation`.
- No CI runner exists; the frontend is only exercised by `scripts/check`.
- A bearer token in `localStorage` is a development placeholder; Clerk (Phase 10) replaces the token provider.

