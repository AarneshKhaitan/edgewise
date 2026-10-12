# EDGEWISE decision log

Controlled decisions and their evidence. The submitted **UCM v1.8**, **SRS v1.8**, **Quality Plan v0.10** and the baselined **Build Plan** (`docs/design/EDGEWISE_Build_Plan.md`) govern implementation; a proposed change is not approved until it is recorded here and baselined.

Phase plans are working documents and are not committed, so decisions taken while planning a phase are recorded here instead. Each entry states what was decided, why, what it affects, and who still has to sign it off.

---

**B3 is approved** as of 9 October 2026, covering B3.1 to B3.3 below.

## B3 — Infrastructure

### B3.1 Python 3.11, pinned to 3.11.0

**Decided.** `requires-python = ">=3.11"`, `.python-version` = `3.11.0`.

**Why.** 3.11 is what is installed on the lead developer's machine, and nothing in the stack needs 3.12: FastAPI, SQLAlchemy 2.0, psycopg 3, pydantic-settings, Alembic and redis-py all support 3.11, as do the libraries later phases add (Anthropic SDK, LangGraph, Polars).

**What it costs, and the mitigation.** 3.12 adds syntax that would pass on a teammate's machine and fail on the pinned toolchain — PEP 695 generics (`def f[T]()`), `itertools.batched`, `typing.override`. Since other team members may have 3.12 or later installed, this is a live risk rather than a theoretical one, so **`[tool.ruff] target-version = "py311"` is set explicitly** rather than inferred, and lint rejects that syntax before it reaches anyone else. `scripts/check` additionally refuses to run on an interpreter other than the pinned version.

**Approved** 9 October 2026. `3.11.0` is the original October 2022 release; later 3.11.x patches carry security fixes, so moving the pin forward is recommended when convenient and does not change this decision.

### B3.2 Plain PostgreSQL, not TimescaleDB

**Decided.** PostgreSQL 16 with no Timescale extension.

**Why.** **DATA-01 names TimescaleDB** — *"PostgreSQL with TimescaleDB extension where used shall be EDGEWISE's authoritative persistent system of record"* — and *"where used"* makes plain PostgreSQL compliant. Build Plan §05 declines it because both Timescale and native partitioning force the partition key into every unique constraint, which breaks the single-column observation identity in §09.

Recorded rather than left implicit, because the baseline names a technology the implementation does not use.

### B3.3 No CI runner; an interim local gate instead

**Decided.** The project has no registered GitLab runner. Rather than block, `scripts/check` is the gate; `.gitlab-ci.yml` waits for a runner.

**Amended 9 October 2026: no push hook.** The hook was installed by `scripts/bootstrap` and ran the fast level on every push. Measured, that cost more time than it returned — `npm ci` alone was 105 s before it was stamped, and a branch touching backend and frontend ran for minutes — so the team runs the checks deliberately and `scripts/bootstrap` installs nothing. It remains available per-clone via `--with-hook`.

**What this costs, stated rather than glossed.** With no runner and no hook, **nothing executes the checks automatically**. The three meta-tests exist precisely to fail when someone adds an unguarded relation or an unchecked state, and they can only do that when something runs them. The remaining control is the **merge request**: a reviewer refuses one whose evidence is absent, stale against the final commit, or a partial run presented as a full one. That is a human gate where a machine gate was intended, and it is recorded here so the weakening is visible rather than discovered later. It is also a second reason a runner is worth thirty minutes.

**Why, and what it is not.** Deployment automation was never in scope. What the project needs is the integrity suite running without someone remembering to run it — the meta-tests exist to fail when a relation is added unguarded, and a test nobody runs cannot do that.

**Consequence accepted.** A local run proves the author's machine passed, **not that a clean checkout does**: an uncommitted file or a stale virtualenv can hide a broken branch. `AGENTS.md` step 5 is amended to accept attached `scripts/check` output, labelled as a local run on a named machine and **never described as a pipeline**. Registering a project runner with the `docker` executor remains worth doing; it also needs to pull public images over the internal network.

**Open.** Carried in Kelvin's Lab 3 Risk Management Plan and the Lab 4 Configuration Management Plan.

---

## B14 — Dependency and configuration scope

**Approved** 9 October 2026. Propagated into Build Plan §05 and §06 and recorded in the §25 change register, because an approved change belongs in the baselined document and not only here.

**Decided.** Three things, which together replace the phase-by-phase approach D-01 and D-02 set out:

1. **Every dependency is installed and locked up front**, declared in phase-grouped extras — `explain` (anthropic, langgraph), `evaluate` (polars), and respx and time-machine under `dev`. The lock compiles with `--all-extras`, so the whole set installs and the gate runs against it: **83 packages, 59 s cold**, cached thereafter.
2. **`.env.example` lists every variable the project will require**, grouped by the phase that first reads it. See D-02.
3. **happy-dom replaces jsdom** as the test environment. See the toolchain notes.

**Why.** A new teammate installs once rather than fighting dependencies at each phase boundary, which matters more than usual with no CI and six machines. The signal the earlier rule protected — *which phase does this belong to* — is preserved by the extras grouping rather than by withholding the install, so the manifest still records it.

**What it costs.** An installed package no longer implies the code uses it, so `pyproject.toml` is the record of intent and the import graph is the record of use. The two can now disagree, and reviewers should read the group a dependency sits in rather than its mere presence.

## Dependency and configuration scope

### D-01 `PyJWT` removed; `httpx` is a dev dependency — *partly superseded by B14*

**Decided.** The manifest inherited from `origin/backend` is **filtered**, not adopted. `PyJWT[crypto]` is removed; `httpx` moves to the dev extra.

**Why.** Authentication is a later phase and nothing in the bootstrap verifies a token, so `PyJWT` was present only because a stale branch carried it. Nothing makes an outbound call yet either, so `httpx` is there for Starlette's test client alone; it returns to runtime with the first provider adapter.

**Superseded in part by B14.** The wider rule this rested on — add a dependency only in the phase that uses it — no longer holds: every dependency is now installed and locked up front, so a new teammate installs once. What survives is the *record*: `[project.optional-dependencies]` groups them by phase (`explain`, `evaluate`, `dev`), so the manifest still says what belongs where even though everything installs. `PyJWT` stays out until Phase 10 writes the verification it is for.

### D-02 `.env.example` lists every variable; credentials are named but empty

**Decided.** `AUTH_MODE`, `CLERK_*`, `PRIVILEGED_USER_IDS`, `DEMO_FEEDS`, `FEED_CONFIG_PATH`, `POLL_SECONDS`, `LLM_*` and `EMAIL_*` are removed from the template, each returning with the phase that reads it. The eventual surface stays documented in Build Plan §06.

**Superseded 9 October 2026.** The template previously carried only the keys Phase 1 reads. That made the rest look forgotten rather than scheduled, and it policed the wrong thing: **a named empty slot is documentation, whereas a committed value is the incident.** The earlier reasoning also treated the template as a control it cannot be — whether someone obtains and pastes a key is governed by D5 and by whether a capped account exists, not by which lines a committed example file contains.

**Decided.** `.env.example` lists **every** variable the project will require, grouped by the phase that first reads it, with `Settings` configured `extra="ignore"` so unread keys are harmless. The two credentials are **named but empty**, each with the warning beside it: leave blank until D5's provider-side cap exists.

**And the guard is stronger for it.** `test_env_example_credentials_are_named_but_empty` asserts no credential-like key in the template carries a value — which covers the whole file rather than only the keys that happened to be listed, and catches the case that actually matters.

### D-03 Traceability records a level, not just a link

**Decided.** `@pytest.mark.req` requires `level="foundation"` or `level="covered"`, `tests/requirements.txt` declares the level each requirement is held to, and the generated matrix fails when a declared level is not evidenced.

**Why.** The bootstrap phase implements no use case; it builds foundations. A matrix that simply linked `PERF-08` ("session validation overhead per page load") to a timing-decorator test reported a requirement as satisfied when nothing validates a session. **QP M11 exists to make the matrix trustworthy**, so the distinction is enforced mechanically rather than explained in a comment. Every current entry is `foundation`.

---

## Wave 1 — API contract, routes, G3a data foundation and frontend

Decisions taken while building Wave 1. Binding scope and evidence: `docs/testing/WAVE-01-ACCEPTANCE.md`.

### W1-01 The API boundary fails closed

**Decided.** `EDGEWISE_AUTH_MODE` defaults to `required`. With no verifier configured every `/api/*` route answers `501 not_implemented`, never `200`. `disabled` serves a fixed development identity (`EDGEWISE_DEV_IDENTITY`: analyst, privileged or pending) and `Settings` refuse it at startup unless `EDGEWISE_ENVIRONMENT=development`. Clerk (Phase 10) replaces only the verifier.

**Why.** Build Plan section 16 says every route is behind Clerk; the contract said nothing about security; an earlier plan said the routes were anonymous. Three sources, three stories. Deny-by-default with an explicit, development-only bypass means nothing ships anonymously while claiming to be protected.

### W1-02 `403` means any authorisation failure, and `/api/me` has no `403`

**Decided.** `403 forbidden` covers both a principal that is not privileged for a privileged operation and a principal that is authenticated but `pending` (no usable profile). `GET /api/me` documents no `403`: a pending principal receives `200` with `state: "pending"`, which is how it learns it is pending. Contract lint fails in both directions: a `403` where nothing can produce it, and a missing `403` where something can.

**Why.** A narrower definition licensed deleting a correct response from thirteen operations. A narrow definition is more dangerous than a vague one because it licenses deletion.

### W1-03 Specified-but-unimplemented operations answer `501`

**Decided.** The 14 contract operations no wave has implemented answer `501 not_implemented` in the standard envelope, behind the same authentication and privilege checks, instead of FastAPI's default `404`. A test asserts implemented routes plus these stubs equal the contract exactly.

**Why.** `404` says "no such resource"; `501` is the truth for a declared operation. It is also what a client built against the contract expects. Codes reachable only through later-wave routes are validated against the envelope schema, not a live condition; `409 conflict` stays a tested gap until a write route exists.

### W1-04 Readers are selected by configuration, and the session reader is Postgres-backed

**Decided.** `EDGEWISE_DISCREPANCY_READER`, `EDGEWISE_FEED_HEALTH_READER` and `EDGEWISE_SESSION_READER` choose implementations in one place (`app/api/deps.py`); never an environment check. Sessions order by `planned_start` then numeric id in both implementations, and cursors zero-pad the id so string order is numeric order. `PostgresSessionReader` serves identical responses to the fixture reader with no route change (criterion C-1).

**Why.** An environment check is how a stub reaches production. A string tie-break would have put session `"10"` before `"9"` on one reader and not the other.

### W1-05 A session can only be created `planned`; raw capture is append-only

**Decided.** A `BEFORE INSERT` trigger refuses a session created in any state but `planned`; the transition matrix, write-once timestamps, terminal immutability and the sealing precondition (every `ok` result has its response) are enforced in the database. The three raw-capture relations have no `UPDATE` or `DELETE`. The application role `edgewise_app` is `NOLOGIN`, owns nothing and holds no `TRUNCATE` or `DELETE`; giving it a login is a deployment decision, never a value in the repository.

**Why.** The matrix said `planned` was insert-only, but the transition trigger fired only on `UPDATE`, so `INSERT ... state = 'sealed'` bypassed the state machine entirely.

### W1-06 Frontend dependencies and on-screen labelling of demonstration data

**Decided.** The frontend adds `@tanstack/react-query` (part of the stack the plan fixes) and `react-router-dom`. Until Wave 3, every discrepancy is served from published fixtures, so the layout carries a persistent "Demonstration data" banner (BR-08), switched off with `VITE_DEMO_DATA=false` when real data lands. Test environment stays `happy-dom`.

### W1-07 What Wave 1 deliberately does not claim

**Decided.** Every requirement level in Wave 1 is `foundation` (acceptance record section 8). `DATA-02` stays `foundation` until the real restore drill (B-16b) against the D6 backup target. The independent clean-clone check of Phase 1 criterion 1 remains open and cannot be author-run.

### W1-08 The review fixes stay as one follow-up commit, cross-referenced

**Decided** (10 Oct 2026, Aarnesh). The seven fixes from the Wave 1 review are commit `f5dbf94` on the `chore/wave-1-exit` tip, and they are **not** redistributed across the five stacked branches, although some of them correct code introduced by A1, B1 and D1.

**Why.** Re-splitting them means five rebases of a stack whose history is itself grading evidence, to gain nothing functional: the fixes are reachable from every later branch in the stack, so no branch is left broken. `AGENTS.md` keeps follow-up commits in the MR, and the repository rule against force-pushing away reviewed history applies to exactly this operation.

**What it costs, stated rather than glossed.** B1's reviewer reads the loose `http_status` constraint and the Wave 1 exit MR is where it is tightened; the same holds for A1's `403` handling and D1's replay-by-id test. Reachability is not attribution, so the cost is paid in the MR descriptions instead:

> **Follow-up fixes.** Part of this branch's code is corrected by `f5dbf94` on `chore/wave-1-exit` (Wave 1 review fixes). Review this branch together with that commit; the defects found here are fixed there, not left open.

That paragraph goes in **every** MR whose code `f5dbf94` touches — A0/`docs/api-contract-v2`, B1/`feat/g3a-data-foundation`, A1/`feat/phase-2-api-contract`, D1/`feat/frontend-views` — and `chore/wave-1-exit` names the four in return. An MR that carries a corrected defect without the pointer is the failure mode this decision accepts, so the pointer is the mitigation and it is not optional.

---

## B15 — Read-contract amendment for the Wave 2 read paths

**Raised 10 Oct 2026, Aarnesh. Approval required before MR9; MR11 is blocked on it.**

Three fields change on `DiscrepancySummary` and `DiscrepancyDetail` in `docs/api/openapi.yaml`, as one
amendment approved once rather than three drifting edits.

| Field | Change | Why |
| --- | --- | --- |
| `screening_label` | new, required, `enum: [experimental]` | B9 forbids an unlabelled flag, and no frozen calibration exists. The database enforces it with a CHECK; the contract had no field to carry it |
| `threshold_ref` | new, required, string | DET-05 requires the threshold/configuration reference to be retained and reconstructible |
| `explanation_state` | new enum value **`not_requested`** | The existing five values are `queued`, `running`, `done`, `failed`, `deferred`. **None is true** of a Wave 2 discrepancy, which has no explanation job at all — `deferred` in particular asserts the budget or concurrency guard fired. Without this, a Postgres-backed reader must lie or fail the contract |

**Why a named state rather than making `explanation_state` nullable.** Both were on the table and the
reviewer preferred nullability. The named state wins on three counts: a non-null required field keeps the
frontend's handling exhaustive, so a TypeScript `switch` fails to compile when a state is added rather than
falling into whatever branch catches `null`; "no explanation has been requested" is a state, not an absent
value, unlike `Classification`'s null which means "no result yet because the job is not done"; and UC2 and
OUT-05 require every state to be rendered, which a named value makes obvious and `null` leaves to prose.
The "less invasive" case for nullability is illusory — adding `null` to a required field is at least as
breaking as adding an enum value and more likely to crash a renderer.

## B16 — Identity v2 for format-aware quote values

**Decided 10 Oct 2026, Aarnesh.** Identity v1 remains immutable for historical reproducibility; all
new Wave 2 observations use `identity_version = 2`.

Identity v1 hashes only bid, ask, last, volume and depth. A decimal-only quote without a provider
timestamp can change from 1.72 to 2.10 without changing its v1 identity. Decimal odds and `last` are
different fields and can coexist, so `decimal_odds` must not be folded into `last`. The exact v2
quote digest is SHA-256 over UTF-8
`price_format ␟ decimal_odds ␟ bid ␟ ask ␟ last ␟ volume ␟ depth`; the price format is its exact
controlled enum value, numeric fields use canonical-decimal rendering, absent fields are empty, and
the separator is U+001F. The observation preimage is
`'v2' ␟ venue ␟ market ␟ outcome ␟ ts ␟ quote_digest_v2`.

A derived observation must have at least one usable price for its declared format. Price-less or
otherwise unusable observations are quarantined before identity assignment. Existing observations
are not migrated: the Wave 2 `venue_observations` implementation is not yet committed.

**Nothing fabricates a job to satisfy the schema.** No `explanation_jobs` row is written in Wave 2, and a
lint asserts no Wave 2 code path emits any of the five in-flight or terminal states (acceptance record
criterion C-6).

Moving with the amendment, in the same MR: `docs/api/fixtures/*`, `scripts/check_contract.py` assertions,
and the frontend rendering. A contract change whose fixtures lag is how a reader swap passes its own test
and breaks the UI.

Affected artefacts: `docs/api/openapi.yaml`, the fixtures, `check_contract.py`, Bernard's §9 work package,
UC1/UC2 rendering, SRS OUT-05. Recorded in Build Plan §25.

---

## B17 — Episode revision material-change policy

**Raised 12 Oct 2026, Aarnesh. Status: explicitly deferred (criterion B17-1).** No material-change
rule is recorded in Wave 3. The consequence is binding and implemented: the detector creates
**exactly one revision per episode** — revision 1, `reason = 'episode_opened'`, `policy_ref =
'b17-deferred-single-revision'` — and every qualifying discrepancy of the episode references it.
`episode_revisions` already accepts `material_change` revisions (path `66`), so a later B17 rule
changes behaviour without a schema change; until it is recorded, no code path writes one.
Candidate triggers to settle at B17 (WAVE-03-ACCEPTANCE §3.2): statistic crossing a configured band,
sign reversal, comparison venue-set change, minimum elapsed interval. Phase 9's one-explanation-
per-revision cost claim depends on this deferral holding.

## B18 — Discrepancy contract amendment: episode binding and mode

**Raised 12 Oct 2026, Aarnesh. Status: proposed in MR-A; requires peer review and Kelvin's
approval before it is treated as baselined.** `DiscrepancySummary` and `DiscrepancyDetail` gain
seven required fields, moving together in one MR (criterion B18-1): OpenAPI, fixtures,
`scripts/check_contract.py`, the Postgres reader (`DiscrepancyItem`), frontend types and rendering
tests.

| Field | Type | Why |
| --- | --- | --- |
| `episode_id` | string | the episode the qualifying decision belongs to (§3) |
| `episode_revision` | integer ≥ 1 | the immutable revision it references |
| `episode_state` | `open` / `closed` | an episode-level feed needs it |
| `episode_close_reason` | `below_threshold_three_cycles` / `scope_finalized` / null | null exactly while open; `scope_finalized` is not a resolution |
| `episode_opened_at` | date-time | provenance of the interval |
| `revision_count` | integer ≥ 1 | 1 until B17 records a rule |
| `mode` | `live` / `replay` | BR-08 / PROC-03 made explicit in the payload, not inferred by the client |

The live feed serves only `mode = live` records; the contract checker refuses a replay record in
the feed fixture.

## Wave 3 feed-health policy and the `rejection_rate` granularity note

**Recorded 12 Oct 2026, Aarnesh (WAVE-03-ACCEPTANCE §4.6, §4.6a; criterion H-14).**

**Health policy artefact.** `config/wave3/health-policy-v1.json`, identified on every event and
projection row as `wave3-health-policy-v1@<first 12 hex of its canonical SHA-256>`. Freshness 70 s
and deadline 140 s are carried unchanged from the B2-approved live policy. The rolling rejection
window, 300 s, is a **provisional** value with its derivation stated in the artefact; MON-01 requires
the Quality Plan to document and version it, so it is not approved until the Quality Plan says so.

**Controlled divergence from Build Plan §10.** §10 defines the rejection rate as "quotes rejected or
quarantined ÷ quotes parsed from accepted responses". The derived layer records exclusion per
**market** (`market_derivations`), and a market excluded as `incomplete_outcome_set` writes no
`outcome_quotes` at all, so a quote-level denominator is not recoverable from stored evidence.
Wave 3 therefore computes, persists and displays a **market-level** rate: markets excluded ÷
markets parsed from responses whose `received_at` falls in the window (never `processed_at`, which
would put a whole batch-derived session into one window). Numerator, denominator and window are
stored on every projection row with a CHECK tying the rate to them; zero parsed is unavailable,
never 0%. The dashboard states the market-level meaning. Moving to a quote-level rate would need
per-outcome enumeration in the Wave 2 layer and is a Quality Plan decision.

## Wave 2 live decisions

**Signed off by the team on 11 Oct 2026; recorded by Aarnesh (Lead Developer).** Evidence:
`docs/testing/G1-EVIDENCE-FOMC-2026-10.md`. These supersede the "pending" status for B1, B11, B13 and
G2/B2 in the implementation notes below, for the scope stated here only.

| Decision | Approved scope | Implemented by |
| --- | --- | --- |
| **B1** — venues and mapping scope | Polymarket + Kalshi, scoped to the FOMC rate-decision brackets for the 28 Oct 2026 decision. Mappings **only** for the exact pairs: no change, cut 25 bps, hike 25 bps. Ambiguous pairs (Kalshi ">25 bps" vs Polymarket "50+ bps", both directions) are **rejected**. Access is for Singapore-based, non-trading academic collection of public data. | `config/wave2/fomc-2026-10-mapping-v1.json` (mapping v1); migration `0014_b1_venues_fomc_mapping_v1` (seed as owning role; two failure domains) |
| **B11** — bounded measurement | G1 measurement budget of **120 public requests maximum**; The Odds API is not called. | `--g1-measure` (≤60 cycles × 2 requests, ≥30 s apart; stops on 429 or 3 consecutive failures) |
| **B13** — providers | Wave 2 uses **two** prediction-market providers only. No Wave 2 evidence or demo claims three venues; SCAL-01/PERF-02 stay `foundation`. | Seed has two venues; no Odds API venue |
| **G2/B2** — normalisation and policy | Direct probability normalisation for prediction-market quotes; **actual two-sided books required**; **never synthesise `No = 1 − Yes`**. Numeric freshness, alignment and health values must be derived from the measurement output and versioned. | Transform v2 (`decimal-odds-devig-v1+probability-own-bid-normalised-v1`); Polymarket `POST /books` atomic Yes/No capture; Kalshi sides quoted from their own books; `config/wave2/live-policy-v1.json` derived by `--derive-policy` |

**Interpretations made in implementation, recorded for review.**

- *Two-sided* is enforced per outcome: each outcome must have a resting bid in its **own** book (Kalshi
  `yes_dollars` / `no_dollars`; Polymarket Yes / No token books). A side without bids is omitted, so the
  market is excluded as `incomplete_outcome_set`; it is never filled from the other side.
- The raw probability of an outcome is its own best bid; the complete set is divided by its sum. Bid is
  used on both venues because Kalshi books publish bids only, so a mid-price would require the
  reciprocal of the other side — the synthesis G2 forbids.
- Depth is the size at the best bid on both venues (the earlier single-book Polymarket parser summed all
  levels and is no longer on the live path).
- All Wave 2 detector output remains `screening_label = experimental`. The detector threshold (0.05) is
  the existing provisional screening reference, not a calibrated or significance-tested value (B7 pending).

## Wave 2 implementation notes — pending controlled cleanup

**Raw polling cadence.** Build Plan §12's adapter example still says `cadence_seconds` is “from B2”. The
Wave 2 acceptance record §1.2 assigns raw polling cadence, request plan and attempt ceilings to G1/B13/B1;
B2 remains the later policy for freshness, alignment, comparability, health and late data. Local Wave 2
implementation follows the acceptance record. This note records the discrepancy; it does not approve B1,
B2, B13 or any live polling. Update the Build Plan wording through controlled review before treating the
baseline as reconciled.

**Gate status.** B1, B11, B13, G1 and G2 remain pending external evidence and approval. Local synthetic
fixtures, configuration validation and tests do not close those gates. Real provider polling remains
disabled until terms/access, quota/cadence approval and local credentials are in place.

**Bounded probe attempt (2026-10-10 UTC).** The explicit five-request local probe was invoked with a
ceiling of five and one configured Odds API sport/region/market. It consumed three request attempts
(Polymarket discovery, Kalshi discovery, and Odds API current odds); each failed at transport before
an HTTP response. No provider response fields, rate/quota headers, Odds credits, candidate overlap,
or settlement rules were measured; Odds cost is unknown, not zero. The safe report is
`docs/testing/g1-probe-report.json`. This is a failed measurement attempt, not G1 evidence or approval.
It supplies no basis for B1 venue selection, B11 operating values, B13 cadence/ceiling, or G2/B2 policy.

**Connectivity retry (2026-10-11 UTC).** A new three-attempt smoke probe reserved one request for each provider and recorded `connect_failure` with no HTTP response for all three; the prior report remains unchanged. DNS resolved all provider hosts, the Python `certifi` bundle was present, no proxy environment variables or WinHTTP proxy were configured, and bounded TCP/443 checks failed for all three. The safe reports are `docs/testing/g1-probe-report-20261011T073140Z.json` and `docs/testing/g1-connectivity-diagnostic-20261011T073408Z.json`. This confirms no provider measurement was obtained; it does not identify which firewall/VPN/network policy denied egress and does not approve any gate or policy.

---

## B20 — LLM provider, model and request contract (Wave 4 §4.5)

**Recorded 12 Oct 2026, Aarnesh. Status: APPROVED 13 Oct 2026** (reported by Aarnesh; the approval is to be linked from MR-A's merge request). The controlled cleanup of Build Plan §05/§06/§14/§26 listed below is still pending. Before approval: no model call, secret or
spend-triggering command is enabled by this record. Supersedes the Anthropic-specific material in Build
Plan §05, §06, §14 and §26, which remains baselined text and is listed below as controlled cleanup.

| Item | Decision |
| --- | --- |
| Provider | **Groq** |
| Interface | **OpenAI-compatible** API |
| Base URL | `https://api.groq.com/openai/v1` |
| Default model | `openai/gpt-oss-120b` |
| Output | **strict JSON Schema**: `json_schema` with strict mode, all fields required, closed objects (`additionalProperties: false`), nullable fields explicit |
| Max concurrency | **1** (configured; enforced across workers only from MR-D — see D5) |
| Max tokens per attempt | **4096** initially |
| Application daily-call guard | **25** |
| Initial application spend cap (G5a and demo) | **1000 cents** |
| Secret | **`GROQ_API_KEY` only** |
| Enabled | **`false` by default** until D5 is recorded and the local secret exists |

**No provider-hosted tools.** No hosted web search, code execution or browser tooling; **Groq Compound,
provider-hosted tools and autonomous model agents are out of scope.** EDGEWISE retrieves, time-filters,
freezes and binds evidence itself; the model receives only the immutable evidence packet and returns
structured attribution JSON.

The reason is BR-07, not caution. A model that can fetch decides what evidence it may see *after* the
cutoff has been applied, which breaks temporal integrity, reproducibility (a replay would retrieve
different pages), provenance (it could cite material absent from the stored snapshot), injection
resistance, and cost control (calls outside the reservation ledger). The pipeline's tools — retrieval,
cutoff filtering, evidence binding, citation validation, budget reservation — are deterministic
application stages, not model-controlled ones.

If model tool-calling is ever needed, the only admissible form is an internal read-only
`get_bound_evidence(id)` restricted to items already in that job's bound snapshot: no network, no database
search, no provider call. That would be a **new controlled decision**, not an extension of B20.

**Deterministic validation remains mandatory** even with a guaranteed schema shape: citation ids must be in
the job's bound snapshot, each cited item's `available_at` must be at or before the job's cutoff, the
category must be one of the three or `unresolved`, and a supported category must carry the configured
minimum evidence (VAL-05). A schema constrains shape, not truth.

**Removed from the configuration surface:** `EDGEWISE_LLM_API_KEY` and `EDGEWISE_LLM_EFFORT`, together with
the thinking-effort, prompt-caching, per-MTok pricing, model-lifecycle and retirement material those
settings existed to serve. The surface becomes exactly: `EDGEWISE_LLM_PROVIDER`, `EDGEWISE_LLM_URL`,
`EDGEWISE_LLM_MODEL`, `EDGEWISE_LLM_MAX_CONCURRENCY`, `EDGEWISE_LLM_MAX_TOKENS`,
`EDGEWISE_LLM_DAILY_CALLS`, `EDGEWISE_ESCALATION_BAND`, `EDGEWISE_BUDGET_CENTS_TOTAL`,
`EDGEWISE_LLM_ENABLED`, `GROQ_API_KEY`. Secrets stay empty in examples.

**Amendment, 12 Oct 2026 (Wave 4 revision 2.3) — lease authority.** Wave 4 revision 2.2 described a
session-local `edgewise.worker_id`, compared against the run lease's `owner`, as preventing a stale
worker from spending. **That is retracted.** `SET edgewise.worker_id` is executable by any session holding
the application role, so the comparison was a consistency check, not a control. Lease authority is now an
**unguessable capability**: 256 random bits returned once by a `SECURITY DEFINER` lease-acquisition
function, stored only as a SHA-256 digest in a column the application role has no `SELECT` on, and
required by the definer procedures through which every spend and every run-scoped write passes. The
application role holds no INSERT, UPDATE or DELETE on those tables. This extends the privilege model
already used for `analysts.is_privileged` (SEC-02, SEC-03) and adds a migration step granting the new
procedures and revoking the direct writes. The residual exposure — process memory, environment, a log
that echoed the token, a superuser — is recorded in `WAVE-04-ACCEPTANCE.md` §7.1a rather than implied
away, and the capability must never be logged or formatted into an error message.

**Amendment, 12 Oct 2026 (Wave 4 revision 2.2).** B20 removed the previous provider's per-MTok pricing,
which left no data from which to compute an attempt's actual cost from returned token usage. Pricing is
restored not as a constant but as an **append-only `llm_prices` row** carrying `price_ref`, the two
per-MTok rates, `recorded_at` and the `source` the figures were read from. An attempt stores the
`price_ref` it is priced with, and a committed cost must be the figure the stored usage and those stored
rates derive — enforced by foreign key and CHECK, not by the caller. **A price change is a new
`price_ref`, never an edit**, so a historical attempt keeps the figures it was actually priced with.

The price key is `(price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)`, not
`price_ref` alone, so an attempt cannot name one provider and price from another's row. **`output_tokens`
means the provider's total billable completion tokens, reasoning included** where Groq bills them that
way; without that definition `EDGEWISE_LLM_MAX_TOKENS` caps nothing and the reservation is not a bound.

The reservation is a **conservative upper bound**, enforced as a CHECK on the attempt row rather than
applied by the caller:

```
reserved_cents = round(((input_tokens_counted + input_margin_tokens) × input_rate
                      +  max_tokens                                  × output_rate) ÷ 10⁶, 4)
```

`input_tokens_counted` is the count of the **exact canonical request packet**, tied to that packet's
digest by a foreign key, and `EDGEWISE_LLM_INPUT_MARGIN_TOKENS` covers residual disagreement with the
provider's tokenizer. A settlement may never exceed the reservation; a derived cost above it settles as
`capped` with a note and halts further calls on that budget. **Groq's published rates are not yet recorded**: the figures used in the
Wave 4 record's arithmetic are placeholders, and the real `llm_prices` row with its source is created
under D5. Until it exists the bound cannot be computed and `EDGEWISE_LLM_ENABLED` stays `false`.

**D5's second condition is weakened deliberately.** Build Plan §14 and the existing D5 entry assume a
provider whose workspace cap is a hard control. **No provider-side hard cap is claimed unless Groq offers
one and the team configures it**, with evidence. Where it is unavailable, the application's transactional
reservation ledger is the only enforcing control, which raises its importance rather than lowering it.

**G5a** benchmarks this one model on **fixture-based development data with no held-out leakage**. No other
model is introduced unless a later controlled decision requires a fallback.

**Controlled cleanup, not yet applied:** Build Plan §05's `LLM client` row (`anthropic` SDK), §06's
configuration list (`EDGEWISE_LLM_API_KEY`), §14's model-configuration block (`claude-sonnet-5-5`, effort,
cache rates, per-MTok pricing, retirement date) and §26's verification note. These are baselined and are
amended through review, following the B2 cadence-wording precedent. Until then this record governs and the
divergence is recorded rather than silent.

Affected artefacts: Build Plan §05/§06/§14/§25/§26, `src/backend/.env.example`, `requirements.lock` and
the `explain` extra, `docs/testing/WAVE-04-ACCEPTANCE.md` §4.5–§4.7, D5.

---

## B19 — Read-contract re-expansion for explanations (Wave 4 §8)

**Raised 13 Oct 2026, Aarnesh. Status: APPROVED 13 Oct 2026** (reported by Aarnesh; the approval is
linked from MR-A's merge request). Implemented in MR-A. B18 narrowed `ExplanationState` to `not_requested` and typed `attribution` as
literal `null`, which was right while nothing produced explanations; MR-A produces them, so both are
re-expanded through change control rather than populated silently.

| Field | Before | MR-A |
| --- | --- | --- |
| `ExplanationState` | `[not_requested]` | `[not_requested, queued, running, done, failed, deferred]` |
| `attribution` | `null` | `ExplanationAttribution` or `null`: `classification`, `confidence` (null exactly when unresolved), `narrative`, `evidence[]` of `source_id`, `source_ref`, `available_at` |
| `Classification` | — | `[information_driven, liquidity_driven, stale_pricing, unresolved]` |

`deferred` and `failed` are operational states and never carry a result; `unresolved` is a committed
result, not a fourth causal category (FR-16). The evidence list is read from the persisted citations,
never from model output (A-33). OpenAPI, fixtures, `scripts/check_contract.py`, both readers, the
frontend types and the report and feed rendering moved in one MR (D-1). The pre-existing `Attribution`
and `EvidenceItem` schemas used by the dataset routes are unchanged; no `501` route was implemented.

## B21 — Dataset-case contract and run-input pinning (Wave 4 §2.3)

**Approved 13 Oct 2026** (reported by Aarnesh; linked from MR-C's merge request), before MR-C's code.

| Item | Decision |
| --- | --- |
| Dataset case | `EvalDatasetCreate.cases[]` carries IN-04's `reference` (`information_driven`, `liquidity_driven`, `stale_pricing`, `unresolved`, `ambiguous`), `rationale`, `evidence_ref`, `labelled_at` and `case_version`; `discrepancy_id` is the stable case key. The labeller is the requesting analyst, recorded server-side |
| Dataset digest | `manifest_sha256`, computed at freeze over the cases in discrepancy order and exposed as `sha256:<hex>`; null while draft |
| Run inputs | derived from the frozen dataset and **pinned at creation**: sessions, complete derivations and their transform versions, detector, threshold and metric method references. Each case is explained at **its own** cutoff (its discrepancy's detection time); the run-level cutoff is the latest case's, for provenance only |
| Development identities | a development-only command provisions immutable `dev:` human analysts for the disabled-auth principals, one of them privileged; never promoted to Clerk identities. `AUTH_MODE=required` is unchanged |
| CLV | served **unavailable with its reason**; the contract's `Figure` already carries that state |

OpenAPI, fixtures, `scripts/check_contract.py`, the readers, frontend types and rendering move together
in MR-C (criterion B21-1).

## B10 — The FR-16 pipeline interpretation (Wave 4 §3.2; criterion B10-1)

**Recorded 13 Oct 2026, Aarnesh. Status: design APPROVED 13 Oct 2026** (reported by Aarnesh), **not
implemented.** Owners Aarnesh and Aditi. Approval does not license a compliance claim: until the approved
design is implemented and evidenced, **no FR-16 "multi-agent" compliance is claimed** anywhere — code,
tests, requirement levels, reports, dashboard strings or demo narrative — and FR-16 stays
`foundation`. Criterion B10-2 is a lint over the code, frontend and test names.

What MR-A builds is a **single-model, deterministic-stage pipeline**: retrieve evidence → apply the
cutoff → freeze and bind the snapshot → one strict-schema model call on the bound packet →
deterministic validation of citations and claims → commit or bounded retry. The stages are application
code, not agents, and one provider with one model is not an adjudication panel (B20).

The design to be decided under B10:

| Element | Proposal |
| --- | --- |
| Stages | the deterministic stages above, plus an optional second, independent assessment of the same bound packet |
| Adjudication condition | the first assessment's confidence falls inside `EDGEWISE_ESCALATION_BAND`, or two assessments disagree on the category |
| Adjudicator | a further model call on the same bound packet and both assessments, under the same budget ledger and the same no-tools rule |
| What "multi-agent" would mean | two or more independently prompted assessments of one frozen packet with a recorded adjudication rule — never a model with tools, never retrieval after the cutoff |

None of this is implemented: `EDGEWISE_ESCALATION_BAND` is reserved and unused, and the second
assessment and adjudicator do not exist.

---

## D5 — Paid resources: account, caps and keys

**13 Oct 2026 — the explanation-model part of D5 is APPROVED** (reported by Aarnesh on 13 Oct 2026;
the approval itself is to be linked from MR-A's merge request). The email-provider and hosting parts
below remain **open**. Owners: Kelvin and Aditi.

| Item | Decision |
| --- | --- |
| Account | Groq, on the **free tier**: no payment method and no billing, so no money can be spent |
| Provider limits for `openai/gpt-oss-120b` (as stated by the team) | **30 requests/minute, 1,000 requests/day, 8,000 tokens/minute, 200,000 tokens/day** |
| Provider-side hard cap | not applicable: the free tier is unbilled; the limits above are enforced by the provider |
| Application guard | the B20 reservation ledger, unchanged, as a **usage** guard: `EDGEWISE_BUDGET_CENTS_TOTAL=1000` notional cents, `EDGEWISE_LLM_DAILY_CALLS=25`, both enforced in the database. Concurrency 1 is **configured, not yet enforced across workers**: MR-A is serial by construction (G5a, one process, one call at a time); MR-D enforces one in-flight explanation when it adds the automatic worker |
| Price row | **notional**, at Groq's published paid rate, because the schema requires a positive bound: `input 15`, `output 60` cents per million tokens, source `https://console.groq.com/docs/model/openai/gpt-oss-120b`, read 13 Oct 2026. The record's 15/75 were placeholders; 60 is the published output rate |
| Key | `GROQ_API_KEY`, only in the ignored local `src/backend/.env`; never in CI, a log, a report or the repository |
| G5a | `python -m app.explain.g5a --execute …`: at most 3 episode revisions, 12 calls, one call every 65 s, synthetic development evidence marked not held out, figures-only report |

**How the free-tier limits sit against the configuration.** 25 calls a day is well inside 1,000; one
call at a time is inside 30 a minute. The binding limits are tokens: a request of up to ~3,900 input
tokens plus 4,096 output tokens fits 8,000 a minute only at about one call per minute, which is why G5a
paces at 65 s; and 25 full-size calls (~8,000 tokens each) would reach 200,000 a day. A limit the
provider enforces surfaces as an HTTP 429, which the pipeline records as `provider_error` and retries
within its bound — an operational outcome, never a result and never a cost. Lowering
`EDGEWISE_LLM_MAX_TOKENS` is the lever if that proves noisy.

**Moving to a paid tier later** is a data change, not a code change: record a new `llm_prices` row
(the rates become real) and set a provider-side cap with evidence, as conditions 1–2 below require.

**History — the paid-provider plan, before the free tier was chosen:**

**Yes, an Anthropic API key is needed** — by **Phase 9** (UC7, the explanation pipeline), first used at **G5a**, the configuration spike. Nothing before that can consume one: there is no `anthropic` dependency, no prompt and no call site, so a key issued today would sit unused on six machines with no cap behind it. That is the whole of D-02.

What has to exist before the first paid call, in this order:

1. **An account that owns the spend**, and a decision on whose it is — a team account, or one member's with reimbursement. This is lead time, not code, and it is the item most likely to be left until the week it blocks something.
2. **A hard limit set at the provider**, in a workspace scoped to EDGEWISE. The budget is **$75 total: $60 model, $15 embeddings** (project proposal). A provider-side cap is the control that still holds when **our own guard is the thing that is broken** — a retry loop or a mis-sized `max_tokens` cannot exceed it.
3. **`EDGEWISE_BUDGET_CENTS_TOTAL`**, server-enforced, as the second layer. It stops the run cleanly and records `resource_deferred` rather than failing mid-case, which is an operational outcome and **never** `unresolved` (Build Plan §14). Defence in depth, not the primary control.
4. **A key scoped to that workspace**, delivered into `.env` locally and into deployment configuration for anything deployed. Never into the repository, a log line or an exported artifact (SEC-07). Then `EDGEWISE_LLM_API_KEY` is added to `.env.example` in the same merge request as the `Settings` field and the budget guard.

**Cost estimate to size the cap against** (Build Plan §14): roughly **$0.027–0.042 per attribution call**, about **$0.035–0.060 per committed explanation** including retries, failures and escalation, and **$8–17 for the semester** at ~200 episodes × ~1.2 revisions. Comfortably inside the $60 line — which is the reason to cap it rather than to trust the estimate.

D5 also covers the **email provider** (domain, quota and whether it supports idempotency — unresolved, and until it is tested this plan does not claim duplicate-free handoff) and **hosting and storage** before any deployment.

**CI never holds a paid credential**, whatever D5 settles. `scripts/check` asserts none is set in the shell and the suite blocks non-loopback connections; the control that matters is that no credential exists where tests run.

## Governance: phase plans are not committed

**Decided.** `docs/design/phases/` is gitignored. Phase plans are working documents; they are drafted, reviewed in conversation, and superseded.

**The obligation that creates.** A plan that is not in the repository cannot be reviewed through the graded merge-request process, so nothing binding may live only there. Everything that governs implementation is tracked:

| Binding content | Tracked in |
| --- | --- |
| Decisions, their reasoning and what they supersede | this file |
| Scope, exclusions, exit criteria and their evidence | `docs/testing/PHASE-0N-ACCEPTANCE.md` |
| Architecture and the design being implemented | `docs/design/EDGEWISE_Build_Plan.md` |
| Approved changes to the baseline | Build Plan §25 change register |
| How to work in the repository | `CONTRIBUTING.md`, `docs/design/DEVELOPING.md` |

**The reviewer's alternative was to commit the plans**, which is also coherent and arguably simpler. It was not chosen: the plans carry conversational revision history and superseded reasoning that would need curating before each merge request, and the acceptance record is what a reviewer actually needs. The cost is this table — if a binding rule ever exists only in an untracked plan, the policy has been broken rather than merely bent.

## Toolchain notes

**`happy-dom` replaces `jsdom` as the test environment.** jsdom 30.1.2 wanted Node `^22.22.2` against a development Node of 22.14.0 (`EBADENGINE`), so it was first pinned back to 29.1.1. That removed the warning but not the real problem: **jsdom took 30–90 seconds to initialise on a Windows dev machine, straddling vitest's 60-second worker timeout**, so the suite failed intermittently with *"Timeout waiting for worker to respond"* — reproducibly, and not as a flake worth re-rolling. happy-dom 20.14.5 accepts Node `>=20`, runs the same two tests in 16–30 s, and is ample for a component render. One fewer dependency with an awkward engine range.

**Compose password defaults.** `POSTGRES_PASSWORD` uses `${POSTGRES_PASSWORD:-edgewise_local_dev}` rather than the `:?` form, which aborted `docker compose down` as well as `up`. The container binds to loopback and `.env` supplies a real value where one is wanted.

**Windows: use `127.0.0.1`, not `localhost`.** `localhost` resolves to IPv6 first and stalls before falling back. The README says so.

## V-1 — Third venue (Wave 3 §5)

**Recorded 12 Oct 2026, Aarnesh. Status: outcome B PROPOSED; not approved until the change request
is reviewed.** Outcome A is not available on evidence: the bounded third-venue spike (3 public GETs,
no credentials) found PredictIt refusing access (HTTP 403) and Manifold's October market play-money,
matching only the "No change" bracket exactly, with inconsistent resolution wording. Outcome B is
raised as [`CR-WAVE3-SCAL-01-PERF-02.md`](CR-WAVE3-SCAL-01-PERF-02.md): two independent venues,
SCAL-01/PERF-02 stay `foundation`, resilience criterion R-1b applies (R-1a does not), and the V-2 lint
refuses any three-venue claim. A two-venue demo without this record would be outcome B by silence;
this record is what prevents that.

**Coverage diagnosis (C-1, C-2).** Recorded in `docs/testing/WAVE-03-COVERAGE-DIAGNOSIS.md`; the
alignment sweep is reported, not adopted. Any retuning is a B2 revision.

## B7 — Detector methodology gate (Wave 3 §7; criteria B7-1, B7-2)

**Recorded 12 Oct 2026, Aarnesh. Status: PROPOSED methodology for review by the statistics owner
(Sean) and the team; NOT approved. Implementation is unchanged:** `cross-venue-range-v1` stays exactly
as Wave 2 shipped it (a test pins its SHA-256), with `screening_label = 'experimental'` on every
surface and the provisional 0.05 screening reference. Nothing in Wave 3 claims validated
significance; DET-01, DET-03 and DET-05 stay `foundation`.

| # | Item | Proposal (not a decision) |
| --- | --- | --- |
| 1 | **Statistic for release**, and the divergence from Build Plan §13 | Wave 3 releases nothing new. The candidate for release is §13's **clipped log-odds difference** between venues' normalised probabilities. `cross-venue-range-v1` (absolute probability-point range) diverges from it: equal point gaps near 0.5 and near 0.02 are treated alike, whereas log-odds weights the tail. Either choice must be stated on the dashboard when adopted |
| 2 | **Clipping epsilon and out-of-domain routing** | Clip probabilities to [ε, 1−ε] with ε = 1e-4 before log-odds; a probability outside (0, 1) is routed to `detection_error` with its reason (DET-03), which `cross-venue-range-v1` already does |
| 3 | **Calibration procedure, data and freeze point** | Calibrate the null distribution of the statistic on same-cycle comparable pairs from sealed, frozen sessions only; freeze the dataset (session ids and derivation ids) before any threshold is computed; the Wave 2 session alone (18 comparable decisions) is far too small, so calibration needs further bounded sessions under B11 |
| 4 | **FDR family and what multiplicity is corrected over** | Benjamini–Hochberg over all comparable decisions in one frozen run (every event × outcome × evaluation), at a q to be set by Sean; per-episode reporting, not per-cycle |
| 5 | **Rule that retires `experimental`** | Only a baselined B7 decision with a frozen calibration set, a documented false-positive rate on held-out sessions, and the release statistic implemented behind a new `detector_method` id (never by changing `cross-venue-range-v1` in place, which would reinterpret the Wave 2 evidence) |

Until this record is approved, the threshold remains a screening reference and every flag remains
`experimental`.
