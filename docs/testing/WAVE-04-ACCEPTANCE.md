# Wave 4 acceptance record — explanation pipeline, minimal Clerk, evaluation and analytics

> **Phase 9 explanation pipeline · minimal Phase 10 identity boundary · Phase 11 backtesting,
> evaluation and analytics.** Gated on **D5** (spend) and the evaluation protocol.

Status: **binding, written before implementation.** Revision **2.14**, 13 Oct 2026.
Owner: Khaitan Aarnesh (Lead Developer).
Predecessors: `WAVE-01-ACCEPTANCE.md`, `WAVE-02-ACCEPTANCE.md`, `WAVE-03-ACCEPTANCE.md`.

Revision 2.0 closed five structural defects found in review of 1.0 — cross-MR foreign keys that made
each migration unapplicable alone, no evidence-binding relation before inference, no foreign key from a
committed explanation to its snapshot, no sealed-session constraint on run inputs, and no lease, fence,
recovery or result DDL at all — and recorded the approved **Groq** provider decision (**B20**, §4.5).

Revision **2.1** closed four more: an attempt table that could not represent an attempt in progress, a
budget ledger that could not reclaim a crashed reservation and enforced only the system-wide half of
RES-01, a case/job/snapshot identity that left two invalid pairings legal, and a run lifecycle that
existed only as prose.

Revision **2.2** closed four more again, three of them about money: a settlement that could exceed its
reservation and a cost with no data to derive it from, a daily allowance with no safe rollover, a spend
path the lease fence did not reach, and a manifest hash whose membership was free to change after
finalisation.

Revision **2.3** closed three, one of which is a **retraction**: the reservation bound was explained but
never constrained, the lease-owner check rested on a session variable any application session can set —
a claim withdrawn and replaced by a capability the application role cannot read or forge — and the bound
trusted a client-supplied input count with no tie to the packet actually sent.

Revision **2.4** closed four: lease authority named no role, no credential route and no run-state
precondition; a `capped` settlement wrote the reservation into a column named "actual"; a CHECK rejected
the record of an over-bound provider response **after** the paid call, which is the one failure mode this
record had already corrected once; and retracted worker-ID wording survived in live text.

Revision **2.5** closed five more plus a self-contradiction: the bound evidence packet was not tied to
the packet actually sent, citations were validated and never persisted, the job lifecycle was an enum
rather than a transition matrix, the over-bound result and its budget fault were not atomic, an `ok`
result could carry no usage at all — and five live statements still claimed a token over-run is refused
after 2.4 removed that rule.

Revision **2.6** closed three blockers and two tightenings: the bind procedure wrote a generated column
and **could not have executed**, the citation count was reconciled only on the commit that created it,
the binding had no job-lifecycle precondition, `retry_count` was free to move on any other transition,
and citation ordinals were unique rather than contiguous.

Revision **2.7** closed two provenance gaps and one tightening: the request packet was hashed but never
**retained**, the provider's response artifact was not retained at all — losing the malformed and
schema-invalid bodies that most need inspecting — and `evidence_snapshots.item_count` was writable
metadata nothing reconciled.

Revision **2.8** closed the gap those fixes exposed: the content-addressed store is **outside
PostgreSQL**, and the existing orphan sweep's reference inventory would delete Wave 4's retained
artifacts — and already deletes Wave 2's HTTP-error response evidence. §8.2 specifies the inventory, the
liveness gate, the call-site ordering and the restore drill, and retracts two claims 2.7 made about what
a foreign key can guarantee.

Revision **2.9** closed a defect 2.8 itself introduced: a terminal run kept its lease for ever, so one
completed backtest blocked artifact cleanup permanently. `terminalize_run` supersedes the lease and
transitions the run atomically, the lifecycle trigger refuses a terminal transition while a lease is
current, and that trigger is finally **written out as DDL** rather than described.

Revision **2.10** fixes two defects in that new procedure: its `completed` precondition counted unsettled
cases across **every** run, and it locked the lease before the run — the reverse of `acquire_run_lease`,
and a reproducible deadlock. §7.1b now declares one global lock order for every procedure and trigger.

Revision **2.11** is a **delivery re-sequencing**, decided by the team on 13 Oct 2026, plus the five
decisions it forced. Core functionality goes first: **MR-A** (explanation pipeline, with the minimal
internal analyst and system-actor foundation moved into it) → **MR-C** (evaluation) → **MR-D**
(integration, exit and the payload-sweep repair) → **MR-E** (Clerk verification, frontend integration,
profile provisioning — the former MR-B, now last). The Clerk-first MR-B → MR-A dependency is
**withdrawn**: nothing in MR-A, MR-C or MR-D depends on Clerk. The five decisions — the existing `public`
schema, the `edgewise_worker` role only, replay work fail-closed until MR-C, MR-A's own payload sources
registered in the sweep, and an explicit `analyst_kind` for the system actor — are in §2.2, and MR-A's
complete executable DDL is §17. Change log is §16.

Revision **2.12** is MR-C's first commit, written after MR-A merged (`main` = `a4eaf73`, head `0017_explanation_layer`). It records five decisions approved on 13 Oct 2026 (§2.3) — **B21** for the dataset-case contract, run inputs **pinned at creation** with **every case explained at its own cutoff**, development-only analyst provisioning, a dataset manifest digest, and CLV served as unavailable — corrects the record's own run-case DDL, which forced every case onto the run's cutoff, and adds MR-C's executable DDL as §18.

Revision **2.13** is MR-D's first commit, branched from MR-C's local tip and **dependent on MR-C**. It records four decisions approved on 13 Oct 2026 (§16, 2.13): a **scoped concurrency deferral** — one explanation worker, one job at a time, enforced in-process and never described as a database-wide control; the **offline full gate as MR-D's implementation evidence**, with the bounded live session a separately recorded, separately approved demonstration; **first-party market-data evidence** with no new numeric thresholds; and `information_driven` **retained in the contract but refused** while the bound evidence is first-party only. Automatic explanation is wired at the detector, not discovered by the worker.

The narrative plan at `docs/design/phases/WAVE-04-explanation-identity-and-evaluation.md` is working
material and is **not committed**. Anything a merge request is judged against is here, before the code.

**Branching: one MR at a time, each from merged `main`.** Wave 4 does **not** stack branches. MR-A is
branched from `main` after Wave 3 has merged; it is pushed, reviewed, approved and merged; then MR-C is
branched from the new `main`; then MR-D; then MR-E. **No Wave 4 branch is ever based on a sibling
branch, so none is ever rebased and no migration is ever renumbered.** The full sequence, the problems it
removes and the cost it accepts are in §14.1.

**Wave 3 merged on 12 Oct 2026.** `origin/main` is at `6eadde6`, with all four Wave 3 MRs as ancestors.
`fix/wave3-episode-outcome-closure` was the scratch base for this record's planning and **is not a base
any MR ships from** — MR-A branches from `main`, as `feat/wave4-explanation-pipeline`.

**The head, read not predicted (§14.2):** the single Alembic head on `main` at MR-A's branch creation is
**`0016_feed_health`**, so MR-A's migration is **`0017_explanation_layer`** with
`down_revision = "0016_feed_health"`. Revisions up to 2.10 labelled it `0018`, with `0017` reserved for
MR-B; that slot no longer exists, which is exactly why §2.1 calls the digits labels.

**Carried forward from Wave 3, not a Wave 4 blocker:** main's own `WAVE-03-EXIT-EVIDENCE.md` records
**S-5/S-6 as OUTSTANDING** — no dry run from a clean clone on a machine that is not the author's, and
none after the last code change. Wave 3 merged with that open; it is a Wave 3 exit item that remains
open, and Wave 4 neither closes it nor depends on it.

---

## 1 What Wave 3 left, in facts

| Fact | Value | Source |
| --- | --- | --- |
| Gate at `544bfe0` | **1045 backend tests, 0 skipped · 25 requirements, 0 skipped/0 failed · contract ok, 34 states · 54 frontend · build · 5 Linux shutdown** → `ALL CHECKS RAN AND PASSED` | `WAVE-03-EXIT-EVIDENCE.md` |
| Migrations | 16, through `0016_feed_health` | repository |
| Requirement levels | **all 25 at `foundation`**; nothing `covered` | `tests/requirements.txt` |
| Merged to `main` | **nothing** from Waves 1–3; `origin/main` is 3 merges deep | `git` |
| **D5** | **OPEN.** Account, provider-side cap, `EDGEWISE_BUDGET_CENTS_TOTAL`, scoped key. Budget **$75 ($60 model, $15 embeddings)** | `DECISIONS.md` |
| **B7** | PROPOSED, not approved. `cross-venue-range-v1` pinned by a SHA-256 test; every surface `experimental` | `DECISIONS.md` |
| **B17** | Deferred ⇒ **exactly one revision per episode** | `DECISIONS.md` |
| **V-1** | outcome **B** proposed: **two venues**; SCAL-01/PERF-02 stay `foundation` | `DECISIONS.md` |
| `ExplanationState` enum | **`['not_requested']` only** | `openapi.yaml` |
| `attribution` | **`{"type": "null"}`** — "Wave 2 does not request or produce explanations" | `openapi.yaml` |
| `BacktestState` | `[queued, running, completed, partial, failed, aborted]` — already full | `openapi.yaml` |
| `EvalDatasetState` | `[draft, frozen]` — already full | `openapi.yaml` |
| Stub operations | **14** in `contract_only.py` (9 GET, 3 POST, 2 PUT) | repository |
| SDKs | `anthropic==1.12.1`, `langgraph==1.2.14` **installed and locked, no call site** | `requirements.lock` |
| Auth | fail-closed boundary exists; `AUTH_MODE=required` with no verifier answers **501**. Clerk replaces **only the Verifier** | `app/api/auth.py` |

**B18 did more than add fields.** It *narrowed* `ExplanationState` to a single value and typed
`attribution` as literal `null`. That was the right call for Wave 2 — do not advertise states you cannot
produce — but it means Wave 4 must **re-expand both through change control**, not merely populate them.
Raised as **B19** (§8).

---

## 2 Scope, tracks and ordering

| Track | Contents | Owner |
| --- | --- | --- |
| **A** | Phase 9: explanation jobs, attempts, results, **evidence snapshots**, structured-output validation, the budget guard, **the minimal internal analyst and system-actor foundation**, and **G5a** | Aarnesh |
| **C** | Phase 11: backtest runs, manifests, evaluation datasets and cases, metrics, analytics | Aarnesh + Sean |
| **D** | Integration, replay reproducibility, fixtures, evidence and exit checks, the payload-sweep repair | Aarnesh |
| **E** | Minimal Phase 10, **last**: Clerk JWKS verification, frontend integration, human-analyst provisioning (formerly Track B) | Aarnesh |

**Revision 2.11 re-sequences the tracks: A → C → D → E.** Up to 2.10, Track B (Clerk) went first because
the explanation layer references `analysts` for `budget_ledger.account_id` and
`explanation_jobs.requested_by`. That dependency was on the **table**, not on Clerk: RES-01 needs an
actor for every job and an account for every ledger, and an internal system actor satisfies both. So
the minimal `analysts` foundation moves into **MR-A** with an explicit `analyst_kind` (§6.0), and
everything Clerk-specific — JWKS verification, allowlists, provisioning human analysts from Clerk
`user_…` identifiers, the frontend login flow — becomes **MR-E**, after the core is merged. **Nothing in
MR-A, MR-C or MR-D depends on Clerk**, and the fail-closed `501` boundary in `app/api/auth.py` is
unchanged until MR-E.

Tracks A and C are independent **of each other** in content, but they are still taken **in sequence**
(§14.1): the aim is one unmerged head at a time, not the shortest dependency graph. A's only external
gate is **D5**, which affects **one** step (G5a) and nothing else.

---

### 2.1 The migration chain is linear, and so is the delivery

Revision 1.0 had `explanation_jobs.run_id REFERENCES backtest_runs(id)` created by MR-A while
`backtest_runs` is created by MR-C, and `backtest_runs.requested_by REFERENCES analysts(id)` created by
MR-C while `analysts` is created by MR-B. **Neither migration could be applied on its own**, so neither
MR was independently reviewable or testable.

Alembic is a single linear chain, and §14.1 makes the delivery linear to match: each MR is written
against the merged `main`, so there is only ever one unmerged head.

**The revision names below are labels for the order and the content, not assigned identifiers.** Each
migration's real revision and `down_revision` come from `alembic heads` on the freshly pulled `main` at
the moment its branch is created (§14.2). MR-A's was read on 13 Oct 2026 as `0016_feed_health`, so it is
**`0017_explanation_layer`**; MR-C's is unknown until MR-A merges, and MR-E's until MR-D merges. What
this table fixes is **which migration creates what, and in what order** — and that a cross-MR foreign key
is added by the **later** migration:

| Revision | MR | Creates | Adds to earlier relations |
| --- | --- | --- | --- |
| `0017_explanation_layer` | **MR-A** | the `edgewise_worker` role; **`analysts`** (internal identity with `analyst_kind`, §6.0) and its **one seeded system analyst**; `llm_prices`, `explanation_request_packets`, `llm_response_artifacts`, `budget_ledger`, `budget_daily_usage`, `budget_reservations`, `budget_reservation_settlements`, `explanation_job_transitions`, `explanation_jobs` (with `run_id`, `run_cutoff_at`, `epoch` and **no FK on any of them**), `explanation_attempts`, `explanation_attempt_results`, `evidence_items`, `evidence_snapshots`, `evidence_snapshot_items`, `explanation_job_evidence`, `explanations`, `explanation_evidence`; the MR-A procedures (§17) | — |
| `<next>_evaluation_layer` | **MR-C** | `backtest_runs`, `run_leases`, `run_input_manifests`, `run_input_sessions`, `run_case_inputs`, `run_case_results`, `backtest_results`, `eval_datasets`, `eval_cases`; the `edgewise_owner` role and the full definer hardening | **`explanation_jobs (run_id, run_cutoff_at) → backtest_runs (id, cutoff_at)`**; **`explanation_jobs (run_id, epoch) → run_leases (run_id, epoch)`**; **`session_derivations.is_complete`** generated column and `UNIQUE (id, is_complete)`; the lease fence, run-lifecycle triggers, and the capability body of `assert_capability` |
| *(MR-E, if any)* | **MR-E** | whatever human-analyst provisioning needs beyond §6.0's table — decided when MR-E is branched | grants for provisioning writes to `analysts` |

**`session_derivations` has no `is_complete` column today.** Verified against `0008`: it has
`UNIQUE (session_id, derivation_version)` and `UNIQUE (id, session_id)` and nothing else. Revision 1.0's
`run_input_sessions` foreign key referenced a key that does not exist. MR-C's evaluation migration adds the generated column
and the unique key — additive and safe on a table whose `state` values are already constrained.

`collection_sessions` **does** already carry `is_sealed` and `UNIQUE (id, is_sealed)` from `0002`, so the
sealed-session constraint in §7.1 needs no schema addition. Revision 1.0 simply failed to use it.

**The cross-run foreign key is composite, not single-column.** Revision 2.0 said the evaluation migration adds
`run_id → backtest_runs(id)`. That is not enough: a job also declares `run_cutoff_at`, and a single-column
key lets a job claim a cutoff its run does not have. MR-C's evaluation migration adds
**`(run_id, run_cutoff_at) → backtest_runs (id, cutoff_at)`** against the `UNIQUE (id, cutoff_at)` that
`backtest_runs` already carries. Verified: a job declaring `2026-10-09` against a run whose cutoff is
`2026-10-05` is **refused** on that key.

**Consequences for delivery.** `0017_explanation_layer` holds `budget_ledger.account_id` and
`explanation_jobs.requested_by`, both referencing `analysts`, and **creates `analysts` itself** (§6.0), so
MR-A depends on nothing unmerged. MR-C depends on MR-A in chain position only; MR-E adds Clerk behaviour
to a table that already exists. **Each MR's predecessor is its parent commit.**

### 2.2 The five decisions revision 2.11 records

The re-sequencing exposed five points where this record assumed something the merged code does not
have. Each was decided by the team before MR-A's code, and each is binding:

| # | Conflict | Decision |
| --- | --- | --- |
| 1 | The record's procedures declared `SET search_path = pg_catalog, edgewise` and its catalog queries filtered `table_schema = 'edgewise'`; **every migration on `main` uses `public`** (`0016`'s evaluator declares `search_path = public`) | **The existing `public` schema, everywhere.** No second schema. Every `SECURITY DEFINER` function declares `SET search_path = pg_catalog, public`; `CREATE` on `public` is already withheld from `PUBLIC` by `0005` |
| 2 | Only `edgewise_app` exists (`0005`, NOLOGIN); the record grants to `edgewise_worker` and assigns ownership to `edgewise_owner` | **MR-A creates `edgewise_worker` only**, NOLOGIN, by the `0005` pattern. Definer functions are owned by the **current migration role, which owns the tables**, with a pinned `search_path` and `EXECUTE` revoked from `PUBLIC` before the grant. `edgewise_owner`, the full role hardening and the A-29 lint stay in **MR-C** |
| 3 | Lease and capability fencing need `run_leases` and `backtest_runs`, which MR-C creates | **Replay (run-scoped) jobs fail closed until MR-C.** MR-A's `assert_capability` refuses every job whose `run_id` is set, whatever capability is offered (path `209`); live jobs need none. Leases, the fence, recovery, terminalisation and backtest runs — with their criteria and tests — stay in **MR-C** |
| 4 | `sweep_orphans()` consults only `poll_responses.payload_ref`, so MR-A's blobs would be deleted once past `min_age` | **MR-A registers its own three sources** — `evidence_items`, `explanation_request_packets`, `llm_response_artifacts` — in the existing sweep, so it ships no blob the sweeper deletes. The Wave 2 `poll_attempt_results` repair, the catalog meta-test, the liveness expansion and the restore drill stay in **MR-D** (§8.2) |
| 5 | §6's `analysts` required `clerk_user_id NOT NULL`, so a system actor would need a **fake Clerk identifier** | **Internal identity is explicit**: `analyst_kind` is `system` or `human`; `clerk_user_id` is nullable and unique when present; a CHECK requires `system → clerk_user_id IS NULL` and `human → clerk_user_id IS NOT NULL`; exactly one stable system analyst is seeded, identified by `system_key = 'system'`. MR-E provisions human analysts idempotently from Clerk `user_…` identifiers (§6.0) |

---

### 2.3 The decisions revision 2.12 records

Approved 13 Oct 2026 (reported by Aarnesh), before MR-C's code, after comparing the record with the
merged contract and auth code:

| # | Conflict | Decision |
| --- | --- | --- |
| 1 | The contract's dataset case was `{discrepancy_id, label}`; `eval_cases` requires IN-04's `reference`, `rationale`, `evidence_ref`, `labelled_at`, `labeller_id`, `case_version` | **B21**: the contract's case carries the IN-04 fields; `discrepancy_id` stays the stable case key (`case_key = discrepancy_id`). OpenAPI, fixtures, readers, frontend types, rendering and contract tests move together |
| 2 | `BacktestRequest` is `{dataset_id, note}`; a run needs inputs, a cutoff and method references | **Derive from the frozen dataset and pin at creation.** Each case keeps **its own historical cutoff** — its discrepancy's `detected_at`. The run-level `cutoff_at` is the latest included case's, **for provenance only**. Every replay explanation uses the **case** cutoff, never the run's, so later evidence cannot reach an earlier case. Detector, threshold and metric method references, and each pinned derivation's transform version, are persisted at creation; nothing resolves "current" methods later. An unfrozen or empty dataset, or a case without a sealed session and a complete derivation, is refused (PROC-06) |
| 3 | `requested_by`, `created_by` and `labeller_id` reference `analysts`, and no human analyst exists before MR-E | A **development-only** command provisions separate, immutable **`dev:`** human analysts matching the disabled-auth development principals, including a privileged demo identity. The request's principal resolves to `analysts.clerk_user_id`; no row means 403. `AUTH_MODE=required` stays fail-closed (501 with no verifier); no Clerk, JWKS or browser auth. These rows are never promoted to Clerk identities: Clerk users are separate rows in MR-E |
| 4 | The contract's `EvalDataset.manifest_digest` has no column | **`eval_datasets.manifest_sha256`**, computed when the dataset is frozen over its cases in deterministic order, exposed as `sha256:<hex>` like every other reference in the system |
| 5 | The contract's analytics carry `clv`, which the record never defines | **`clv` is served unavailable with its reason** — the contract's `Figure` already represents an unavailable figure with a reason, so no shape change is needed. Never zero, never fabricated |

**And one correction the second decision exposed in the record itself.** Through 2.11
`run_case_inputs` declared `FOREIGN KEY (run_id, cutoff_at) REFERENCES backtest_runs (id, cutoff_at)`
next to `FOREIGN KEY (evidence_snapshot_id, cutoff_at)` and the binding's job-cutoff agreement — so
every case's snapshot had to carry the **run's** cutoff, which is exactly the later-evidence leak
decision 2 forbids. A case input now carries **its own `cutoff_at`** (equal to its snapshot's, and so
to its job's) and **`run_cutoff_at`** keyed to the run, with `CHECK (cutoff_at <= run_cutoff_at)`.
Path `102` is restated accordingly. `explanation_jobs` already allowed this: MR-A's
`CHECK (run_cutoff_at IS NULL OR cutoff_at <= run_cutoff_at)` never required equality.

## 3 Gates

| Gate | What it blocks | Status | Owner |
| --- | --- | --- | --- |
| **D5** | **any enabled model call, secret, or spend-triggering command** | **approved 13 Oct 2026 for the explanation model** on the Groq free tier (reported by Aarnesh; DECISIONS.md D5); email and hosting parts open | Kelvin + Aditi |
| **B20** | the provider, model and request contract (§4.5) | **approved 13 Oct 2026** (reported by Aarnesh; linked from MR-A) | Aarnesh |
| **B10** | any claim of **FR-16 "multi-agent" compliance** | design **approved 13 Oct 2026** (reported by Aarnesh); **not implemented**, so still no compliance claim | Aarnesh + Aditi |
| **B7** | any claim of **calibrated significance** | PROPOSED | Sean |
| **B8** | any claim of **sufficient event groups / cases** | not measured | Sean |
| **B19** | the re-expanded read contract (§8) | **approved 13 Oct 2026** (reported by Aarnesh); implemented in MR-A | Aarnesh |
| Frozen held-out dataset | any **final accuracy** figure | does not exist | Sean |
| Compliant full-workload benchmark | any **PERF-06 compliance** claim | not measured | Aarnesh |

### 3.1 D5, restated for the approved provider

**D5 is still the gate.** Its four conditions are now:

1. a **Groq project or account owns the spend**, and whose it is, is decided;
2. **provider-side billing or spend control is configured and evidenced where available** — and the record
   claims **no provider-side hard cap unless the provider actually offers one and the team configures it**;
3. the **application database reservation guard** (§4.4) is the independent second layer, and it is the
   layer this repository controls;
4. **no enabled model call, secret, or spend-triggering command exists before D5.**

Condition 2 is deliberately weaker than the earlier wording. Build Plan §14 and D5 were written for a
provider whose workspace caps are a hard control; that must not be asserted of a different provider
without evidence. Where a hard cap is unavailable, **§4.4's ledger is the only enforcing control**, which
raises rather than lowers its importance.

### 3.1a Buildability is not execution

The rule is **not** "no model call can be written". It is:

> **No enabled model call, secret, or spend-triggering command may exist before D5.**

Everything else in Track A is buildable and testable now:

- The client is written behind an **explicit disabled-by-default setting**
  (`EDGEWISE_LLM_ENABLED=false`), and startup refuses `true` unless the budget cap **and** `GROQ_API_KEY`
  are both present.
- **All tests use fake or recorded clients.** A lint asserts **no test can instantiate the real Groq
  client or read `GROQ_API_KEY`** — not merely that none currently does.
- **No command in the repository can spend by default.** The G5a entry point requires an explicit flag
  *and* a configured cap, and refuses otherwise.
- `scripts/check` continues to assert no provider secret is present in the shell, and the suite continues
  to block non-loopback connections, so **no real provider call is possible in CI**.

**G5a is the only point allowed to make bounded paid calls, and only after D5.** This is the same
raw-first pattern that let G1b-real precede G2: build and test the whole path against recorded responses,
and gate only the step that touches the outside world.

### 3.2 B10 — the multi-agent claim

The conditional multi-stage pipeline with adjudication is Build Plan **B10**, which is not recorded.
Until it is recorded **and approved**:

- fixture-only pipeline stages are fine, and are what Wave 4 builds;
- **no FR-16 "multi-agent" compliance claim** appears in any test name, requirement level, report,
  dashboard string or demo narrative;
- FR-16 stays `foundation`.

Criterion **B10-1** records the design; **B10-2** is a lint over the codebase and docs for the claim.

### 3.3 B7 and B8 constraints on Phase 11

Track C **builds** the runner, manifests, the frozen-dataset mechanism, labels and metrics. It **claims**
none of the following until all four hold:

1. **B7** methodology approved;
2. **B8** confirms sufficient event groups and cases;
3. the frozen held-out dataset exists;
4. the compliant full-workload benchmark is measured.

So: no calibrated significance, no final explanation-accuracy figure, no PERF-06 compliance. Every metric
reports its **numerator, denominator and method version**, and an uncomputable metric reports
**unavailable with its reason**, never zero — OUT-03 and the MON-01 discipline already in the codebase.

---

## 4 Phase 9 — the explanation pipeline

### 4.1 One job per episode revision, and the live/replay split

B17 is deferred, so there is exactly one revision per episode, and therefore **one live explanation per
episode**. That is what makes the cost estimate hold: Build Plan §14 bills per **episode revision**, not
per cycle.

```sql
CREATE TABLE explanation_jobs (
  id               bigserial PRIMARY KEY,
  episode_id       bigint NOT NULL,
  episode_revision int    NOT NULL,
  -- RES-01 requires a PER-ACCOUNT control, so a job must have an actor. Automated live
  -- explanations are attributed to the single system analyst (6.0, paths `89`, `206`); a replay
  -- job is attributed to the analyst who requested the run.
  requested_by     bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  -- run_id, run_cutoff_at and epoch carry NO foreign key in 0017; MR-C's evaluation migration
  -- adds both composite keys once backtest_runs and run_leases exist (2.1)
  run_id           bigint,
  run_cutoff_at    timestamptz,
  -- the lease epoch under which a replay job was created: provenance, and the column the
  -- fence in 7.1a reads
  epoch            bigint,
  is_live          boolean GENERATED ALWAYS AS (run_id IS NULL) STORED,
  state            text NOT NULL CHECK (state IN ('queued','running','done','failed','deferred')),
  is_done          boolean GENERATED ALWAYS AS (state = 'done') STORED,
  is_terminal      boolean GENERATED ALWAYS AS
                     (state IN ('done','failed','deferred')) STORED,
  -- a retry is bounded, and the bound is a CHECK rather than a loop counter in the worker
  retry_count      int NOT NULL DEFAULT 0
                     CHECK (retry_count >= 0 AND retry_count <= 3),
  defer_reason     text,
  -- EVERY job carries a cutoff: the case cutoff for a run, the binding time for a live job.
  -- Revision 1.0 made it NULL for live jobs, which left the evidence-cutoff agreement in 5.2
  -- unenforceable for exactly the path that runs most often.
  cutoff_at        timestamptz NOT NULL,
  -- RES-01's two layers are two ledger rows, and each slot may only point at a ledger of its
  -- own scope. The constant generated columns make that a foreign key rather than a convention.
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope     text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope    text GENERATED ALWAYS AS ('account'::text) STORED,
  prompt_ref       text NOT NULL CHECK (btrim(prompt_ref) <> ''),
  model_ref        text NOT NULL CHECK (btrim(model_ref)  <> ''),
  schema_ref       text NOT NULL CHECK (btrim(schema_ref) <> ''),
  created_at       timestamptz NOT NULL,
  settled_at       timestamptz,
  UNIQUE (id, is_done),
  UNIQUE (id, cutoff_at),
  -- the key 7.1a uses to prove a case's job belongs to that case's run
  UNIQUE (id, run_id),
  FOREIGN KEY (episode_id, episode_revision)
    REFERENCES episode_revisions (episode_id, revision) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CHECK ((state = 'deferred') = (defer_reason IS NOT NULL)),
  CHECK (defer_reason IS NULL OR defer_reason IN
         ('budget_exhausted','daily_call_limit','concurrency_limit','provider_unavailable')),
  CHECK ((state IN ('done','failed','deferred')) = (settled_at IS NOT NULL)),
  CHECK ((run_id IS NULL) = (run_cutoff_at IS NULL)),
  CHECK ((run_id IS NULL) = (epoch IS NULL)),
  -- a historical job may not look past its run's cutoff
  CHECK (run_cutoff_at IS NULL OR cutoff_at <= run_cutoff_at)
);

-- At most ONE live job per episode revision; any number of distinct replay jobs.
-- A plain UNIQUE (episode_id, episode_revision, run_id) does NOT give this: NULLs compare
-- distinct, and a second live job was accepted in probe. Same defect class as detector_scopes.
CREATE UNIQUE INDEX uq_live_explanation_job
  ON explanation_jobs (episode_id, episode_revision) WHERE run_id IS NULL;
CREATE UNIQUE INDEX uq_run_explanation_job
  ON explanation_jobs (episode_id, episode_revision, run_id) WHERE run_id IS NOT NULL;
```

**The constant generated column is a real mechanism, not a trick.** `GENERATED ALWAYS AS ('system'::text)
STORED` is immutable, so PostgreSQL accepts it, and the composite key
`(system_budget_ref, system_scope) → budget_ledger (budget_ref, scope)` then cannot resolve unless the
named ledger *is* a system ledger. Verified: a job naming the account ledger `acc1` in its system slot is
**refused** on that key, with `Key (system_budget_ref, system_scope)=(acc1, system) is not present`; the
correct `('sys', 'accS')` pairing is **accepted**. Without this the two slots are interchangeable text and
an account cap could be mistaken for the system cap.

### 4.2 `deferred` is operational; `unresolved` is a result

FR-16 is explicit:

> FR-16 — For each qualifying discrepancy, the system shall invoke the multi-agent explanation pipeline
> and retain either (a) evidence-backed attribution to information-driven, liquidity-driven, or
> stale-pricing with confidence and source-linked evidence; (b) **unresolved attribution** when evidence
> is insufficient or contradictory; or (c) an explicit **pending/deferred/failed operational state** when
> generation cannot complete. **Unresolved is not a fourth causal category.**

And VAL-05:

> VAL-05 — … If provider failure leaves evidence below that threshold, EDGEWISE shall retain an
> operational pending/failed state for bounded retry **rather than infer a category**. If the pipeline
> completes but evidence cannot support a causal category, it shall record unresolved attribution.

These are two different axes, and the schema keeps them apart:

| Axis | Where | Values |
| --- | --- | --- |
| **Operational state** | `explanation_jobs.state` | `queued`, `running`, `done`, `failed`, `deferred` |
| **Result** | `explanations.classification` | `information_driven`, `liquidity_driven`, `stale_pricing`, `unresolved` |

```sql
CREATE TABLE explanations (
  job_id               bigint PRIMARY KEY,
  is_done              boolean NOT NULL CHECK (is_done),
  attempt_no           int    NOT NULL,
  is_ok                boolean NOT NULL CHECK (is_ok),
  classification       text NOT NULL CHECK (classification IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved')),
  confidence           numeric(5,4) CHECK (confidence IS NULL
                                           OR (confidence >= 0 AND confidence <= 1)),
  narrative            text NOT NULL CHECK (btrim(narrative) <> ''),
  evidence_snapshot_id bigint NOT NULL,
  citation_count       int NOT NULL CHECK (citation_count >= 0),
  committed_at         timestamptz NOT NULL,
  FOREIGN KEY (job_id, is_done) REFERENCES explanation_jobs (id, is_done) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, is_ok)
    REFERENCES explanation_attempt_results (job_id, attempt_no, is_ok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  UNIQUE (job_id, evidence_snapshot_id),
  CONSTRAINT explanations_unresolved_has_no_confidence
    CHECK ((classification = 'unresolved') = (confidence IS NULL)),
  CONSTRAINT explanations_supported_cites_evidence
    CHECK ((classification = 'unresolved') OR citation_count >= 1)
);
```

**Revision 2.11 corrects this table.** Through 2.10 the block above lacked `attempt_no` and `is_ok`,
although §4.3 and paths `155` rely on `(job_id, attempt_no, is_ok) → explanation_attempt_results` — the
key-resolution gate (§15, item 12) could not have passed against it. The two columns and the key are now
declared, and the CHECKs carry names so a refusal test can assert which one fired.

### 4.2a The citations, which revision 2.4 validated and never stored

The contract promises `attribution.evidence[]` and §4.6's validator checks every cited id against the
bound snapshot — and then **nothing persisted them**. `explanations` held a snapshot id and no
citations, so a later reader could see *which snapshot* supported an explanation but never *which
sources*. An audit trail that stops one level short of the evidence is not an audit trail.

```sql
CREATE TABLE explanation_evidence (
  job_id               bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  evidence_item_id     bigint NOT NULL,
  available_at         timestamptz NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  cited_ordinal        int NOT NULL CHECK (cited_ordinal >= 1),
  quoted_span          text,
  PRIMARY KEY (job_id, evidence_item_id),      -- an item is cited at most once
  UNIQUE (job_id, cited_ordinal),              -- and the order the model gave is preserved
  -- the citation belongs to a COMMITTED explanation and to THAT explanation's snapshot
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanations (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  -- the cited item must be IN that snapshot
  FOREIGN KEY (evidence_snapshot_id, evidence_item_id)
    REFERENCES evidence_snapshot_items (snapshot_id, evidence_item_id) ON DELETE RESTRICT,
  -- the item's availability is ITS OWN, not a claim the citation makes
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  -- and the cutoff is the JOB's
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  -- BR-07, restated at the citation: nothing later than the cutoff may be cited
  CHECK (available_at <= cutoff_at)
);
```

Append-only by trigger. **Four keys, each closing a different lie**: a citation cannot name an
explanation that does not exist, cannot name a snapshot other than that explanation's, cannot name an item
absent from that snapshot, and cannot misstate when the item became available. The `CHECK` then makes
BR-07 hold at the citation as well as at the snapshot.

The declared count is reconciled **at commit**, because the rows are inserted after the explanation —
and it is reconciled from **both sides**, because a trigger on `explanations` alone only guards the
commit that creates it. Revision 2.5 had exactly that gap: after that transaction, a further valid
citation row could be inserted and the count would be silently wrong.

```sql
CREATE FUNCTION reconcile_citations() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE jid bigint; declared int; n int; lo int; hi int;
BEGIN
  IF TG_OP = 'DELETE' THEN jid := OLD.job_id; ELSE jid := NEW.job_id; END IF;
  SELECT citation_count INTO declared FROM explanations WHERE job_id = jid;
  IF declared IS NULL THEN
    RAISE EXCEPTION 'citations exist for job % with no committed explanation', jid
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  SELECT count(*), coalesce(min(cited_ordinal),0), coalesce(max(cited_ordinal),0)
    INTO n, lo, hi FROM explanation_evidence WHERE job_id = jid;
  IF n <> declared THEN
    RAISE EXCEPTION 'explanation % declares % citations but % rows exist', jid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  -- CONTIGUITY. `cited_ordinal >= 1` with uniqueness permits {1, 3} at a count of 2, so the
  -- ordinals must be exactly 1..n, not merely distinct positive numbers.
  IF n > 0 AND (lo <> 1 OR hi <> n) THEN
    RAISE EXCEPTION 'explanation % citation ordinals are not 1..% (min %, max %)', jid, n, lo, hi
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;

CREATE CONSTRAINT TRIGGER trg_reconcile_on_explanation AFTER INSERT ON explanations
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();
-- and on the citation side, which is what closes the post-commit hole. UPDATE and DELETE are
-- already refused by the append-only trigger; they are listed defensively so that removing that
-- trigger could not silently remove the reconciliation too.
CREATE CONSTRAINT TRIGGER trg_reconcile_on_citation
  AFTER INSERT OR UPDATE OR DELETE ON explanation_evidence
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();
```

So an explanation declaring two citations with one row written **fails the transaction**, and a later
extra citation **fails its own transaction** rather than a subsequent audit.

**`commit_explanation()` is the only writer.** The reconciliation is a safety net, not the boundary: the
boundary is privilege. `INSERT`, `UPDATE` and `DELETE` on `explanations` and `explanation_evidence` are
revoked from both application roles, which hold `SELECT` only, and the definer procedure writes the
explanation and its citations in one transaction:

```sql
REVOKE INSERT, UPDATE, DELETE ON explanations, explanation_evidence,
  explanation_job_evidence, explanation_jobs FROM edgewise_app, edgewise_worker;
GRANT EXECUTE ON FUNCTION commit_explanation(...) TO edgewise_worker;
```

Verified as a non-superuser application role: a direct `INSERT` into `explanations` is **refused**
(`permission denied for table explanations`), a direct `INSERT` into `explanation_evidence` is
**refused**, a direct `UPDATE` of a citation is **refused**, and `SELECT` still returns the ordered
citations.

**The API reads evidence from this relation**, not from the model's output: `cited_ordinal`, the item's
`source_id`, `source_ref` and `available_at`, joined from `evidence_items`. Criterion **A-33**, and the
reason OUT-02's evidence panel can be trusted.

Verified: an explanation committed with two **contiguous** citations in one transaction is **accepted**,
with the declared count matching the rows; a citation naming a snapshot that is **not** that
explanation's is **refused** on `(job_id, evidence_snapshot_id)`; a citation for a job with **no
committed explanation** is **refused** on the same key; a citation of an item **not in** the bound
snapshot is **refused**; an item whose `available_at` is after the cutoff cannot even enter a snapshot, so
it cannot be cited; the citation rows **refuse UPDATE and DELETE** with the count intact; a declared count
of 2 against 1 written row is **refused at COMMIT**; **a later extra citation is refused by the
citation-side trigger** (`explanation 1 declares 2 citations but 3 rows exist`) with the stored count
unchanged at 2; **non-contiguous ordinals `{1,3}` at a count of 2 are refused** (`citation ordinals are
not 1..2 (min 1, max 3)`) while contiguous `{1,2}` is **accepted**; a **supported** classification with
`citation_count = 0` is **refused** by the VAL-05 CHECK; and the reader query returns the ordered
citations with their sources.

### 4.1a The job lifecycle is a transition matrix, not an enum

Revision 2.4 constrained the *set* of states and nothing about movement between them, so `done → queued`,
`failed → running` and an unbounded retry loop were all legal, and `done` could be set with no successful
attempt and no explanation. An enum is a vocabulary; a lifecycle is a relation.

```sql
CREATE TABLE explanation_job_transitions (
  from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state)
);
INSERT INTO explanation_job_transitions VALUES
  ('queued','running'), ('queued','deferred'),
  ('running','done'), ('running','failed'), ('running','deferred'),
  ('running','queued');          -- the bounded retry, and the ONLY way back

-- The matrix is POLICY, so it is migration-owned and append-only. A writable data table is not a
-- policy boundary: anything that can INSERT a row into it can legalise `done -> queued`.
CREATE TRIGGER trg_matrix_frozen BEFORE INSERT OR UPDATE OR DELETE
  ON explanation_job_transitions FOR EACH ROW EXECUTE FUNCTION forbid_change();
REVOKE INSERT, UPDATE, DELETE ON explanation_job_transitions
  FROM edgewise_app, edgewise_worker;
```

The trigger is installed **after** the seed rows, so the migration writes the matrix and nothing else
ever does — not the application, not the worker, and not a later migration without explicitly dropping
the trigger, which is a reviewable act. Verified: `INSERT`, `UPDATE` and `DELETE` on the matrix are **all
three refused** and the six rows are intact.

The matrix is **data**, so the meta-test can read it and the worker cannot disagree with it. Three rules
the trigger adds on top:

```sql
CREATE FUNCTION explanation_job_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE has_ok boolean; is_retry boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'queued' OR NEW.retry_count <> 0 THEN
      RAISE EXCEPTION 'a job is created queued with retry_count 0 (got %, %)',
        NEW.state, NEW.retry_count USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal THEN
      RAISE EXCEPTION 'terminal job % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'job % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  is_retry := (OLD.state = 'running' AND NEW.state = 'queued');
  -- retry_count changes ONLY on running -> queued, and ONLY by exactly one: a worker must not
  -- reset it on running -> failed, or the bound would never bite.
  IF NEW.retry_count <> OLD.retry_count THEN
    IF NOT is_retry THEN
      RAISE EXCEPTION 'retry_count may change only on running -> queued (attempted % -> %)',
        OLD.state, NEW.state USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.retry_count <> OLD.retry_count + 1 THEN
      RAISE EXCEPTION 'retry_count must increase by exactly one'
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  ELSIF is_retry THEN
    RAISE EXCEPTION 'a retry must increment retry_count'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT EXISTS (SELECT 1 FROM explanation_job_transitions
                    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
      RAISE EXCEPTION 'illegal job transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state = 'done' THEN
      SELECT EXISTS (SELECT 1 FROM explanation_attempt_results
                      WHERE job_id = NEW.id AND is_ok) INTO has_ok;
      IF NOT has_ok THEN
        RAISE EXCEPTION 'job % cannot be done without an ok attempt result', NEW.id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
```

**`done` requires both a validated attempt and a committed explanation**, and the two cannot be one
check, because `explanations` foreign-keys to `(id, is_done)` — the explanation cannot exist until the job
is `done`. So the BEFORE trigger requires the `ok` result, and a **deferred** constraint trigger requires
the explanation at commit:

```sql
CREATE FUNCTION done_job_has_explanation() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF NEW.state = 'done'
     AND NOT EXISTS (SELECT 1 FROM explanations WHERE job_id = NEW.id) THEN
    RAISE EXCEPTION 'job % is done with no committed explanation', NEW.id
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;

CREATE CONSTRAINT TRIGGER trg_done_has_explanation AFTER UPDATE ON explanation_jobs
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION done_job_has_explanation();
```

`commit_explanation()` therefore does all three in one transaction: transition to `done`, insert the
explanation, insert the citations. A job that reaches `done` without one **fails the transaction**.

`failed` and `deferred` are terminal by the same `is_terminal` freeze, and `queued → done` is simply
absent from the matrix.

Verified: `running → done` with no `ok` result is **refused** (`job 3 cannot be done without an ok
attempt result`); the retry `running → queued` with the counter incremented by one is **accepted**; a
retry that does **not** increment is **refused**; a retry that **jumps by more than one** is **refused**
(`retry_count must increase by exactly one`); changing `retry_count` on a **non-retry transition** is
**refused** (`may change only on running -> queued (attempted queued -> running)`); changing it with **no
transition at all** is **refused** (`attempted queued -> queued`); the **fourth** retry is **refused** by
the `retry_count <= 3` CHECK; a terminal job **refuses UPDATE and DELETE**; the matrix **refuses INSERT,
UPDATE and DELETE**; and the full transition-plus-explanation-plus-citations commit is **accepted**.

`explanation_jobs` is registered in the state-machine meta-test, which reads the matrix — criterion
**D-5**, and the omission test from Wave 3 is what proves the registration is real.

The composite FK on `is_done` is the Wave 1 `is_ok` pattern, and it is **legitimate here because `done`
is terminal** — a job never leaves it, now structurally rather than by convention. Verified: an explanation for a `queued` job is refused, and an
explanation for a `deferred` job is refused, so **a budget stop can never be recorded as `unresolved`**.
That is the structural version of FR-16's "unresolved is not a fourth category".

### 4.3 An attempt is two rows: initiation, then at most one result

**Revision 2.0's single `explanation_attempts` table could not represent an attempt.** It was append-only
— no UPDATE — and yet `outcome`, `reserved_cents` and `cost_cents` were all `NOT NULL`. None of those is
known when a provider request *starts*. So the row could only be inserted after the call returned, which
means a worker that dies mid-call leaves **no durable record that a call was ever made** and no
reservation to reclaim. Append-only and "fill in the outcome later" are contradictory; revision 2.0
asserted both.

The raw layer already solved this in Wave 1 by splitting request from response, and the same split applies
here:

**The price must be a recorded row, not a constant in code.** B20 removed the Anthropic per-MTok
pricing, and revision 2.1 then had no way to turn Groq's returned token usage into `cost_cents` — a
settlement amount with no derivation. Prices are therefore an **append-only price book**, and an attempt
names the entry it priced with:

```sql
CREATE TABLE llm_prices (
  price_ref  text PRIMARY KEY CHECK (btrim(price_ref) <> ''),
  provider   text NOT NULL, model_id text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL CHECK (input_cents_per_mtok  >= 0),
  output_cents_per_mtok numeric(12,4) NOT NULL CHECK (output_cents_per_mtok >= 0),
  recorded_at timestamptz NOT NULL,
  source      text NOT NULL CHECK (btrim(source) <> ''),   -- where the figure came from
  -- the key an attempt resolves against: the price_ref ALONE does not pin the provider or the
  -- model, so an attempt could name groq/gpt-oss-120b while pricing from another vendor's row
  UNIQUE (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
);
```

Append-only by trigger. A price change is a **new `price_ref`**, never an edit, so every historical
attempt keeps the figures it was actually priced with — REP-03's "corrections shall create a new version"
applied to cost.

**And the input count must be the count of the packet actually sent.** A client-supplied
`input_tokens_estimate` is not evidence of anything: understate it and the bound is too low, and the
settlement fails after the call — the very failure the bound exists to prevent. The count is therefore
computed from the **final canonical packet** immediately before reserving, and stored **with that
packet's digest** as a row of its own:

**A digest proves bytes only while the bytes still exist.** Revision 2.6 stored `packet_sha256`,
`token_count` and `canonical_bytes` but **not the packet**, and `prompt_ref`, `schema_ref` and
`model_ref` cannot reconstruct the exact request indefinitely — a prompt template is a version label, not
the rendered bytes, and the evidence packet's serialisation can change between releases. So the canonical
request is **retained**, content-addressed:

```sql
CREATE TABLE explanation_request_packets (
  packet_sha256   bytea PRIMARY KEY CHECK (octet_length(packet_sha256) = 32),
  -- the reference into the immutable artifact store. It is GENERATED from the digest, so the
  -- reference and the digest cannot disagree: the reference IS the digest, in the same
  -- `sha256:<hex>` form Wave 2 uses for `evidence_items.payload_ref`.
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(packet_sha256,'hex')) STORED,
  canonical_bytes int   NOT NULL CHECK (canonical_bytes > 0),
  tokenizer_ref   text  NOT NULL CHECK (btrim(tokenizer_ref) <> ''),
  token_count     int   NOT NULL CHECK (token_count >= 0),
  prompt_ref      text  NOT NULL CHECK (btrim(prompt_ref) <> ''),
  schema_ref      text  NOT NULL CHECK (btrim(schema_ref) <> ''),
  model_ref       text  NOT NULL CHECK (btrim(model_ref)  <> ''),
  counted_at      timestamptz NOT NULL,
  -- the key an attempt resolves against
  UNIQUE (packet_sha256, tokenizer_ref, token_count),
  -- the token count is bound to the RETAINED bytes, not to a length someone asserted
  UNIQUE (packet_sha256, canonical_bytes),
  -- one stored object per packet
  UNIQUE (payload_ref)
);
```

**The artifact store is append-only and content-addressed**: an object is written once under
`sha256:<hex>` of its own bytes and never overwritten. `canonical_bytes > 0` means a row cannot claim a
retained packet of nothing. Because `payload_ref` is generated, a row cannot point at an object whose
name is not its own digest — the two can never drift.

**Two claims earlier revisions made here were too strong, and are corrected in §8.2.** The store is
**outside PostgreSQL**, so no foreign key can reach it: a composite key proves the *metadata row* exists,
not that the blob does. "Never deleted while any row references it" is a property of
`sweep_orphans()`'s reference inventory, not of the schema — and that inventory is incomplete today.

The record's gate (§15, item 11) **re-reads the retained bytes and re-hashes them**, so the agreement is
demonstrated rather than assumed.

Verified with real bytes: a 69-byte canonical packet stored and digested gives
`payload_ref = sha256:bad121d8…5253d`, which **equals** `'sha256:' || encode(sha256(bytes),'hex')`;
re-hashing the retained bytes **reproduces the primary key** and the stored length **matches**
`octet_length`; writing `payload_ref` directly is **refused** (`can only be updated to DEFAULT`); and a
packet declaring `canonical_bytes = 0` is **refused**.

Append-only. The attempt then resolves `(packet_sha256, tokenizer_ref, input_tokens_counted)` against
that key, so **a small count cannot be paired with a large packet** — the pair must already exist, and it
is written by the one canonicalise-and-count path. The same foreign key is what makes the *metadata* mandatory:
an attempt cannot reference a packet with **no `explanation_request_packets` row**, because that row is
what it must resolve. Verified: an attempt citing an unregistered digest is **refused**.

**That is a weaker guarantee than it reads, and §8.2 states the rest.** The blob lives outside the
database; its existence rests on the write-before-reference ordering at the call site and on the orphan
sweep knowing about this table. Neither is a constraint, and both are now specified and tested.

**Be precise about what this proves and what it does not.** The *agreement* between a packet's bytes and
its recorded count is a foreign key, enforced by the database. The *correctness* of the count is a
property of one function and is unit-tested, not constrained — no trigger can tokenize. Splitting it this
way means a caller cannot lie about the count of a packet, and a tokenizer bug is a single, testable
place rather than a value anyone may supply.

```sql
-- what is known when the request is ISSUED
CREATE TABLE explanation_attempts (
  job_id        bigint NOT NULL REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  attempt_no    int    NOT NULL CHECK (attempt_no >= 1),
  stage         text   NOT NULL,
  started_at    timestamptz NOT NULL,
  provider      text NOT NULL, model_id text NOT NULL, deployment_id text,
  schema_ref    text NOT NULL, prompt_ref text NOT NULL,
  request_sha256 bytea NOT NULL CHECK (octet_length(request_sha256) = 32),
  -- the price entry, with its RATES FROZEN ONTO THIS ROW so the bound is checkable here
  price_ref     text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  -- the exact packet, its tokenizer, and ITS count -- not an estimate
  packet_sha256 bytea NOT NULL,
  tokenizer_ref text  NOT NULL,
  input_tokens_counted int NOT NULL CHECK (input_tokens_counted >= 0),
  -- a configured conservative margin over the counted input (EDGEWISE_LLM_INPUT_MARGIN_TOKENS)
  input_margin_tokens  int NOT NULL CHECK (input_margin_tokens >= 0),
  max_tokens    int NOT NULL CHECK (max_tokens > 0),
  -- the conservative UPPER BOUND reserved against the ledger, not a guess at the likely cost
  reserved_cents numeric(12,4) NOT NULL CHECK (reserved_cents > 0),
  PRIMARY KEY (job_id, attempt_no),
  -- the key the reservation uses to prove it reserved this attempt's amount
  UNIQUE (job_id, attempt_no, reserved_cents),
  UNIQUE (job_id, attempt_no, price_ref),
  -- the keys the result uses to prove it priced and capped identically, and the four-column
  -- key the result's (max_tokens, reserved_cents) pair resolves against -- both columns are
  -- needed on the result because `exceeds_bound` is computed from `reserved_cents` there
  UNIQUE (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok),
  UNIQUE (job_id, attempt_no, max_tokens),
  UNIQUE (job_id, attempt_no, max_tokens, reserved_cents),
  -- the price row must match the provider AND model this attempt says it called
  FOREIGN KEY (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES llm_prices (price_ref, provider, model_id,
                           input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  -- and the input count must be THE count of THIS packet under THIS tokenizer
  FOREIGN KEY (packet_sha256, tokenizer_ref, input_tokens_counted)
    REFERENCES explanation_request_packets (packet_sha256, tokenizer_ref, token_count)
      ON DELETE RESTRICT,
  -- and the packet must be the one BOUND to this job (5.2a), not merely a valid one
  FOREIGN KEY (job_id, packet_sha256)
    REFERENCES explanation_job_evidence (job_id, packet_sha256) ON DELETE RESTRICT,
  -- THE BOUND IS A CONSTRAINT, not a formula in prose. Revision 2.2 explained the arithmetic
  -- and enforced none of it, so a caller could insert a too-small reservation and the
  -- post-call settlement would fail -- exactly the condition 2.2 claimed to have eliminated.
  CHECK (reserved_cents = round(
      ((input_tokens_counted + input_margin_tokens) * input_cents_per_mtok
     +  max_tokens                                  * output_cents_per_mtok) / 1000000, 4))
);
```

**And the provider's response must be retained too.** Revision 2.6 kept the parsed figures and threw the
response away, which loses auditability exactly where it matters most: a malformed body, a schema-invalid
payload or a provider error is the thing an analyst needs to read, and the parsed columns cannot
reconstruct it. The response is stored byte-for-byte **before parsing or settlement**:

```sql
CREATE TABLE llm_response_artifacts (
  response_sha256 bytea PRIMARY KEY CHECK (octet_length(response_sha256) = 32),
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(response_sha256,'hex')) STORED,
  byte_length     int NOT NULL CHECK (byte_length >= 0),
  http_status     int CHECK (http_status BETWEEN 100 AND 599),
  received_at     timestamptz NOT NULL,
  UNIQUE (payload_ref)
);
```

Append-only, in the same content-addressed store as the request packet. `byte_length >= 0` rather than
`> 0`, because an empty body is a real and interesting response.

**The ordering is the point.** `settle_attempt` (§4.4) writes the artifact to the store and inserts this
row **first**, then parses, then inserts the result that references it. A body that fails to parse is
therefore already retained when the parse fails — which is precisely the case revision 2.6 could not
inspect. Criterion **A-41**.

```sql
-- ZERO-OR-ONE terminal row, written when the call settles
CREATE TABLE explanation_attempt_results (
  job_id       bigint NOT NULL,
  attempt_no   int    NOT NULL,
  finished_at  timestamptz NOT NULL,
  latency_ms   int CHECK (latency_ms >= 0),
  outcome      text NOT NULL CHECK (outcome IN
                 ('ok','invalid_output','schema_violation','citation_invalid',
                  'provider_error','timeout','budget_exhausted',
                  -- the provider's own reported cost exceeded the reservation
                  'over_bound')),
  -- the retained response, byte for byte. NULL only where no response existed.
  response_sha256 bytea REFERENCES llm_response_artifacts(response_sha256) ON DELETE RESTRICT,
  is_ok        boolean GENERATED ALWAYS AS (outcome = 'ok') STORED,
  stop_reason  text,
  input_tokens     int CHECK (input_tokens     >= 0),
  -- output_tokens is the provider's TOTAL BILLABLE COMPLETION TOKENS. Where Groq bills
  -- reasoning tokens as completion tokens, they are INCLUDED here. Otherwise the figure is not
  -- what the bound bounds, and max_tokens does not cap the cost.
  output_tokens    int CHECK (output_tokens    >= 0),
  -- reasoning_tokens is INFORMATIONAL and a SUBSET of output_tokens, never an addition to it
  reasoning_tokens int CHECK (reasoning_tokens >= 0),
  -- the rates actually applied, carried so the cost is checkable in the row
  price_ref    text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  max_tokens   int NOT NULL,
  reserved_cents numeric(12,4) NOT NULL,
  -- THE PROVIDER'S OWN FIGURE, derived from its reported usage and the frozen rates. It is
  -- immutable, it is never capped, and it is never relabelled. NULL means the provider reported
  -- no usage at all.
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  -- did the provider's own figure exceed what was reserved?
  exceeds_bound boolean GENERATED ALWAYS AS
    (coalesce(provider_reported_cents > reserved_cents, false)) STORED,
  PRIMARY KEY (job_id, attempt_no),
  UNIQUE (job_id, attempt_no, is_ok),
  UNIQUE (job_id, attempt_no, provider_reported_cents),
  FOREIGN KEY (job_id, attempt_no)
    REFERENCES explanation_attempts (job_id, attempt_no) ON DELETE RESTRICT,
  -- the result must price with the SAME entry AND the SAME rates the reservation used, and
  -- must carry the same max_tokens the bound was computed from
  FOREIGN KEY (job_id, attempt_no, price_ref)
    REFERENCES explanation_attempts (job_id, attempt_no, price_ref) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES explanation_attempts (job_id, attempt_no,
                                     input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, max_tokens, reserved_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, max_tokens, reserved_cents)
      ON DELETE RESTRICT,
  CHECK ((input_tokens IS NULL) = (output_tokens IS NULL)),
  CHECK ((input_tokens IS NULL) = (provider_reported_cents IS NULL)),
  CHECK (reasoning_tokens IS NULL OR output_tokens IS NULL
         OR reasoning_tokens <= output_tokens),
  -- An over-bound response is CLASSIFIED, not rejected. Revision 2.3 had
  -- CHECK (output_tokens <= max_tokens), which refused the insert AFTER the paid call and so
  -- destroyed the only record of the anomaly it was meant to catch -- the same post-call
  -- failure mode this record had already corrected once, reintroduced one column over.
  CHECK (exceeds_bound = (outcome = 'over_bound')),
  -- cost is DERIVED, declaratively. No usage reported means no computed cost, and that attempt's
  -- reservation is reclaimed in full rather than settled at zero (4.4).
  CHECK (provider_reported_cents IS NULL OR provider_reported_cents = round(
                (input_tokens  * input_cents_per_mtok
               + output_tokens * output_cents_per_mtok) / 1000000, 4)),
  -- An `ok` result MUST carry auditable usage. Without this, a result with no tokens and no cost
  -- still has is_ok = true, so it could support a committed explanation with no settlement basis
  -- and nothing to audit. `over_bound` necessarily has usage, because `exceeds_bound` is computed
  -- from a non-null provider figure.
  CHECK (outcome <> 'ok' OR (input_tokens IS NOT NULL AND output_tokens IS NOT NULL
                             AND provider_reported_cents IS NOT NULL)),
  -- ANY outcome reached by READING A BODY must retain that body. These five are exactly the
  -- outcomes a parser or validator produces, so each had a response in hand.
  CHECK (outcome NOT IN ('ok','invalid_output','schema_violation','citation_invalid','over_bound')
         OR response_sha256 IS NOT NULL),
  -- reported usage implies a response was received, whatever the outcome
  CHECK (input_tokens IS NULL OR response_sha256 IS NOT NULL),
  -- a TIMEOUT is the absence of a complete response, so there is nothing to retain and a row
  -- claiming an artifact is describing something that did not happen
  CHECK (outcome <> 'timeout' OR response_sha256 IS NULL)
);
```

`provider_error` is deliberately permitted **either way**: a connect failure has no body, an HTTP 500 has
one, and both are real. `budget_exhausted` never reaches the provider, so it has none.

Verified with real bytes: an `ok` result with **no** retained response is **refused**, and with the
48-byte response retained it is **accepted**, joining to `payload_ref = sha256:7a198ecc…48d89`,
`byte_length = 48`, `http_status = 200`; a **schema-invalid** response with no artifact is **refused**
and **accepted** once its malformed body is retained, with the stored digest matching the bytes; a
**timeout** carrying an artifact is **refused** and without one **accepted**; usage reported with no
artifact is **refused**; and a **connect failure** with no response is **accepted**.

Verified: an `ok` result with null tokens and null cost is **refused**; the same result with usage
1800/900 and the derived `0.0945` is **accepted**.

**`over_bound` is an outcome, so no explanation can be committed from it.** `is_ok` is
`outcome = 'ok'`, and §4.2's `(job_id, attempt_no, is_ok)` foreign key already requires a committed
explanation to cite an `ok` result — so the classification does the blocking with no new mechanism.
`exceeds_bound` is compared against the **provider's own figure**, not against `output_tokens`, because an
over-run can come from the input side too.

Verified: a provider response of 2000 input and **9000 output against `max_tokens` 4096** is **accepted**
and stored, with `provider_reported_cents = 0.7050`, `reserved_cents = 0.3410` and `exceeds_bound = true`;
labelling that same response `ok` is **refused**; labelling a within-bound response `over_bound` is
**refused**; the honest within-bound row is **accepted**; an explanation on the over-bound attempt is
**refused** on `(job_id, attempt_no, is_ok)`; and an explanation on the sound attempt is **accepted**.

The schema no longer rejects the evidence of the failure it needs to diagnose. What it rejects is
*mislabelling* that evidence.

The bound CHECK is **exact, not a minimum**: a too-large reservation is refused as well as a too-small
one, so the figure on the row is always the figure the formula produces. Verified: with a 2000-token
packet, a 256-token margin, `max_tokens` 4096 and rates of 15 and 75, the bound is **0.3410** cents;
`0.0500` is **refused** by the CHECK, `9.9999` is **refused** by the same CHECK, an input count of 10
against that packet is **refused** on the packet key, `price_ref = 'other-pX'` under
`provider = 'groq'` is **refused** on the price key, rates of 1 and 1 under the Groq `price_ref` are
**refused** on the same key, an uncounted packet digest is **refused**, and the correct row is
**accepted**.

The two foreign keys and the CHECK together make the cost **arithmetic rather than assertion**: a
settlement figure cannot be written that the stored usage and the stored, immutable rates do not produce.

Verified: a result claiming rates of 1 and 1 under a `price_ref` whose rates are 15 and 75 is **refused**;
a result whose `provider_reported_cents` is `9.9999` against usage of 1800/900 at those rates is **refused** by the
derivation CHECK; `reasoning_tokens` of 1200 against `output_tokens` of 900 is **refused** by the subset
CHECK; and the honest row — usage 1800/900, reasoning 600, derived `0.0945` — is **accepted**.

**`output_tokens` above `max_tokens` is accepted and classified**, not refused — see §4.3's `over_bound`
rule. Revision 2.3 refused it; 2.4 removed the CHECK and **left four statements claiming the refusal**,
which 2.5 corrects here, at path `143`, in A-27 and in §13.

**The bound now actually bounds.** At the worst case it permits — input at `counted + margin`, output at
`max_tokens` — the derived cost is **0.3410**, exactly the reserved amount, so
`ledger_charge_cents <= amount_cents` (§4.4) holds at the boundary rather than by luck.

Both tables are append-only by trigger. `PRIMARY KEY (job_id, attempt_no)` on the result table is what
makes it zero-or-one: an attempt cannot acquire a second outcome, and an outcome cannot exist without its
attempt.

**An attempt with no result row is exactly the crashed-mid-call state**, and it is now a legal, queryable
state rather than an absence. That is what makes §4.4's reclamation possible: the reclaimable set is
`budget_reservations` with no settlement past `expires_at`, and the amount to release is on the
reservation row.

Verified: an attempt is **accepted at initiation** with no outcome, token counts or cost; a result for a
nonexistent attempt is **refused** on `(job_id, attempt_no)`; one result is **accepted**; a second for the
same attempt is **refused** on the primary key; and a query over the pair shows attempt 1 settled and
attempt 2 with `has_result = false` — the crash, recorded.

Every attempt still records **provider, model, deployment identifier, schema version, prompt version and
request digest** at initiation, and **input/output/reasoning tokens, stop reason, latency and actual cost**
at settlement. That is REP-03's "model/prompt/agent configuration" made per-attempt rather than per-run,
and it is what makes §4.4's ledger auditable rather than estimated.

`reasoning_tokens` is nullable because not every provider reports it; a null means *not supplied*, never
zero.

`explanations` therefore references the **successful result**, not merely the job: the composite key
`(job_id, attempt_no, is_ok)` with `is_ok` constrained true, in addition to the `(job_id, is_done)` key of
§4.2. `is_ok` is a legitimate composite-FK discriminator because a result row is terminal by construction
— it is written once, at settlement, and never updated.

### 4.4 The budget ledger — a transactional reservation, not a check

RES-01:

> RES-01 — Cost-incurring operations (in particular, historical backtests and LLM-backed explanation
> generation) shall be protected by server-side per-account and system-wide concurrency, rate, and budget
> limits.

**Revision 1.0 said "check `sum(cost_cents)` before each attempt". That races.** Two workers both read
the sum, both find room, and both proceed — and with a provider that may offer no hard cap (§3.1), the
application guard is the only control there is. A read-then-act check is not a guard.

**And revision 2.0 enforced only half of RES-01.** The requirement says *per-account **and**
system-wide*. Revision 2.0 had one ledger, and live jobs had no actor at all, so there was nothing to
apply a per-account limit to. Both halves are now structural: `explanation_jobs.requested_by` (§4.1), a
single **system analyst** for automated live explanations, and **two ledger rows reserved in one
transaction**.

The mechanism is a **ledger row per budget, incremented under its own row lock**, with the cap as a
CHECK on that row:

```sql
CREATE TABLE budget_ledger (
  budget_ref       text PRIMARY KEY CHECK (btrim(budget_ref) <> ''),
  scope            text NOT NULL CHECK (scope IN ('system','account')),
  account_id       bigint REFERENCES analysts(id) ON DELETE RESTRICT,
  cap_cents        numeric(12,4) NOT NULL CHECK (cap_cents >= 0),
  reserved_cents   numeric(12,4) NOT NULL DEFAULT 0 CHECK (reserved_cents >= 0),
  spent_cents      numeric(12,4) NOT NULL DEFAULT 0 CHECK (spent_cents >= 0),
  -- the POLICY: how many calls a day this budget allows. The USAGE lives in its own
  -- per-day relation below, because a mutable counter has no safe reset.
  daily_calls_cap  int NOT NULL CHECK (daily_calls_cap >= 0),
  -- an unreconciled accounting fault blocks every new reservation on this budget
  fault_state      text NOT NULL DEFAULT 'none' CHECK (fault_state IN
                     ('none','capped_underrecorded','reconciling')),
  updated_at       timestamptz NOT NULL,
  -- the key 4.1's slots resolve against
  UNIQUE (budget_ref, scope),
  CHECK ((scope = 'account') = (account_id IS NOT NULL)),
  -- the cap is a CONSTRAINT, not a comparison the caller performs
  CHECK (reserved_cents + spent_cents <= cap_cents)
);
-- exactly ONE system ledger, and at most one account ledger per analyst
CREATE UNIQUE INDEX uq_system_budget  ON budget_ledger (scope)      WHERE scope = 'system';
CREATE UNIQUE INDEX uq_account_budget ON budget_ledger (account_id) WHERE scope = 'account';
```

Verified: a second `system` ledger row is **refused** on `uq_system_budget`.

#### The daily allowance is a row per day, not a counter with a reset

Revision 2.1 carried `daily_calls_used` and `daily_window` on the ledger and **never said how the day
rolls over**. Every version of that is wrong. Comparing `daily_window` to today and resetting is
read-then-act: two workers both see a stale window, both reset, and the day's allowance is granted twice.
Not resetting blocks every call after the first day, permanently. And either way the previous day's usage
is destroyed, so there is nothing to audit.

A date-keyed relation has no rollover at all, because there is nothing to reset:

```sql
CREATE TABLE budget_daily_usage (
  budget_ref text NOT NULL REFERENCES budget_ledger(budget_ref) ON DELETE RESTRICT,
  utc_date   date NOT NULL,
  -- the cap COPIED from the ledger when the row is created, under the ledger's row lock
  calls_cap  int NOT NULL CHECK (calls_cap >= 0),
  calls_used int NOT NULL DEFAULT 0 CHECK (calls_used >= 0),
  created_at timestamptz NOT NULL,
  PRIMARY KEY (budget_ref, utc_date),
  CHECK (calls_used <= calls_cap)
);
```

`utc_date` is UTC so the boundary does not move with a deployment's time zone. The row is reached by
**create-then-lock**, the pattern Wave 2 established for detector checkpoints — `INSERT … SELECT
daily_calls_cap FROM budget_ledger … ON CONFLICT DO NOTHING`, then `UPDATE … SET calls_used =
calls_used + 1`, whose row lock serialises concurrent workers and whose CHECK refuses the call past the
cap. A new day is a **new row**, not a mutation.

`calls_cap` is copied rather than carried by a foreign key to `budget_ledger (budget_ref,
daily_calls_cap)` deliberately: a legitimate cap change would orphan every historical day's row. The copy
is taken under the ledger's row lock in the same statement, so it is atomic, and a past day keeps the
allowance it actually had.

Verified: two `ON CONFLICT DO NOTHING` inserts converge on **one** row; the 26th call against a cap of 25
is **refused** by the row's CHECK with `calls_used` left at 25; and the next date is a **separate row**
starting at 1 — two days of auditable history, no reset executed.

#### A reservation is a row, not a number

`reserved_cents` is a **total**, and revision 2.0 said unsettled reservations are reclaimed after the
attempt timeout. A total cannot support that: it carries no amount, no owner, no expiry and no attempt, so
nothing can decide **what** to release. The reservation needs its own identity, and its settlement needs to
be a separate, once-only row for the same reason an attempt's outcome does:

```sql
CREATE TABLE budget_reservations (
  id         bigserial PRIMARY KEY,
  job_id     bigint NOT NULL,
  attempt_no int    NOT NULL,
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope  text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope text GENERATED ALWAYS AS ('account'::text) STORED,
  -- the conservative upper bound from the attempt, never an expected value
  amount_cents numeric(12,4) NOT NULL CHECK (amount_cents > 0),
  reserved_at  timestamptz NOT NULL,
  expires_at   timestamptz NOT NULL,
  UNIQUE (job_id, attempt_no),      -- one reservation per attempt
  UNIQUE (id, amount_cents),        -- the key the settlement resolves against
  -- the reservation's amount IS the attempt's reserved estimate: one key, not two numbers
  FOREIGN KEY (job_id, attempt_no, amount_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, reserved_cents) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CHECK (expires_at > reserved_at)
);
```

**Two different numbers must not share one column.** Revision 2.3 had a single `actual_cents` and set it
to the *reservation* in the `capped` case — so the column named "actual" was knowingly not the actual, at
precisely the moment the record most needs to be truthful. The provider's figure and the ledger's charge
are separate facts and get separate columns:

```sql
CREATE TABLE budget_reservation_settlements (
  reservation_id bigint PRIMARY KEY,          -- ZERO-OR-ONE, like the attempt result
  amount_cents   numeric(12,4) NOT NULL,
  job_id         bigint NOT NULL,
  attempt_no     int    NOT NULL,
  disposition    text NOT NULL CHECK (disposition IN ('settled','reclaimed','capped')),
  -- THE PROVIDER'S FIGURE, carried from the result by key. Never capped, never relabelled,
  -- never overwritten. NULL only when the provider reported no usage at all.
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  -- WHAT MOVED THE LEDGER. Equal to the provider's figure except in the capped case.
  ledger_charge_cents     numeric(12,4) NOT NULL CHECK (ledger_charge_cents >= 0),
  note       text,
  settled_at timestamptz NOT NULL,
  FOREIGN KEY (reservation_id, amount_cents)
    REFERENCES budget_reservations (id, amount_cents) ON DELETE RESTRICT,
  -- the provider's figure here must BE the one on the attempt's result: one key, not two numbers
  FOREIGN KEY (job_id, attempt_no, provider_reported_cents)
    REFERENCES explanation_attempt_results (job_id, attempt_no, provider_reported_cents)
      ON DELETE RESTRICT,
  -- THE INVARIANT, now stated on the charge rather than on the actual: the ledger is never
  -- charged more than was reserved, which is what makes the post-call update incapable of
  -- failing. Revision 2.1 allowed it to be exceeded, so a real call could push
  -- spent + reserved past the cap AFTER the provider had billed.
  CHECK (ledger_charge_cents <= amount_cents),
  CHECK (CASE disposition
           -- the ordinary case: the ledger is charged exactly what the provider reported
           WHEN 'settled'   THEN provider_reported_cents IS NOT NULL
                             AND ledger_charge_cents = provider_reported_cents
           -- no response was seen, so the full reservation is charged: we cannot know whether
           -- the provider billed a call whose result never reached us, and a crash must never
           -- release budget it may have consumed
           WHEN 'reclaimed' THEN provider_reported_cents IS NULL
                             AND ledger_charge_cents = amount_cents
           -- the provider reported MORE than was reserved. The actual is preserved in full,
           -- the ledger is charged the reservation and no more, and the gap is explicit.
           WHEN 'capped'    THEN provider_reported_cents > amount_cents
                             AND ledger_charge_cents = amount_cents
                             AND note IS NOT NULL
         END)
);
```

**`capped` is a fault report, not a settlement mode.** `provider_reported_cents - ledger_charge_cents` is
the amount the local ledger knowingly understates, computable at any time rather than lost.

#### Settling is one procedure, because the window between the steps is real

Revision 2.4 listed the steps — insert the result, settle, raise `fault_state` — and said *"the
application sets"* the fault, which was wrong twice: no application role may write `budget_ledger` at
all (§7.1a), and a crash after recording `over_bound` but before raising the fault leaves a **blown
budget usable**. `settle_attempt` does the whole thing in one transaction:

```sql
CREATE FUNCTION settle_attempt(p_job bigint, p_attempt int, p_capability text,
                               p_outcome text, p_response_sha256 bytea, p_latency_ms int,
                               p_stop_reason text, p_in int, p_out int, p_reason int)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r record; a record; disp text; charge numeric(12,4); nte text; cost numeric(12,4);
        outc text := p_outcome;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  PERFORM 1 FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  SELECT * INTO r FROM budget_reservations
    WHERE job_id = p_job AND attempt_no = p_attempt FOR UPDATE;
  IF r IS NULL THEN
    RAISE EXCEPTION 'no reservation for %/%', p_job, p_attempt USING ERRCODE = 'no_data_found';
  END IF;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.system_budget_ref  FOR UPDATE;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.account_budget_ref FOR UPDATE;
  SELECT * INTO a FROM explanation_attempts WHERE job_id = p_job AND attempt_no = p_attempt;
  IF p_in IS NOT NULL AND p_out IS NOT NULL THEN
    cost := round((p_in * a.input_cents_per_mtok + p_out * a.output_cents_per_mtok) / 1000000, 4);
  END IF;
  -- the classification follows the figures, so a paid over-run is recorded, never refused
  IF cost IS NOT NULL AND cost > a.reserved_cents THEN outc := 'over_bound'; END IF;
  INSERT INTO explanation_attempt_results (job_id, attempt_no, finished_at, latency_ms, outcome,
    response_sha256, stop_reason, input_tokens, output_tokens, reasoning_tokens, price_ref,
    input_cents_per_mtok, output_cents_per_mtok, max_tokens, reserved_cents,
    provider_reported_cents)
  VALUES (p_job, p_attempt, now(), p_latency_ms, outc, p_response_sha256, p_stop_reason, p_in,
    p_out, p_reason, a.price_ref, a.input_cents_per_mtok, a.output_cents_per_mtok, a.max_tokens,
    a.reserved_cents, cost);
  IF    cost IS NULL           THEN disp := 'reclaimed'; charge := r.amount_cents;
  ELSIF cost > r.amount_cents  THEN disp := 'capped';    charge := r.amount_cents;
        nte := 'provider reported ' || cost || ' against ' || r.amount_cents;
  ELSE  disp := 'settled';     charge := cost;
  END IF;
  INSERT INTO budget_reservation_settlements (reservation_id, amount_cents, job_id, attempt_no,
    disposition, provider_reported_cents, ledger_charge_cents, note, settled_at)
  VALUES (r.id, r.amount_cents, p_job, p_attempt, disp, cost, charge, nte, now());
  UPDATE budget_ledger SET reserved_cents = reserved_cents - r.amount_cents,
                           spent_cents    = spent_cents    + charge, updated_at = now()
   WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  IF disp = 'capped' THEN
    UPDATE budget_ledger SET fault_state = 'capped_underrecorded'
     WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  END IF;
  RETURN disp;
END $fn$;
```

**Revision 2.11 makes three changes to the body, all in the direction of fewer post-call refusals.** The
cost is **derived inside the procedure** from the stored rates and the reported usage rather than passed
in, so a caller cannot submit a figure the derivation CHECK would refuse after the call; the outcome is
**classified from the figures** — a cost above the reservation is recorded `over_bound` whatever the
caller labelled it — so a paid over-run can never fail the insert that records it; and the job row is
locked first, which is MR-A's lock order (§17.11). The capability call is MR-A's fail-closed
`assert_capability` (§2.2, decision 3).

There is no window, because there is no intermediate commit. A crash before the commit leaves the
reservation unsettled, which §4.4's reclaimer already handles conservatively; a crash after it leaves the
fault raised. Nothing in between is reachable.

**And the fault guard had a locking defect that only the interleaving test found.** The first version read

```sql
SELECT ... FROM budget_ledger WHERE budget_ref IN (...) AND fault_state <> 'none' FOR SHARE
```

`FOR SHARE` locks **only the rows the query returns**, and that predicate returns none while the settling
transaction is still open — so nothing blocked, and a concurrent reservation **was accepted** with the
budget already blown. Verified, on two live connections. The rows must be locked **unconditionally** and
the state tested afterwards:

```sql
CREATE FUNCTION no_reservation_under_fault() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE bad text;
BEGIN
  PERFORM 1 FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
   ORDER BY budget_ref FOR SHARE;
  SELECT budget_ref || '=' || fault_state INTO bad FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
     AND fault_state <> 'none' ORDER BY budget_ref LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'budget ledger % has an unreconciled fault: no reservation may be made', bad
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_no_reservation_under_fault BEFORE INSERT ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION no_reservation_under_fault();
```

This is the §7.1a lesson in a second place: *under the lock* means the lock must actually cover the row,
and a filter in the locking query silently narrows what is covered.

**Verified on two live connections.** Worker A called `settle_attempt` for an over-bound attempt inside a
transaction held open for three seconds; worker B attempted a reservation one second in. A returned
`capped`, both ledgers moved to `spent 0.3410` and both to `capped_underrecorded`, and the provider's
`0.7050` was preserved. B **blocked on the ledger lock** and was then **refused** with `budget ledger
acc=capped_underrecorded has an unreconciled fault`, leaving **zero** reservations. Under the first,
predicated version of the guard the same test **accepted** B's reservation. Criterion **A-34**.

The guard **blocks every new reservation on that budget** until the price row or the tokenizer is
reconciled:

The guard is `no_reservation_under_fault()`, **declared once, above** — the version that locks both
ledger rows with no predicate, with its `BEFORE INSERT ON budget_reservations` trigger. Until revision
2.6 this section restated both, and restated the **defective predicated form** of the function, so a
reader working top to bottom through §4.4 would have implemented the version the interleaving test
disproved. Each is now declared in exactly one place.



**It is a trigger and not a composite foreign key, and a second probe is why.** The first version gave
`budget_reservations` constant generated columns `'none'` with keys to `budget_ledger (budget_ref,
fault_state)` — the same device as the `scope` slots. It was **refused**: raising the fault state failed
with `Key (budget_ref, fault_state)=(sys, none) is still referenced from table budget_reservations`, so
the state could never change once a reservation existed. That is **exactly** the mutable-lease-epoch
defect this record disproved in revision 2.0, reproduced by me in a new column. `fault_state` is
**mutable and non-terminal** — `none → capped_underrecorded → reconciling → none` — and a composite FK on
a non-terminal state is forbidden by this record's own mechanism rules. Mechanism class 3.

Verified: `capped` with the actual relabelled as the charge is **refused**; `capped` carrying the true
`0.7050` with a `0.3410` charge and a note is **accepted**; a charge **above** the reservation is
**refused**; `settled` with a charge below the provider's figure is **refused**; the honest settlement is
**accepted**. And on the fault state: raising it with reservations present **succeeds**; a reservation
against a `capped_underrecorded` ledger is **refused**; against a `reconciling` ledger **refused**; once
back to `none`, **accepted**; and a fault on the **account** ledger alone blocks while the system ledger
is clean. Criterion **A-27**, paths `150`–`153`.

#### The reservation is an upper bound, and that is what makes the ledger safe

```
amount_cents = round(((input_tokens_counted + input_margin_tokens) × input_cents_per_mtok
                    +  max_tokens                                  × output_cents_per_mtok) ÷ 10⁶, 4)
```

and it is the **CHECK on the attempt row** (§4.3), not a formula the caller is trusted to apply.

`max_tokens` is the configured ceiling (4096, §4.5) and the bound is computed from it. A provider that
returns **more** completion tokens than it was told to is **not refused** — the response is already paid
for, so it is recorded as `over_bound` and the budget is faulted (§4.3, §4.4). The bound holds for every
provider that honours `max_tokens`; the `over_bound` path is what makes a provider that does not an
auditable event rather than a lost one. `input_tokens_counted` is the count of the **exact canonical packet**, bound to
its digest by a foreign key, plus `input_margin_tokens` for the residual risk that the provider's
tokenizer differs from ours. With rates of 15 and 75, a 2000-token packet and a 256-token margin, the
bound is **0.3410 cents**, and the worst case it permits derives **exactly** that.

Because `ledger_charge_cents <= amount_cents` always, settling moves the ledger
`reserved -= amount, spent += charge` where `charge <= amount`. **So `reserved + spent` after a settlement
is never greater than before the call**, and the cap CHECK that admitted the reservation necessarily
admits the settlement. That holds in the `capped` case too — the charge is the reservation exactly — which
is why the provider's larger figure can be preserved without endangering the ledger. The expensive failure mode — a constraint violation after money is spent — is
structurally impossible rather than unlikely.

These figures predate 2.3's `input_margin_tokens`, so the bound they use is `0.3372` rather than the
`0.3410` of §4.3; the invariant they demonstrate is unaffected.

Verified: a settlement charging `0.9000` against a reservation of `0.3372` is **refused** by
`ledger_charge_cents <= amount_cents`; the real `0.0945` is **accepted**; `reserved + spent` fell from `0.3372`
before the call to `0.0945` after settling; and at an exact boundary — cap `0.3372`, settling at the
**worst case the bound allows** — the ledger landed on `reserved 0, spent 0.3372, cap 0.3372` with the
CHECK satisfied, while the next reservation was **refused before any call**.

**The reclamation policy is deliberately conservative.** An expired, unsettled reservation is charged at
its full reserved amount, not released. The call may have reached the provider and been billed; releasing
the reservation would let a crash loop spend past the cap one crash at a time. A reclaimed amount is
therefore recorded as spent, and the only cost of being wrong is a slightly tighter budget.

The sequence per attempt, with the two ledgers in a **fixed lock order — system first, then account**.
The order is by role rather than by value, so it is the same in every code path and cannot deadlock.
**Steps 1–4 are one transaction, and the provider call happens only after it commits:**

1. insert the `explanation_attempts` row (§4.3) with its `price_ref`, `max_tokens` and bound — the durable
   record that a call is about to be made. For a replay job this insert is **lease-fenced** (§7.1a);
2. **reserve the system ledger**, then **the account ledger**:
   `UPDATE budget_ledger SET reserved_cents = reserved_cents + :bound WHERE budget_ref = :ref`, and on
   each, create-then-lock the `budget_daily_usage` row for today and increment `calls_used`. Each row
   lock serialises concurrent workers; the cap and the daily CHECK refuse an over-cap reservation or an
   over-limit call;
3. insert the `budget_reservations` row with its expiry;
4. **commit.** A refusal anywhere above aborts the whole transaction — no attempt row, no reservation, no
   call — and the job is settled as `deferred` with `budget_exhausted` or `daily_call_limit`, never as a
   result (§4.2);
5. **call** the provider. The committed attempt and reservation from step 4 are what make a crash during
   this step recoverable at all;
6. in a second transaction, insert the `explanation_attempt_results` row with the derived cost, then
   **settle**: on each ledger `reserved_cents -= :amount`, `spent_cents += :actual`, and insert the
   settlement row with both figures. For a replay job every one of these writes is **lease-fenced**;
7. if the provider reported **more than was reserved**, the result is recorded as `over_bound` (§4.3),
   the settlement as `capped`, the ledger's `fault_state` is raised, and **no further reservation on that
   budget is possible** until it is reconciled.

**The ordering is itself a criterion.** A call issued inside the reserving transaction would be billed by
a provider that cannot be rolled back, and a call issued before the reservation commits leaves nothing to
reclaim. A-24 asserts the commit precedes the call.

A reservation with no settlement past `expires_at` is the reclaimable set, in one query. The reclaimer
settles it `reclaimed` at the full amount and moves the same amount from `reserved_cents` to
`spent_cents` on both ledgers.

**Verified under real concurrency.** With cap 100 and 90 already spent, worker A reserved 8 (committed
98); worker B **blocked on the row lock**, and its reservation then failed the CHECK at 106 > 100. Final
ledger: committed 98. The same two-connection test against the **day row** (§4.4) recorded
`calls_used` **1**, not 2. Overspend is structurally impossible rather than unlikely.

**Verified on the reservation relations.** A reservation whose amount disagrees with its attempt's
estimate is **refused** on `(job_id, attempt_no, reserved_cents)`; the matching one is **accepted**; a
second reservation for the same attempt is **refused**; a `reclaimed` settlement releasing 0 of 8 is
**refused** by the disposition CHECK; a settlement claiming an amount the reservation does not have is
**refused** on `(reservation_id, amount_cents)`; the `settled` case at the provider's actual of 7 is
**accepted**; a second settlement is **refused** on the primary key; and a full-amount `reclaimed`
settlement on a fresh reservation is **accepted**.

**Verified that the account cap bites independently.** With the system ledger at cap 1000 and an account
ledger at cap 100, two reservations of 95 and 20 were **refused at the account ledger** (115 > 100) while
the system ledger had ample room. One ledger could not have produced that refusal.

Criteria **A-8**, **A-8b**, **A-8c**, **A-24** to **A-26**; paths `92`, `105`–`111`, `124`–`130`.

### 4.5 B20 — the provider and request contract

**Recorded 12 Oct 2026. Status: approved 13 Oct 2026, as reported by Aarnesh; the approval is linked from MR-A's merge request.** Until 13 Oct nothing in this record claimed the decision
is baselined.

| Item | Decision |
| --- | --- |
| Provider | **Groq** |
| Interface | **OpenAI-compatible** API |
| Base URL | `https://api.groq.com/openai/v1` |
| Default model | `openai/gpt-oss-120b` |
| Output | **strict JSON Schema** (§4.6) |
| Max concurrency | **1** — see the enforcement note below |
| Max tokens per attempt | **4096** initially |
| Application daily-call guard | **25** |
| Initial application spend cap for G5a and the demo | **1000 cents** |
| Secret | **`GROQ_API_KEY` only** |
| Enabled | **`false` by default** until D5 is recorded and the local secret exists |

**Concurrency enforcement, stated honestly (revision 2.11).** MR-A enforces the budget caps and the daily-call limit in the database, under row locks, against any number of workers. It does **not** enforce `EDGEWISE_LLM_MAX_CONCURRENCY = 1` across workers: the setting is read, and nothing yet stops two processes from each holding a call in flight. MR-A is serial by construction instead — the only command that calls the model is G5a, a single process making one call at a time, paced and capped. **Cross-worker concurrency enforcement is deferred to MR-D**, which adds the automatic explanation worker and must enforce one worker and one in-flight explanation for the demo. Until then no document describes the setting as a database-level control. **Revision 2.13 narrows that:** MR-D runs **exactly one** explanation worker, which processes **one job at a time** and refuses to start unless `EDGEWISE_LLM_MAX_CONCURRENCY = 1`. That is a **process-local** guarantee. Database-wide enforcement across workers is **still not claimed** and remains later work; running a second explanation worker is outside the supported deployment.

**Removed from the configuration surface**: `EDGEWISE_LLM_API_KEY`, and the Anthropic-specific
`EDGEWISE_LLM_EFFORT`, together with the thinking-effort, prompt-caching, per-MTok pricing, model-lifecycle
and retirement-date material those settings existed to serve. Build Plan §05's `LLM client` row, §06's
configuration list, §14's model-configuration block and §26's verification note all still describe the
previous provider; they are **baselined text** and are therefore listed as controlled cleanup under B20
rather than edited here, following the precedent of the B2 cadence wording.

### 4.5a No provider-hosted tools — and why

**EDGEWISE gives the model no tools.** No hosted web search, no code execution, no browser, no
provider-side tooling. Groq Compound, provider-hosted tools and autonomous model agents are **out of
scope** (§12).

The reason is BR-07, not caution. The pipeline's order is:

```
retrieve evidence -> apply the as-of cutoff -> freeze the snapshot -> bind it to the job
  -> the model explains ONLY that packet -> deterministic validation of citations and claims
```

A model that can fetch would be deciding **what evidence it is allowed to see**, after the cutoff has been
applied. That breaks five things at once: BR-07 temporal integrity; reproducibility, since a replay would
retrieve different pages; provenance, since it could cite material absent from the stored snapshot;
injection resistance, since external page content would enter the prompt; and cost control, since the
calls would be outside §4.4's ledger.

The system does have tools — **retrieval, cutoff filtering, evidence binding, citation validation and
budget reservation** — but they are deterministic application stages, not model-controlled ones.

If model tool-calling is ever needed, the only admissible form is an internal read-only
`get_bound_evidence(id)` restricted to items **already in that job's bound snapshot**: no network, no
database search, no provider call. That would be a new controlled decision, not an extension of B20.

**B10 still governs any multi-agent adjudication claim** (§3.2). B20 selects a provider; it does not make
the pipeline multi-agent, and a single provider with one model is not an adjudication panel.

### 4.6 Strict JSON Schema, and validation that does not trust it

The request sets `response_format` to a `json_schema` with **strict mode**, every field **required**,
every object **closed** (`additionalProperties: false`), and nullable fields expressed **explicitly** in
the schema rather than by omission.

**Deterministic validation remains mandatory even when the schema shape is guaranteed**, because a schema
constrains *shape*, not *truth*. The validator checks, in code, that:

| Check | Why the schema cannot do it |
| --- | --- |
| every cited evidence id is **in this job's bound snapshot** | the schema cannot know the snapshot |
| every cited item's `available_at` is **at or before the job's cutoff** | the schema cannot know the cutoff |
| the category is one of the three, or `unresolved` | shape only guarantees it is a member of the enum, not that it is supported |
| a supported category carries the minimum evidence the configuration requires (VAL-05) | the schema cannot count citations against a policy |

A failure routes to `invalid_output`, `schema_violation` or `citation_invalid` on the attempt, and the
bounded retry policy applies. A terminal failure is `failed` — **never `unresolved`** (§4.2).

`schema_ref` and `prompt_ref` are stored on the job and on every attempt, so a schema or prompt revision
is a new version rather than a silent reinterpretation (REP-03).

### 4.7 The configuration surface

`.env.example` specifies exactly these keys for the LLM path, with secrets empty:

```ini
EDGEWISE_LLM_PROVIDER=groq
EDGEWISE_LLM_URL=https://api.groq.com/openai/v1
EDGEWISE_LLM_MODEL=openai/gpt-oss-120b
EDGEWISE_LLM_MAX_CONCURRENCY=1
EDGEWISE_LLM_MAX_TOKENS=4096
EDGEWISE_LLM_INPUT_MARGIN_TOKENS=256
EDGEWISE_LLM_PRICE_REF=
EDGEWISE_LLM_TOKENIZER_REF=
EDGEWISE_LLM_DAILY_CALLS=25
EDGEWISE_ESCALATION_BAND=
EDGEWISE_BUDGET_CENTS_TOTAL=
EDGEWISE_LLM_ENABLED=false
GROQ_API_KEY=
```

`EDGEWISE_LLM_API_KEY` and `EDGEWISE_LLM_EFFORT` are **removed**. `EDGEWISE_LLM_PRICE_REF` is empty
until the Groq rates are recorded as an `llm_prices` row under D5; with it empty the reservation bound
cannot be computed, so startup refuses `EDGEWISE_LLM_ENABLED=true` — the right failure. Editing
`.env.example` is implementation and happens in MR-A, not in this record.

---

## 5 BR-07 — temporal integrity, made structural

BR-07 is the sharpest correctness risk in this wave. IN-05:

> IN-05 — … **Historical explanation input shall include only evidence available at or before the case's
> historical cutoff.**

A prompt cannot be trusted to enforce that. The schema does.

### 5.1 The conservative availability rule

```sql
CREATE TABLE evidence_items (
  id                bigserial PRIMARY KEY,
  source_id         text NOT NULL,
  source_ref        text NOT NULL,
  published_at      timestamptz,
  first_observed_at timestamptz NOT NULL,
  -- available_at = max(published_at, first_observed_at): the LATER of publication and our first
  -- sight of it. Both directions matter -- an item published before the cutoff but not seen until
  -- after it was not available to us, and an item seen early but published later was not published.
  available_at timestamptz GENERATED ALWAYS AS
    (greatest(coalesce(published_at, first_observed_at), first_observed_at)) STORED,
  title             text,
  body_sha256       bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
  payload_ref       text NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
  -- append-only by trigger: a source body, digest, availability or reference may NEVER be
  -- rewritten, because a frozen snapshot's items resolve against (id, available_at) and a
  -- rewrite would silently change what a committed explanation is deemed to have cited
  UNIQUE (source_id, source_ref),
  UNIQUE (id, available_at),
  CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
);
```

Verified in a stored generated column: an item observed later takes its observation time; an item
published later takes its publication time; an item with no publication time takes its observation time.

### 5.2 Snapshots, and the pair of constraints that make BR-07 hold

```sql
CREATE TABLE evidence_snapshots (
  id         bigserial PRIMARY KEY,
  cutoff_at  timestamptz NOT NULL,
  built_at   timestamptz NOT NULL,
  bound_at   timestamptz,
  -- frozen is TERMINAL, which is what licenses the composite FK from the binding (5.2a)
  is_bound   boolean GENERATED ALWAYS AS (bound_at IS NOT NULL) STORED,
  -- declared metadata, RECONCILED against evidence_snapshot_items at commit (below). It cannot
  -- be a generated column, because a generated expression may not read another table.
  item_count int NOT NULL DEFAULT 0 CHECK (item_count >= 0),
  query_ref  text NOT NULL,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_bound)
);

-- `item_count` is writable metadata unless something checks it, and a snapshot whose declared
-- count disagrees with its membership is exactly the kind of quiet drift a frozen artifact must
-- not have. Same device as `explanations.citation_count` (4.2a), and attached to BOTH sides for
-- the same reason: a trigger on the parent alone guards only the commit that creates it.
CREATE FUNCTION reconcile_item_count() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE sid bigint; declared int; n int;
BEGIN
  IF TG_TABLE_NAME = 'evidence_snapshots' THEN
    IF TG_OP = 'DELETE' THEN sid := OLD.id; ELSE sid := NEW.id; END IF;
  ELSE
    IF TG_OP = 'DELETE' THEN sid := OLD.snapshot_id; ELSE sid := NEW.snapshot_id; END IF;
  END IF;
  SELECT item_count INTO declared FROM evidence_snapshots WHERE id = sid;
  IF declared IS NULL THEN RETURN NULL; END IF;
  SELECT count(*) INTO n FROM evidence_snapshot_items WHERE snapshot_id = sid;
  IF n <> declared THEN
    RAISE EXCEPTION 'snapshot % declares % items but % rows exist', sid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_item_count_snapshot
  AFTER INSERT OR UPDATE ON evidence_snapshots
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();
CREATE CONSTRAINT TRIGGER trg_item_count_items
  AFTER INSERT OR UPDATE OR DELETE ON evidence_snapshot_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();

CREATE TABLE evidence_snapshot_items (
  snapshot_id      bigint NOT NULL,
  evidence_item_id bigint NOT NULL,
  cutoff_at        timestamptz NOT NULL,
  available_at     timestamptz NOT NULL,
  PRIMARY KEY (snapshot_id, evidence_item_id),
  FOREIGN KEY (snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  CHECK (available_at <= cutoff_at)
);
```

**Two constraints, and neither alone is sufficient:**

- the **CHECK** refuses an item whose availability post-dates the cutoff;
- the **FK on `(evidence_item_id, available_at)`** refuses a row that *understates* an item's
  availability to sneak it past the CHECK.

Verified both: an item published after the cutoff is refused by the CHECK; the same item with a
back-dated `available_at` is refused by the FK. **A declarative BR-07 with no trigger.**

### 5.2a `explanation_job_evidence` — the binding, before inference

Revision 1.0 described binding in prose and gave it **no relation**. The snapshot was only reachable from
`explanations`, which exists *after* inference — so nothing recorded what the model was given, and nothing
could enforce the cutoff agreement.

```sql
CREATE TABLE explanation_job_evidence (
  job_id               bigint PRIMARY KEY REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  evidence_snapshot_id bigint NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  bound_at             timestamptz NOT NULL,
  -- the digest of the exact canonical packet this job will send, and it must be a COUNTED
  -- packet (4.3) so the reservation bound is computed from the same bytes
  packet_sha256        bytea NOT NULL
                         REFERENCES explanation_request_packets(packet_sha256) ON DELETE RESTRICT,
  -- the snapshot must already be FROZEN when the binding is written
  is_bound             boolean NOT NULL DEFAULT true CHECK (is_bound),
  UNIQUE (job_id, evidence_snapshot_id),
  -- THE key an attempt resolves against: one bound packet per job
  UNIQUE (job_id, packet_sha256),
  FOREIGN KEY (evidence_snapshot_id, is_bound)
    REFERENCES evidence_snapshots (id, is_bound) ON DELETE RESTRICT,
  -- the snapshot's cutoff must BE the job's cutoff: one FK to each parent, sharing the column
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT
);
```

**The packet must be the bound packet, not merely a valid one.** Revision 2.4 had
`explanation_job_evidence.packet_sha256` and `explanation_attempts.packet_sha256` as **independent**
columns, so an attempt could send a different, perfectly well-formed packet from the one recorded as
bound — and BR-07 provenance would be describing a request that was never made. The attempt now resolves
the binding:

```sql
-- on explanation_attempts (4.3)
FOREIGN KEY (job_id, packet_sha256)
  REFERENCES explanation_job_evidence (job_id, packet_sha256) ON DELETE RESTRICT
```

This is sound because **the packet is a pure function of the bound snapshot, `prompt_ref`, `schema_ref`
and `model_ref`** — the canonical serialisation is deterministic, which is what makes replay reproducible
at all (REP-03). One digest therefore serves both roles: it is what was bound and it is what was sent.

**Binding is one procedure, not three statements.** Revision 2.4 described freezing and binding in prose
and nothing set `bound_at` atomically with the insert:

```sql
CREATE FUNCTION bind_job_evidence(p_job bigint, p_snapshot bigint, p_packet bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE snap_cutoff timestamptz; j record; pk record;
BEGIN
  PERFORM assert_capability(p_job, NULL);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j IS NULL THEN RAISE EXCEPTION 'no such job %', p_job; END IF;
  IF j.state <> 'queued' THEN
    RAISE EXCEPTION 'job % is %, not queued: evidence binds before inference', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_job_evidence WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % is already bound', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_attempts WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % already has an attempt: nothing binds after inference', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = p_packet;
  IF pk IS NULL THEN RAISE EXCEPTION 'packet is not registered' USING ERRCODE = 'foreign_key_violation'; END IF;
  IF (pk.prompt_ref, pk.schema_ref, pk.model_ref) IS DISTINCT FROM (j.prompt_ref, j.schema_ref, j.model_ref) THEN
    RAISE EXCEPTION 'packet references differ from job % references', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT cutoff_at INTO snap_cutoff
    FROM evidence_snapshots WHERE id = p_snapshot FOR UPDATE;
  IF snap_cutoff IS NULL THEN RAISE EXCEPTION 'no such snapshot %', p_snapshot; END IF;
  IF j.cutoff_at <> snap_cutoff THEN
    RAISE EXCEPTION 'snapshot cutoff % <> job cutoff %', snap_cutoff, j.cutoff_at
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE evidence_snapshots SET bound_at = coalesce(bound_at, now()) WHERE id = p_snapshot;
  INSERT INTO explanation_job_evidence
    (job_id, evidence_snapshot_id, cutoff_at, bound_at, packet_sha256)
  VALUES (p_job, p_snapshot, j.cutoff_at, now(), p_packet);
END $fn$;
```

Revision 2.11 adds two checks to the body: the job must not be run-scoped (`assert_capability`, fail
closed until MR-C), and the packet's `prompt_ref`, `schema_ref` and `model_ref` must be the job's — the
packet is a pure function of those and the snapshot, so a packet built from different references is not
this job's packet.

`coalesce(bound_at, now())` keeps the **first** freeze time if the snapshot is already bound to another
job, which is idempotent and means the freeze instant is the earliest binding rather than the latest.

Lock the job, check its lifecycle, lock and freeze the snapshot, bind — one transaction, so a snapshot is
never half-bound, a binding never references an unfrozen snapshot, and nothing binds to a job that has
already run. **The binding row is append-only**: no UPDATE, no DELETE, by trigger.

**One of the three preconditions is defence in depth, and the record says so.** `explanation_attempts`
foreign-keys to the binding, so a job with an attempt necessarily has a binding — verified: inserting an
attempt for an unbound job is **refused** on `(job_id, packet_sha256)`. The already-bound check therefore
fires first in practice, and the no-attempt check is unreachable while the binding stays append-only. It
is kept because it costs nothing and states the intent at the only place that could ever violate it.

Verified: binding a **queued, unbound, unattempted** job is **accepted**, with `bound_at` stamped and
`is_bound` deriving to true; binding the **same job twice** is **refused** (`job 1 is already bound`);
binding a **running** job is **refused** (`job 2 is running, not queued`); binding a **failed** job is
**refused** identically; binding a snapshot whose cutoff differs from the job's is **refused** inside the
procedure; the binding row **refuses UPDATE and DELETE**; an attempt sending a **different valid packet**
is **refused** on `(job_id, packet_sha256)`; and the attempt sending **the bound packet** is **accepted**.

`job_id PRIMARY KEY` means **one bound snapshot per job** — a job cannot accumulate evidence after the
fact. The paired foreign keys sharing `cutoff_at` force the snapshot's cutoff to equal the job's, which is
the whole of BR-07's agreement in two keys. `packet_sha256` is the digest of the exact packet sent, so the
request is reconstructible from stored state.

Verified: binding a snapshot whose cutoff differs from the job's is **refused**; the matching-cutoff
snapshot is **accepted**; and an explanation citing an **unbound** snapshot is refused while one citing
the bound snapshot is accepted.

This relation is also what makes §5.4's ordering rule checkable: the call site reads the bound row, and
its absence is a refusal rather than a silent empty packet.

### 5.3 Immutable once bound

A snapshot is mutable while being assembled and frozen the moment it is attached to a job or case. A
trigger permits UPDATE only while `bound_at IS NULL`, forbids DELETE, and a second trigger freezes the
item set once bound. Verified: after binding, mutating the snapshot, adding an item and deleting an item
are all refused, and the item count is unchanged.

**Revision 2.11: the freeze compares the plain columns and permits a no-op.** `bind_job_evidence`'s
`coalesce(bound_at, now())` is an UPDATE of an already bound snapshot when a second job binds it; a
freeze refusing every UPDATE would make that idempotent path fail. The trigger therefore refuses an
UPDATE of a bound snapshot only when a plain column changes — and it compares **plain** columns, because
`is_bound` is generated and `NEW.is_bound` is NULL in a BEFORE trigger, so a whole-row comparison would
always differ (the 2.9 lesson). The item-set guard takes the snapshot `FOR SHARE` and is `SECURITY
DEFINER`, because a locking read needs UPDATE privilege on `evidence_snapshots`, which the worker does not
hold (§17.5).

### 5.4 The ordering rule, and what replay reads

**The exact snapshot is bound to the case or job BEFORE any paid inference.** The sequence is: build the
snapshot → bind it → then call the model. Never the reverse, because a snapshot assembled after the call
describes what the model was *given* only by assumption.

**Replay reads the stored snapshot and never re-queries a live index.** A test asserts that the
historical path performs no evidence query at all, by the same socket-guard device Wave 2 used for
providers. Criterion **A-6**.

REP-03 requires immutable references to the source-data snapshot, detector and configuration versions,
model/prompt/agent configuration, evidence snapshot, dataset version, case-matching method and
metric-method version, with corrections creating a **new version** rather than editing in place. That is
why `prompt_ref`, `model_ref`, `budget_ref` and `query_ref` are stored strings and the snapshot is frozen.

---

## 6 Identity — the internal foundation now, Clerk last

### 6.0 Internal identity (MR-A)

RES-01 needs an actor on every explanation job and an owner on every account ledger. That is an
**internal identity** requirement, and revision 2.11 delivers it in MR-A without any Clerk dependency.
A system actor must not be given a fabricated Clerk identifier, so the kind of identity is explicit:

```sql
CREATE TABLE analysts (
  id             bigserial PRIMARY KEY,
  analyst_kind   text NOT NULL CHECK (analyst_kind IN ('system','human')),
  system_key     text UNIQUE CHECK (system_key IS NULL OR btrim(system_key) <> ''),
  clerk_user_id  text UNIQUE CHECK (clerk_user_id IS NULL OR btrim(clerk_user_id) <> ''),
  state          text NOT NULL CHECK (state IN ('pending','active','suspended')),
  is_privileged  boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL,
  activated_at   timestamptz,
  CONSTRAINT analysts_kind_identity CHECK (
       (analyst_kind = 'system' AND clerk_user_id IS NULL AND system_key IS NOT NULL)
    OR (analyst_kind = 'human'  AND clerk_user_id IS NOT NULL AND system_key IS NULL)),
  CONSTRAINT analysts_active_iff_activated CHECK ((state = 'active') = (activated_at IS NOT NULL)),
  CONSTRAINT analysts_privileged_is_active_human
    CHECK (NOT is_privileged OR (state = 'active' AND analyst_kind = 'human'))
);
CREATE UNIQUE INDEX uq_one_system_analyst ON analysts (analyst_kind) WHERE analyst_kind = 'system';

CREATE FUNCTION analysts_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'analyst % may not be deleted', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.id <> OLD.id OR NEW.analyst_kind <> OLD.analyst_kind
     OR NEW.system_key IS DISTINCT FROM OLD.system_key
     OR NEW.clerk_user_id IS DISTINCT FROM OLD.clerk_user_id
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'analyst % identity is immutable', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_analysts_identity BEFORE UPDATE OR DELETE ON analysts
  FOR EACH ROW EXECUTE FUNCTION analysts_identity_guard();

INSERT INTO analysts (analyst_kind, system_key, state, created_at, activated_at)
VALUES ('system', 'system', 'active', now(), now());
```

| Rule | Mechanism | Path |
| --- | --- | --- |
| `analyst_kind` is `system` or `human`; a system analyst has a `system_key` and **no** `clerk_user_id`, a human analyst a `clerk_user_id` and **no** `system_key` | `analysts_kind_identity` CHECK | `206` |
| `clerk_user_id` is unique **when present** (PROC-04's "at most one profile per Clerk identity"), and so is `system_key` | UNIQUE (NULLs distinct) | `89` |
| **At most one** system analyst, and exactly one is seeded by the migration (`system_key = 'system'`) | partial unique index `uq_one_system_analyst`, plus the seed | `89` |
| A privileged analyst is an **active human** | `analysts_privileged_is_active_human` CHECK | `88` |
| Identity — kind, keys, `created_at` — is immutable, and **no analyst is ever deleted**, so the system actor is stable | `trg_analysts_identity` | `207` |
| Neither application role may write `analysts` at all, `is_privileged` included | PRIVILEGE (SELECT only) | `90` |

Live explanation jobs are attributed to the system analyst by `create_live_explanation_job` (§17.11),
which also refuses an account ledger that does not belong to that analyst. **MR-A implements no Clerk
behaviour**: no JWKS, no token verification, no provisioning, no frontend login, and no `@clerk`
package. `is_privileged` exists so MR-E has nowhere to add it later, and is false for every row MR-A can
create.

### 6.1 The Clerk boundary (MR-E, delivered last)

MR-E provisions **human** analysts idempotently from Clerk `user_…` identifiers into §6.0's table — the
`clerk_user_id` UNIQUE key is what makes repeated provisioning converge on one row — and grants whatever
provisioning writes it needs then. MR-E implements exactly this much, and no sign-up or recovery UX:

| Item | Requirement |
| --- | --- |
| **Cached JWKS verification** | fetch and cache Clerk's JWKS, with a bounded refresh on unknown `kid` and a failure that denies rather than admits |
| **Allowed algorithm, issuer, audience** | an **allowlist** of algorithms (no `none`, no HMAC where a public key is expected), exact issuer match, and authorized-party/audience check |
| **Clerk subject → analyst provisioning** | idempotent by stable Clerk user id |
| **Pending / unprovisioned denial** | a principal whose profile is absent or `pending` is **denied**, not admitted with partial rights |
| **Server-side privilege checks** | every privileged operation re-checks current server-held status |

PROC-04:

> PROC-04 — EDGEWISE profile provisioning shall be idempotent by stable Clerk user identifier. If
> provisioning fails after Clerk identity creation/verification, EDGEWISE shall retain a pending
> provisioning state and reconcile it on retry or subsequent sign-in; repeated attempts shall create at
> most one EDGEWISE profile per Clerk identity. Protected access shall await successfully resolved
> EDGEWISE profile and authorisation context.

SEC-02 and SEC-03:

> SEC-02 — Privileged status shall be stored in trusted, server-controlled metadata; it shall never be
> client-writable or asserted by the client.

> SEC-03 — Every UC8 and UC12 request shall verify the acting account's current privileged status against
> trusted server-side state before executing; a non-privileged account's request shall be denied
> server-side, **not merely hidden in the interface**.

Criterion **B-5** asserts no code path reads privilege from the JWT.

**The route code and the contract do not change before MR-E.** `app/api/auth.py` already says Clerk
replaces only the Verifier, and the fail-closed `501` behaviour stays for any deployment without a
verifier configured.

---

## 7 Phase 11 — runs, manifests, datasets, metrics

### 7.1 A run pins a sealed session **and** a complete derivation

```sql
CREATE TABLE backtest_runs (
  id              bigserial PRIMARY KEY,
  requested_by    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  dataset_id      bigint NOT NULL,
  dataset_frozen  boolean NOT NULL DEFAULT true CHECK (dataset_frozen),
  state           text NOT NULL CHECK (state IN
                    ('queued','running','completed','partial','failed','aborted')),
  is_completed    boolean GENERATED ALWAYS AS (state = 'completed') STORED,
  is_terminal     boolean GENERATED ALWAYS AS
                    (state IN ('completed','partial','failed','aborted')) STORED,
  disposable      boolean NOT NULL DEFAULT false,
  requested_at    timestamptz NOT NULL,
  -- run-level provenance only: the latest included case's detection time. Every case is
  -- explained at ITS OWN cutoff (run_case_inputs.cutoff_at), never at this one.
  cutoff_at       timestamptz NOT NULL,
  settled_at      timestamptz,
  detector_method text NOT NULL CHECK (btrim(detector_method) <> ''),
  threshold_ref   text NOT NULL CHECK (btrim(threshold_ref) <> ''),
  metric_method   text NOT NULL CHECK (btrim(metric_method) <> ''),
  note            text,
  failure_reason  text,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_completed),
  UNIQUE (id, dataset_id),
  FOREIGN KEY (dataset_id, dataset_frozen)
    REFERENCES eval_datasets (id, is_frozen) ON DELETE RESTRICT,
  CONSTRAINT backtest_runs_settled_iff_terminal CHECK (is_terminal = (settled_at IS NOT NULL)),
  CONSTRAINT backtest_runs_failure_reason_only_when_failed
    CHECK (failure_reason IS NULL OR state IN ('failed','aborted'))
);

-- the manifest is MUTABLE while a run is queued and FROZEN once final: mechanism class 3,
-- a close-gated UPDATE trigger, not a composite FK on a non-terminal state
CREATE TABLE run_input_manifests (
  run_id          bigint PRIMARY KEY REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  is_final        boolean NOT NULL DEFAULT false,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  -- the key a run-entry guard resolves against
  UNIQUE (run_id, is_final),
  CHECK (is_final = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

CREATE TABLE run_input_sessions (
  run_id            bigint NOT NULL REFERENCES run_input_manifests(run_id) ON DELETE RESTRICT,
  session_id        bigint NOT NULL,
  derivation_id     bigint NOT NULL,
  -- the derivation's transform version, pinned into the manifest at creation
  transform_version int    NOT NULL,
  is_sealed         boolean NOT NULL CHECK (is_sealed),
  is_complete       boolean NOT NULL CHECK (is_complete),
  PRIMARY KEY (run_id, session_id, derivation_id),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, is_complete)
    REFERENCES session_derivations (id, is_complete) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, transform_version)
    REFERENCES session_derivations (id, transform_version) ON DELETE RESTRICT,
  FOREIGN KEY (session_id, is_sealed)
    REFERENCES collection_sessions (id, is_sealed) ON DELETE RESTRICT
);
```

`collection_sessions.is_sealed` and `UNIQUE (id, is_sealed)` already exist from `0002`;
`session_derivations.is_complete` does **not** and is added by MR-C's evaluation migration (§2.1).

**Finalising the manifest must freeze its membership, or the hash means nothing.** Revision 2.1 froze the
`run_input_manifests` row and left `run_input_sessions` entirely unguarded, so a final hash could describe
one input set while the membership it was computed from changed afterwards — the exact failure the hash
exists to detect, made undetectable.

Membership is **mutable while the manifest is open and frozen once it is final**, which is mechanism
class 3: a close-gated trigger, not a composite foreign key. A key on `(run_id, is_final)` with
`CHECK (NOT is_final)` would forbid membership of a final manifest altogether, when what is required is
that it survive finalisation unchanged.

```sql
CREATE FUNCTION membership_frozen() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; f boolean;
BEGIN
  r := CASE WHEN TG_OP = 'DELETE' THEN OLD.run_id ELSE NEW.run_id END;
  SELECT is_final INTO f FROM run_input_manifests WHERE run_id = r FOR SHARE;
  IF f THEN
    RAISE EXCEPTION 'manifest % is final: membership may not change', r
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.run_id <> NEW.run_id THEN
      SELECT is_final INTO f FROM run_input_manifests WHERE run_id = OLD.run_id FOR SHARE;
      IF f THEN
        RAISE EXCEPTION 'manifest % is final', OLD.run_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $fn$;
CREATE TRIGGER trg_membership_frozen BEFORE INSERT OR UPDATE OR DELETE ON run_input_sessions
  FOR EACH ROW EXECUTE FUNCTION membership_frozen();
```

Here a `CASE` expression over `TG_OP` is safe, because `OLD` and `NEW` both have `run_id` on this table —
unlike §7.1a's function, where the branches referenced columns that do not exist on every table.

**Finalisation is one transaction**: lock the manifest `FOR UPDATE`, compute the digest over the
**ordered** membership, and set `is_final` in the same statement. Ordering is explicit —
`ORDER BY session_id, derivation_id` — because an unordered aggregate would hash differently run to run
and C-2's reproducibility claim would be false for reasons unrelated to the data.

```sql
UPDATE run_input_manifests m SET is_final = true, frozen_at = now(),
  manifest_sha256 = (SELECT sha256(string_agg(
      s.session_id::text || ':' || s.derivation_id::text, ',' ORDER BY s.session_id, s.derivation_id
    )::bytea) FROM run_input_sessions s WHERE s.run_id = m.run_id)
WHERE m.run_id = :run;
```

Verified: membership accepts two rows while the manifest is **open**; finalisation produces a digest over
the ordered set; **INSERT, UPDATE and DELETE afterwards are all three refused**, with the member count
unchanged at 2 and zero tampered rows; the recomputed digest still **matches** the stored one; and an
insert against an already-final manifest is refused on a later connection too.

Verified all three ways: a sealed session with a complete derivation is **accepted**; a complete
derivation of an **active** session is **refused** on `(session_id, is_sealed)`; a sealed session with a
**building** derivation is **refused** on `(derivation_id, is_complete)`.

Both composite FKs are legitimate because `sealed` and `complete` are **terminal** — the same licence as
`is_done` in §4.2, and the same reason `is_building` was forbidden in Wave 2.

**A run pins both**, which is Build Plan §10's rule and the reason Wave 2's completion precondition exists.

### 7.1a The lease, the fence, and recovery

Revision 1.0 had none of this. A run is processed by a worker that can die, so it needs a lease with a
monotonic epoch, a way to recover it, and a fence that stops a resumed-but-stale worker writing.

**The obvious design does not work, and the probe showed why.** With one mutable lease row and
`backtest_results` holding a foreign key to `(run_id, epoch)`, bumping the epoch is **refused** because
existing results still reference the old one — so recovery becomes impossible as soon as any result
exists, and the stale worker then writes successfully. Leases are therefore **append-only**, one row per
epoch:

```sql
CREATE TABLE run_leases (
  run_id        bigint NOT NULL REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  epoch         bigint NOT NULL CHECK (epoch >= 1),
  owner_label   text   NOT NULL,   -- operational display only; NEVER consulted by a guard
  capability_sha256 bytea NOT NULL CHECK (octet_length(capability_sha256) = 32),
  acquired_at   timestamptz NOT NULL,
  expires_at    timestamptz NOT NULL,
  superseded_at timestamptz,
  PRIMARY KEY (run_id, epoch),
  CHECK (expires_at > acquired_at),
  CHECK (superseded_at IS NULL OR superseded_at >= acquired_at)
);
-- at most ONE current lease per run
CREATE UNIQUE INDEX uq_current_run_lease ON run_leases (run_id) WHERE superseded_at IS NULL;
```

Append-only by trigger: no DELETE, identity columns frozen, and a lease that is already superseded cannot
be superseded again. Recovery stamps `superseded_at` on the current lease and inserts `epoch + 1`.

**The fence is a trigger, not a foreign key**, which is what Build Plan §11 actually prescribes —
"a monotonic epoch on the lease, compared **under the parent's lock**". The result-insert trigger takes
`FOR SHARE` on the current lease row and refuses any epoch that is not the current one. The foreign key
from `backtest_results` to `(run_id, epoch)` stays, but for **provenance** — which epoch produced the
row — not as the fence.

**The case binding is the parent identity for replay work.** Revision 2.0 gave `run_case_inputs` a
single-column `explanation_job_id`, which left two invalid pairings legal: a case could cite a job
belonging to **another run**, and a case could cite snapshot A while its job was bound to snapshot B. Both
break REP-03 reproducibility while looking perfectly well-formed. The fix is the four-column identity the
rest of the replay layer resolves against:

```sql
CREATE TABLE run_case_inputs (
  run_id               bigint NOT NULL,
  dataset_id           bigint NOT NULL,
  case_key             text   NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  -- THE CASE'S OWN cutoff: its discrepancy's detection time. Revision 2.12 replaces 2.10's
  -- key to the RUN's cutoff, which forced every case onto the latest case's cutoff.
  cutoff_at            timestamptz NOT NULL,
  run_cutoff_at        timestamptz NOT NULL,
  explanation_job_id   bigint NOT NULL,
  epoch                bigint NOT NULL,
  bound_at             timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  UNIQUE (run_id, case_key, explanation_job_id, evidence_snapshot_id),
  UNIQUE (run_id, explanation_job_id),
  FOREIGN KEY (run_id, dataset_id) REFERENCES backtest_runs (id, dataset_id) ON DELETE RESTRICT,
  FOREIGN KEY (dataset_id, case_key) REFERENCES eval_cases (dataset_id, case_key) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, run_cutoff_at) REFERENCES backtest_runs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, run_id)
    REFERENCES explanation_jobs (id, run_id) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  CONSTRAINT run_case_inputs_within_run_cutoff CHECK (cutoff_at <= run_cutoff_at)
);

CREATE TABLE run_case_results (
  run_id               bigint NOT NULL,
  case_key             text   NOT NULL,
  explanation_job_id   bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  epoch                bigint NOT NULL,
  outcome_class        text   NOT NULL CHECK (outcome_class IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved',
                          'deferred','failed')),
  computed_at          timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  FOREIGN KEY (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    REFERENCES run_case_inputs (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT
);

CREATE TABLE backtest_results (
  run_id         bigint NOT NULL,
  metric         text   NOT NULL,
  epoch          bigint NOT NULL,
  numerator      numeric(18,6),
  denominator    numeric(18,6),
  value          numeric(18,6),
  method_version text NOT NULL CHECK (btrim(method_version) <> ''),
  computed_at    timestamptz NOT NULL,
  PRIMARY KEY (run_id, metric),
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  -- OUT-03: a zero or absent denominator is UNAVAILABLE, never 0
  CHECK ((coalesce(denominator, 0) = 0) = (value IS NULL))
);
```

`run_case_inputs` is the immutable per-case binding REP-03 requires, and its paired FKs sharing
`cutoff_at` force the case's snapshot to match the run's cutoff — the same device as §5.2a.

Verified on the four-column identity: a case citing a job that belongs to **another run** is **refused**
on `(explanation_job_id, run_id)`; a case whose snapshot is **not the job's bound snapshot** is **refused**
on `(explanation_job_id, evidence_snapshot_id)`; the correct run + job + bound-snapshot triple is
**accepted**; a second case bound to the same job is **refused** on `(run_id, explanation_job_id)`; and a
`run_case_results` row for a never-bound triple is **refused** on the four-column key while the bound
triple is **accepted**.

#### Every run-worker write is fenced, not only the aggregates

Revision 2.0 fenced `backtest_results` alone. A resumed-but-stale worker could still create replay jobs,
bind cases and write per-case results, which is most of the damage. One trigger function now guards every
table a run worker writes — `run_case_inputs`, `run_case_results`, `backtest_results`, and the
run-scoped rows of `explanation_jobs`:

```sql
CREATE FUNCTION fence_current_lease() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint;
BEGIN
  IF NEW.run_id IS NULL THEN RETURN NEW; END IF;      -- a live job is not run-fenced
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = NEW.run_id AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', NEW.run_id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.epoch <> cur THEN
    RAISE EXCEPTION 'stale lease epoch % for run % (current %)', NEW.epoch, NEW.run_id, cur
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
```

The `FOR SHARE` is the whole mechanism: Build Plan §11 warns that an epoch "does not help at all if the
epoch is checked outside the lock". For `explanation_jobs` the same function short-circuits on
`run_id IS NULL`, so a live job is unaffected.

Verified: a case input, a case result and a **run-scoped explanation job** are each **refused** under a
superseded epoch and **accepted** under the current one, and a job created under a stale epoch is refused
with `stale or absent lease epoch 1 for run 4 (current 2)`. The epoch-1 case input **survives** recovery
and still cites epoch 1 — provenance preserved, the fence applying only to new writes.

#### The spend path is fenced too, through the job

Revision 2.1 still left the money unguarded. The four fenced tables all carry `run_id` and `epoch`
directly, so they were the easy ones; **attempt initiation, reservation creation, the attempt result, the
settlement and the job's own state transition** do not carry a run at all, and a worker that had lost its
lease could still insert an attempt and call Groq. The fence has to reach the lease **through the job**:

```sql
CREATE FUNCTION fence_through_job() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j_run bigint; j_epoch bigint; cur bigint; jid bigint;
BEGIN
  IF TG_TABLE_NAME = 'budget_reservation_settlements' THEN
    SELECT v.job_id INTO jid FROM budget_reservations v WHERE v.id = NEW.reservation_id;
  ELSIF TG_TABLE_NAME = 'explanation_jobs' THEN
    jid := OLD.id;
  ELSE
    jid := NEW.job_id;
  END IF;
  SELECT run_id, epoch INTO j_run, j_epoch FROM explanation_jobs WHERE id = jid;
  IF j_run IS NULL THEN RETURN NEW; END IF;
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = j_run AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL OR j_epoch <> cur THEN
    RAISE EXCEPTION 'job % bound to run % epoch %, current lease % (%)',
      jid, j_run, j_epoch, cur, TG_TABLE_NAME USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
```

The trigger is the **epoch** half and runs on every write, including those made by the procedures below.
**Owner authority is not in the trigger** — a trigger can only read what the session tells it, which is
the defect retracted below. It lives in the `SECURITY DEFINER` procedures and the privilege grants.

It is installed on `explanation_attempts`, `budget_reservations`, `explanation_attempt_results` and
`budget_reservation_settlements`, and a sibling guards `UPDATE` on `explanation_jobs` so a replay job's
**state transition** is fenced as well. Combined with the four tables that carry their own epoch, the
fenced set is now:

```
job state transition · attempt initiation · reservation creation · provider-call handoff
attempt result · settlement · case input · case result · aggregate result
```

The **provider-call handoff** is the ordering rule in §4.4 rather than a trigger: the call is issued only
after the fenced attempt-and-reservation transaction commits, so a worker that has lost its lease cannot
reach the provider — its attempt row never commits. Criterion **A-24**.

#### Retraction: a session variable was not an authority boundary

Revision 2.2 compared the lease's `owner` against a session-local `edgewise.worker_id` and said **"an
unidentified process cannot spend at all."** That claim is **withdrawn.** `SET edgewise.worker_id =
'beta'` is executable by any session holding the application role, so the comparison caught a stale
worker only while the stale worker was honest about its name. It was a consistency check described as a
control. Verified on the application role: `SET edgewise.worker_id = 'alpha'` succeeded and
`current_setting` returned `alpha`.

The boundary is instead an **unguessable lease capability**, which the application role can neither read
nor forge, required by the procedures that write:

`run_leases.capability_sha256` (§7.1a's table above) holds the **digest**; the token itself is never
stored anywhere.

```sql
CREATE FUNCTION acquire_run_lease(p_run bigint, p_label text, p_ttl interval)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE tok bytea; nxt bigint; st text;
BEGIN
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;            -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running: no lease may be acquired', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE run_leases SET superseded_at = now()                                      -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL AND expires_at <= now();
  IF EXISTS (SELECT 1 FROM run_leases WHERE run_id = p_run AND superseded_at IS NULL) THEN
    RAISE EXCEPTION 'run % already has a live lease', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT coalesce(max(epoch), 0) + 1 INTO nxt FROM run_leases WHERE run_id = p_run;
  tok := gen_random_bytes(32);
  INSERT INTO run_leases (run_id, epoch, owner_label, capability_sha256, acquired_at, expires_at)
  VALUES (p_run, nxt, p_label, sha256(tok), now(), now() + p_ttl);
  RETURN encode(tok, 'hex');      -- the ONLY time the raw token leaves the database
END $fn$;
```

`owner_label` is **operational display only** — a human-readable hostname or process tag. It is not
consulted by any guard, and §7.1a's retraction below is why. Authority is the capability alone.

**Ordering, because `state = 'running'` constrains it.** The scheduler finalises the manifest, transitions
`queued → running` (§7.1's trigger requires the final manifest), and *then* acquires the lease. Recovery
finds the run already `running`, so the same precondition holds. A terminal run can never be leased, and
therefore never written — the lease guard and the terminal freeze now agree instead of overlapping.

Verified as the worker role: a `queued` run is **refused** with `run 1 is queued, not running: no lease
may be acquired`; `completed` and `aborted` are **refused** identically; a `running` run is **leased**,
returning a 64-character hex token; and a second live lease on it is **refused**.

Every fenced write becomes a `SECURITY DEFINER` procedure taking the capability, verifying
`sha256(decode(capability,'hex')) = capability_sha256` on the current lease under its `FOR SHARE` lock,
and only then writing. The privilege grants are the other half:

#### Three roles, and what each may do

Revision 2.3 revoked lease acquisition from `edgewise_app` and never said **who may acquire one**. There
are three roles, and the separation is the point. **Revision 2.11:** `edgewise_app` exists from `0005`;
`edgewise_worker` is created by MR-A's `0017`; `edgewise_owner` and the transfer of ownership to it are
MR-C's. Until MR-C, the definer functions and the tables share the **migration role** as owner, which
satisfies the same requirement — a definer function executes as an owner that holds the tables:

| Role | Login | May |
| --- | --- | --- |
| `edgewise_owner` | **no** | owns the schema, the tables and every `SECURITY DEFINER` function; used only by migrations |
| `edgewise_app` | yes | the API and dashboard: `SELECT`, plus the ordinary live-path writes. **No** lease acquisition, **no** spend procedure, **no** write to any fenced table |
| `edgewise_worker` | yes | the scheduler and run workers: `EXECUTE` on `acquire_run_lease` and the fenced procedures. **No** direct write to any fenced table either |

```sql
-- the definer functions and the tables share an owner, which is REQUIRED: a SECURITY DEFINER
-- function executes as its owner, so an owner without privileges on the tables fails at run
-- time with "permission denied for table backtest_runs" -- verified, and the reason the owner
-- role is the migration role rather than a bare role created for the purpose.
ALTER FUNCTION acquire_run_lease(bigint,text,interval) OWNER TO edgewise_owner;

-- neither application role may create objects, so neither can shadow a function's search path
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, edgewise_app, edgewise_worker;

-- the capability digest is unreadable; the rest of the lease is not
REVOKE SELECT ON run_leases FROM edgewise_app, edgewise_worker;
GRANT SELECT (run_id, epoch, owner_label, acquired_at, expires_at, superseded_at)
  ON run_leases TO edgewise_app, edgewise_worker;

-- no direct writes to anything that spends or that a run worker owns
REVOKE INSERT, UPDATE, DELETE ON explanation_jobs, explanation_attempts,
  explanation_attempt_results, budget_ledger, budget_daily_usage, budget_reservations,
  budget_reservation_settlements, run_leases, run_case_inputs, run_case_results,
  backtest_results FROM edgewise_app, edgewise_worker;

-- acquisition is the worker's alone
REVOKE EXECUTE ON FUNCTION acquire_run_lease(bigint,text,interval) FROM PUBLIC;
GRANT  EXECUTE ON FUNCTION acquire_run_lease(bigint,text,interval) TO edgewise_worker;
GRANT  EXECUTE ON FUNCTION begin_attempt(...), settle_attempt(...), bind_case(...),
                            transition_run_job(...) TO edgewise_worker;
```

**Every `SECURITY DEFINER` function is hardened the same way**: owned by `edgewise_owner`, declared
`SET search_path = pg_catalog, public` so no caller-controlled schema can precede it, `pg_temp` never in
the path, `EXECUTE` revoked from `PUBLIC` before being granted to one role, and no dynamic SQL built from
an argument. A lint asserts every `SECURITY DEFINER` in the migration tree carries an explicit
`SET search_path` and an owner that is not an application role. Criterion **A-29**.

**How the capability reaches the worker.** It is returned as the result of `acquire_run_lease` over the
worker's own already-authenticated database connection, and that is the only channel:

- it is held **in process memory for the lease's lifetime** and nowhere else — not in a file, an
  environment variable, a config store, a queue message, a response body or a metric label;
- it is **never persisted**: a worker that restarts cannot recover its token and must re-acquire, which
  by design appends a **new epoch** and supersedes the old lease, so losing the token is the same event
  as losing the lease;
- it is **never logged**: the acquisition call site is excluded from statement logging, the value is
  redacted in every exception path, and `__repr__`/`__str__` on the holder returns a fixed placeholder;
- it **never crosses the API boundary**: no route, task payload or admin view accepts or returns it, and
  the `edgewise_app` role cannot obtain one in the first place;
- it **expires** with the lease, so a leaked token is useless past `expires_at` and immediately useless
  once the lease is superseded.

A lint over the worker and migration trees asserts the capability is never formatted into a string, and a
test asserts the superseded epoch's token is refused — which is the structural backstop for all of the
above. Criterion **A-28**.

This is the **same mechanism class as path `90`** — `analysts.is_privileged`, which the application role
also cannot write. Column-level `GRANT SELECT` is what makes the digest unreadable while the rest of the
lease stays visible for operational display.

Verified as the application role: reading `capability_sha256` is **refused** with `permission denied for
table run_leases` while `(run_id, epoch, owner)` reads normally; a **direct** insert into
`explanation_attempts` is **refused** by privilege; `acquire_run_lease` is **refused** with `permission
denied for function`; a **guessed** 32-byte capability is **refused** with `capability does not match the
current lease on run 1`; a **NULL** capability is refused identically; `SET edgewise.worker_id = 'alpha'`
**does not help**; the **holder of the real token** is **accepted**; and an attempt to rebind the job's
epoch directly is **refused** by privilege, so the job's own transition must go through a procedure too.

**What this does and does not stop.** It stops a stale worker, a second scheduler, an operator shell and
any application-role session from writing or spending without the current lease's token, because the
token is 256 random bits returned once and stored only as a digest. It does **not** defend against
anything that can read the live worker's memory, its environment or a log that echoed the token — so the
capability must never be logged, never appear in an error message, and never be persisted outside the
holder's process. A superuser or the table's owner is likewise outside this boundary, as with every
privilege-based control in the system. Criterion **A-28**, paths `144`–`149`.

**The epoch fence remains**, and is now the cheaper of the two checks rather than the only one: a
superseded epoch is refused before the capability is even compared.

**One finding that changed the implementation.** The first version of this function selected the job id
with a `CASE` *expression* over `TG_TABLE_NAME`. PL/pgSQL plans an expression whole, so
`NEW.reservation_id` was resolved even on tables that have no such column, and **every** insert failed
with `record "new" has no field "reservation_id"` — including the acceptance cases, which is how it was
caught. An `IF` **statement** compiles each branch lazily and works. One function may serve tables with
different key columns only through branching statements, never a branching expression.

Verified under the current epoch, by the **capability holder**: attempt, reservation, result, settlement
and the job transition to `done` are **all five accepted**. After the first holder's lease is superseded
and a second holder acquires epoch 2: attempt initiation, reservation creation, attempt result and
settlement are **each refused** naming the table; the job transition is **refused** on the epoch; the
first holder's attempt to rebind the job to epoch 2 is **refused** — under the capability design by
privilege, since no application role may UPDATE `explanation_jobs` at all; a **guessed** capability is
refused; the **current holder** rebinds and proceeds; and a **live** job completes untouched, holding no
capability of any kind.

#### The run lifecycle is a trigger, not prose

Revision 2.0 described the lifecycle in sentences; 2.4 described the trigger in sentences. **Revision 2.9
writes it out**, because a function body nobody can extract is not something the DDL-as-written gate
(§15, item 11) can check — which is how the lease defect below survived two rounds of review.

```
queued  -> running    only with a FINAL input manifest
queued  -> aborted
running -> completed | partial | failed    only with NO current lease
```

```sql
CREATE FUNCTION run_lifecycle() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE final_ok boolean; held bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal AND OLD.state <> 'aborted' THEN
      RAISE EXCEPTION 'terminal run % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NOT OLD.disposable THEN
      RAISE EXCEPTION 'run % is not disposable', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'run % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT ((OLD.state, NEW.state) IN (('queued','running'), ('queued','aborted'),
            ('running','completed'), ('running','partial'), ('running','failed'))) THEN
      RAISE EXCEPTION 'illegal run transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state IN ('running','completed','partial','failed') THEN
      SELECT is_final INTO final_ok FROM run_input_manifests WHERE run_id = NEW.id FOR SHARE;
      IF final_ok IS NOT TRUE THEN
        RAISE EXCEPTION 'run % cannot enter % without a final input manifest', NEW.id, NEW.state
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
    IF NEW.state IN ('completed','partial','failed','aborted') THEN
      SELECT epoch INTO held FROM run_leases
        WHERE run_id = NEW.id AND superseded_at IS NULL FOR UPDATE;
      IF held IS NOT NULL THEN
        RAISE EXCEPTION 'run % still holds lease epoch %: supersede it before terminalizing',
          NEW.id, held USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_run_lifecycle BEFORE UPDATE OR DELETE ON backtest_runs
  FOR EACH ROW EXECUTE FUNCTION run_lifecycle();
```

Nothing else is legal, a terminal run rejects **UPDATE and DELETE**, and a non-terminal run may be
deleted only when `disposable` is explicitly true. The manifest precondition reads
`run_input_manifests.is_final` under `FOR SHARE`, for the same reason the fence does.

A second trigger freezes the manifest: once `is_final`, the hash, the freeze time and the run identity are
immutable, `is_final` cannot return to false, and the row cannot be deleted.

#### Terminalization supersedes the lease, atomically

The lifecycle trigger refuses a terminal transition while a lease is current, so **something must
supersede it**, under the lease's own lock, in the same transaction as the transition. That is
`terminalize_run`, and like every other spend-or-state procedure it is capability-guarded (§7.1a):

```sql
CREATE FUNCTION terminalize_run(p_run bigint, p_capability text, p_state text, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur_epoch bigint; cur_hash bytea; final_ok boolean; unsettled int; st text;
BEGIN
  IF p_state NOT IN ('completed','partial','failed') THEN
    RAISE EXCEPTION 'terminalize_run handles completed/partial/failed, not %', p_state
      USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;              -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT is_final INTO final_ok                                                     -- 2. manifest
    FROM run_input_manifests WHERE run_id = p_run FOR SHARE;
  IF final_ok IS NOT TRUE THEN
    RAISE EXCEPTION 'run % has no final input manifest', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT epoch, capability_sha256 INTO cur_epoch, cur_hash FROM run_leases           -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL FOR UPDATE;
  IF cur_epoch IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_capability IS NULL OR p_capability !~ '^[0-9a-f]{64}$'
     OR sha256(decode(p_capability, 'hex')) <> cur_hash THEN
    RAISE EXCEPTION 'capability does not match the current lease on run %', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_state = 'completed' THEN                              -- PROC-02, scoped to THIS run
    SELECT count(*) INTO unsettled FROM run_case_inputs i
      WHERE i.run_id = p_run
        AND NOT EXISTS (SELECT 1 FROM run_case_results r
                         WHERE r.run_id = i.run_id AND r.case_key = i.case_key);
    IF unsettled > 0 THEN
      RAISE EXCEPTION 'run % has % unsettled case(s): it may be partial, not completed',
        p_run, unsettled USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  END IF;
  UPDATE run_leases SET superseded_at = now() WHERE run_id = p_run AND epoch = cur_epoch;  -- 4.
  UPDATE backtest_runs SET state = p_state, settled_at = now(),                             -- 5.
    failure_reason = CASE WHEN p_state = 'failed' THEN coalesce(p_reason, 'failed') END
   WHERE id = p_run;
END $fn$;
```

**Step order is deliberate.** Superseding before transitioning means the dangerous interval — a worker
writing while the run is being settled — is closed by the fence from step 4 onward, and the lifecycle
trigger in step 5 then finds no lease and permits the transition. The reverse order would leave the run
terminal with a live lease, which the trigger refuses anyway, so the procedure cannot be written the
wrong way round and still work.

### 7.1b One global lock order

Two procedures taking the same two rows in opposite orders is a deadlock, and revision 2.9 shipped
exactly that: `acquire_run_lease` locks `backtest_runs` then the lease, `terminalize_run` locked the lease
then `backtest_runs`. **Reproduced**: with the 2.9 body holding the lease and waiting for the run while a
concurrent acquisition held the run and waited for the lease, PostgreSQL aborted one with `ERROR:
deadlock detected`.

Every procedure and trigger that touches more than one of these relations takes them in **one order**:

```
backtest_runs  ->  run_input_manifests  ->  run_leases  ->  (run_case_inputs, run_case_results,
                                                             backtest_results)
```

It is chosen to match the shape the data already has — a run owns a manifest, a manifest-complete run
owns leases, a lease owns the rows written under it — so the order is memorable rather than arbitrary,
which matters because it has to be obeyed by hand. It holds for:

| Procedure or trigger | Takes |
| --- | --- |
| `acquire_run_lease` | run `FOR UPDATE`, then the lease |
| `terminalize_run` | run `FOR UPDATE`, manifest `FOR SHARE`, then the lease `FOR UPDATE` |
| recovery | run `FOR UPDATE`, then the lease `FOR UPDATE` |
| `run_lifecycle` trigger | the run row is already locked by the UPDATE that fired it, then manifest `FOR SHARE`, then the lease `FOR UPDATE` |
| `fence_current_lease` | the lease alone, `FOR SHARE` — a single resource, so it cannot contribute a cycle |

**`backtest_runs` being first is what makes the whole thing safe**, because it is the one row every path
needs: whoever takes it serialises everything else behind it. A lint over the migration tree asserts no
function locks `run_leases` before `backtest_runs`. Criterion **A-48**.

Verified under the same interleaving that deadlocked the 2.9 body: **zero deadlocks**. The two
transactions serialised, A's terminalization committed, B's acquisition was **refused** with `run 4 is
completed, not running: no lease may be acquired`, and the final state is `completed` with **0 live
leases** and re-acquisition still refused.

**Recovery is the non-terminal sibling** and shares step 1: both lock the current lease and stamp
`superseded_at`. Recovery then appends `epoch + 1` for a new owner; terminalization appends nothing,
because no further work is permitted. A run therefore ends with every lease superseded and `acquire_run_lease`
refusing on `state <> 'running'`, so **a terminal run has no current lease and can never get one**.

Verified: Run A with every case settled **completes** even while Run B has an unsettled case, and Run B
is still refused `completed` for its **own** unsettled case while `partial` is accepted — the cross-run
leak is closed. A terminal transition while the lease is current is **refused** (`run 4 still holds lease
epoch 1: supersede it before terminalizing`); `terminalize_run` with a **guessed** capability and with
**none** are each refused; the holder's call **supersedes the lease and sets the run `completed` with
`settled_at`** in one transaction; the invariant query *terminal runs holding a current lease* returns
**0**; a stale worker's case-input and case-result writes afterwards are **both refused** with `run 4
holds no current lease`; re-acquiring a lease is **refused** on `state <> 'running'`; terminalizing twice
is **refused**; `completed` with one unsettled case is **refused** while `partial` is **accepted** and
supersedes the lease; and the epoch-1 case inputs **survive**.

**And the sweep is unblocked.** After terminalization the §8.2 liveness predicate reports `live_leases =
0` and `running_runs = 0`, so a fully settled run no longer prevents artifact cleanup. Criterion
**A-47**.

Verified: `queued → running` is **refused** with no manifest and **again refused** with a
non-final one, then **accepted** once the manifest is final; `running → queued` is **refused** as an
illegal transition; rewriting, unfinalizing and deleting a final manifest are all **refused**;
`running → completed` is **accepted**, after which an unrelated `UPDATE` and a `DELETE` are both
**refused** while the case results **survive**; and a queued run is **refused** deletion until
`disposable` is set, then **accepted**.

Verified: a result under the current epoch is **accepted**; recovery supersedes epoch 1 and appends epoch
2 with **the earlier result surviving** and still citing epoch 1; the old worker's write under epoch 1 is
**refused by the fence**; the new worker's write under epoch 2 is **accepted**; a second current lease is
**refused**; re-superseding, deleting and rewriting a lease identity are all **refused**; a zero
denominator with a value is **refused** while one with a NULL value is **accepted**.

**Terminal retention.** Results and case inputs are retained for a settled run whatever its terminal
state, including `failed` and `aborted` — PROC-02 requires earlier completed results to be left
unchanged, and a failed run's partial evidence is what diagnoses it. They are append-only; a correction is
a **new run**, per REP-03's "corrections shall create a new version".

### 7.2 Completion is earned

PROC-02:

> PROC-02 — A backtest shall be marked completed only after all included detection and explanation
> processing has completed and its aggregate results have been durably stored. If processing or a
> provider fails during evaluation, EDGEWISE shall record the run as failed or explicitly partial where
> storage is available, keep partial output out of completed-run aggregates, and leave earlier completed
> results unchanged.

Enforced by an entry precondition on `completed`, by trigger under the run's lock: every case has a
settled explanation job, aggregates are stored, and **a run with any unsettled job cannot be
`completed`** — it becomes `partial`. `partial` output is excluded from completed-run aggregates by the
reader, and a test asserts that.

PROC-06's pre-flight validation — period, market scope, eligible observations exist, dataset
compatibility — is checked **before** the run enters cost-incurring processing, which is the whole point:

> PROC-06 — … Invalid requests shall be rejected before a run enters cost-incurring processing.

### 7.3 Datasets freeze, and labels never reach the pipeline

```sql
CREATE TABLE eval_datasets (
  id              bigserial PRIMARY KEY,
  slug            text NOT NULL UNIQUE CHECK (btrim(slug) <> ''),
  state           text NOT NULL CHECK (state IN ('draft','frozen')),
  is_frozen       boolean GENERATED ALWAYS AS (state = 'frozen') STORED,
  created_by      bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  created_at      timestamptz NOT NULL,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  case_method     text NOT NULL CHECK (btrim(case_method) <> ''),
  UNIQUE (id, is_frozen),
  CONSTRAINT eval_datasets_frozen_fields
    CHECK ((state = 'frozen') = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

CREATE TABLE eval_cases (
  dataset_id     bigint NOT NULL REFERENCES eval_datasets(id) ON DELETE RESTRICT,
  case_key       text   NOT NULL,
  discrepancy_id bigint NOT NULL REFERENCES discrepancies(id) ON DELETE RESTRICT,
  reference      text   NOT NULL CHECK (reference IN
                   ('information_driven','liquidity_driven','stale_pricing','unresolved','ambiguous')),
  rationale      text   NOT NULL CHECK (btrim(rationale) <> ''),
  evidence_ref   text   NOT NULL CHECK (btrim(evidence_ref) <> ''),
  labelled_at    timestamptz NOT NULL,
  labeller_id    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  case_version   text   NOT NULL CHECK (btrim(case_version) <> ''),
  episode_id     bigint NOT NULL,
  episode_revision int  NOT NULL,
  PRIMARY KEY (dataset_id, case_key),
  UNIQUE (dataset_id, discrepancy_id),
  CONSTRAINT eval_cases_key_is_the_discrepancy CHECK (case_key = discrepancy_id::text),
  -- the case's episode revision is its discrepancy's, never asserted by the caller
  CONSTRAINT eval_cases_episode_provenance FOREIGN KEY (discrepancy_id, episode_id, episode_revision)
    REFERENCES discrepancies (id, episode_id, episode_revision) ON DELETE RESTRICT,
  -- one case per episode revision: a run binds one job per revision (revision 2.12, row 18)
  CONSTRAINT eval_cases_one_case_per_episode_revision UNIQUE (dataset_id, episode_id, episode_revision)
);
```

IN-04 requires every field above, plus: "The system shall verify compatibility before matching a frozen
dataset to a run, and **shall exclude reference labels from explanation-generation input**."

That exclusion is a **hard boundary, not a convention**: the explanation pipeline's input assembly has no
access path to `eval_cases`, and criterion **C-7** is a structural test — the module that builds prompt
input must not import or query the dataset tables, by the same device as the `test_api_has_no_write_path`
meta-test already in the repository.

`ambiguous` is a distinct reference value from `unresolved`, because EVAL-04 reports a
**reference-ambiguity rate** separately:

> EVAL-04 — Reference-ambiguity rate shall equal unresolved/ambiguous reference cases divided by all
> held-out reference cases. Each metric shall report its numerator, denominator and metric-method version…

A frozen dataset is immutable: `draft → frozen` is one-way, and `eval_cases` of a frozen dataset reject
UPDATE, DELETE and INSERT.

### 7.4 Analytics

`GET /api/analytics` serves aggregate attribution coverage, discrepancy frequency and trends, with
explanation-accuracy and reference-ambiguity **only where compatible reference data exist**, each metric
carrying its numerator, denominator and method version. OUT-03's rule is the same one already
implemented for feed health: a metric that cannot be computed is **unavailable with its reason**, never
zero. Criterion **C-8**, including the no-completed-runs case, where discrepancy trends still display and
evaluation-derived metrics read unavailable.

---

## 8 B19 — the read-contract amendment

| Field | Now | Wave 4 |
| --- | --- | --- |
| `ExplanationState` | `['not_requested']` | `['not_requested','queued','running','done','failed','deferred']` |
| `attribution` | `{"type": "null"}` | nullable object: `classification`, `confidence`, `narrative`, `evidence[]` with `source_id`, `source_ref`, `available_at` |
| `Classification` | — | `['information_driven','liquidity_driven','stale_pricing','unresolved']` |

Everything moves in **one MR**: OpenAPI, fixtures, `scripts/check_contract.py`, the API reader models,
the frontend types and the rendering tests. A contract change whose fixtures lag is how a reader swap
passes its own test and breaks the UI — the lesson from B15 and B18.

### 8.1 The operation boundary, lint-enforced

Of the **14** stub operations, Wave 4 implements **9** and leaves **exactly 5** at `501`:

| Implemented in Wave 4 | Remains `501` (Phase 12 / Wave 5) |
| --- | --- |
| `GET /api/analytics` | `GET /api/config` |
| `GET /api/backtests` | `PUT /api/config` |
| `POST /api/backtests` | `GET /api/exports/{run_id}.csv` |
| `GET /api/backtests/{id}` | `GET /api/prefs` |
| `GET /api/eval-datasets` | `PUT /api/prefs` |
| `POST /api/eval-datasets` | |
| `GET /api/eval-datasets/{id}` | |
| `POST /api/eval-datasets/{id}/freeze` | |
| `GET /api/eval-datasets/{id}/packet` | |

**Export, configuration write, preferences and notifications are out of scope** and their routes stay
`501`. Criterion **D-3** is a lint asserting **exactly those five** still answer `501` — in both
directions, so neither an accidental implementation nor an accidental regression passes.

---

### 8.2 The payload store, which no foreign key reaches

Everything in §4.3 and §5.2 that says "retained" depends on a store **outside PostgreSQL**:
`PayloadStore`, rooted on the filesystem, keyed `sha256:<hex>`. The database holds references. Nothing
in the database can enforce that the object exists, so the guarantee has to come from three places — the
write ordering at the call site, the orphan sweep's reference inventory, and a drill that reads the bytes
back. Revision 2.7 asserted the result without specifying any of them.

#### The inventory is incomplete today, and the sweep deletes evidence

`sweep_orphans()` at `src/backend/app/ingest/payload_store.py:181` builds its referenced set from
**one** column:

```python
referenced = {r[0] for r in conn.execute("SELECT payload_ref FROM poll_responses").fetchall()}
```

Every other reference is invisible to it, so every blob only those columns reference is deleted once it
passes `min_age`. After `0017` that would be the Wave 4 request packets and response artifacts. **And it is
already wrong before Wave 4.**

`poll_attempt_results.response_payload_ref` was added by `0012_http_response_evidence` and
`capture_worker._write_result` stores a blob for it — its own comment says *"the write-once blob precedes
the append-only result row, **including for HTTP errors**"*. A `poll_responses` row is written only for
a successful capture (`capture.py:119` refuses the insert when the outcome is not `ok`), so for an HTTP
error the **only** reference to that blob is the column the sweep does not consult. The sweep therefore
deletes exactly the HTTP-response evidence that `0012` exists to preserve. This is a **defect in merged
Wave 2 code**, found by following the Wave 4 gap one table further, and it is recorded as a Wave 4
cleanup rather than left for someone to discover from a missing file.

The inventory is **five** sources, not the four the review listed:

| Table | Column | From |
| --- | --- | --- |
| `poll_responses` | `payload_ref` | `0003_raw_capture` |
| `poll_attempt_results` | `response_payload_ref` | `0012_http_response_evidence` — **missing today** |
| `evidence_items` | `payload_ref` | `0017`, §5.2 |
| `explanation_request_packets` | `payload_ref` | `0017`, §4.3 |
| `llm_response_artifacts` | `payload_ref` | `0017`, §4.3 |

Verified: against a schema holding all five, the current inventory protects **1** reference and leaves
**4** unprotected, listed by digest.

**Revision 2.11 splits this between two MRs (§2.2, decision 4).** MR-A must not ship blobs the current
sweeper deletes, so **MR-A adds its own three sources** — `evidence_items`, `explanation_request_packets`,
`llm_response_artifacts` — to `sweep_orphans()`'s referenced set, with a test that a blob referenced only
from each survives a sweep past `min_age`. Everything else in this section stays with **MR-D**: the
`poll_attempt_results.response_payload_ref` repair (a Wave 2 defect, named as such), the catalog
meta-test over reference-shaped columns, the widened liveness gate and the five-source restore drill.
Between MR-A's merge and MR-D's, the inventory is four sources, and the one missing is the pre-existing
Wave 2 defect — not anything MR-A introduced.

#### The inventory cannot be a literal, so it is catalog-checked

A hand-maintained tuple is a list someone forgets to extend — which is how the `0012` column was lost.
`PAYLOAD_REF_SOURCES` stays an explicit declaration in code, because the sweep must not silently widen
itself, and a **meta-test reconciles it against the catalog** in both directions:

```sql
-- every reference-shaped column must be REGISTERED
SELECT c.table_name, c.column_name FROM information_schema.columns c
LEFT JOIN registered r ON r.t = c.table_name AND r.c = c.column_name
WHERE c.table_schema = 'public'
  AND (c.column_name = 'payload_ref' OR c.column_name LIKE '%\_payload\_ref')
  AND r.t IS NULL;

-- and every registered column must still EXIST
SELECT r.t, r.c FROM registered r
LEFT JOIN information_schema.columns c
  ON c.table_schema = 'public' AND c.table_name = r.t AND c.column_name = r.c
WHERE c.column_name IS NULL;
```

Both must return nothing. This is the `test_integrity_registry` device — a catalog sweep against a
declared allowlist — applied to payload references. Verified: adding a `future_artifacts.payload_ref`
table is reported **UNREGISTERED** immediately, and a registered column that no longer exists is reported
**REGISTERED BUT ABSENT**. Criterion **A-43**.

#### The liveness gate, and what actually protects the write window

The sweep currently refuses only while a **capture session** is active, closing or draining. The Wave 4
hazard is wider: a blob is unreferenced between `PayloadStore.put()` and the commit of the row that
references it, and that window now also belongs to the explanation pipeline. The sweep refuses while
**any** of these holds:

```sql
collection_sessions  with state IN ('active','closing','draining')
explanation_jobs     with state = 'running'
explanation_attempts with no explanation_attempt_results row        -- a call in flight
budget_reservations  with no budget_reservation_settlements row     -- a spend in flight
run_leases           with superseded_at IS NULL                     -- a run worker holds a lease
```

**But the liveness gate is the belt, not the mechanism.** The real protection is `min_age`: a blob
younger than it is never swept, whatever the inventory says, so any put-then-commit window shorter than
`min_age` is safe even if the gate were bypassed. Saying so plainly matters, because the liveness gate
can only see what has already committed — a worker that has called `put()` and not yet inserted anything
is invisible to every query above. The two guards cover different failure modes and the record should not
pretend either is sufficient alone.

Verified: with one `explanation_attempts` row and no result, the predicate reports
`unsettled_attempts = 1` and `running_jobs = 1`, so the sweep refuses; once the result is written and the
job settles, both are zero and the store is quiescent. Criterion **A-44**.

#### The call-site invariant, stated honestly

This is the discipline `capture.py:119` already documents, and it extends unchanged to Wave 4:

1. **write and fsync the bytes** with `PayloadStore.put()`, which returns a `StoredPayload` carrying the
   digest and the ref;
2. **insert the metadata row and the attempt or result only from that returned value** — never from a
   digest computed separately, so the reference cannot describe bytes that were not stored;
3. **on rollback, an age-protected orphan is left behind.** That is the intended outcome, not a leak: the
   blob is unreferenced, younger than `min_age`, and collected by a later sweep;
4. **never write a reference before the blob exists.** The converse ordering would commit a reference to
   bytes that may never be written, which is the one failure the store cannot recover from.

So the honest statement of the guarantee is: *a committed reference always had its bytes written and
fsynced first; the bytes remain unless a sweep with an incomplete inventory removes them; and the restore
drill is what proves no sweep has.* Criterion **A-45**.

#### The restore drill covers all five sources

The Wave 2 drill re-read raw provider responses. It now walks **every** registered reference column,
reads each object, and re-computes SHA-256 against the digest the reference encodes — which, because
`payload_ref` is `'sha256:' || encode(digest,'hex')`, is a self-check needing no second column. A missing
object and a digest mismatch are distinct, named failures. Criterion **A-46**, and it is the only check
in this record that detects a blob the sweep should not have deleted.

---

## 9 Integrity paths added

Wave 3 ended at path **73**.

| Path | Operation refused | Mechanism | Race |
| --- | --- | --- | --- |
| `74` | a **second live** `explanation_jobs` row for one `(episode_id, episode_revision)` | CONSTRAINT (partial unique index) | no |
| `75` | an `explanations` row for a job that is not `done` | CONSTRAINT (composite FK) | no |
| `76` | a `deferred` job with no `defer_reason`, or an unlisted reason | CONSTRAINT | no |
| `77` | an `unresolved` classification with a confidence, or a supported one without | CONSTRAINT | no |
| `78` | UPDATE/DELETE `explanation_attempts` | TRIGGER (append-only) | no |
| `79` | a historical job with no `run_cutoff_at`, or a live job **with** one; and any job with no `cutoff_at` at all | CONSTRAINT | no |
| `80` | an `evidence_snapshot_items` row whose `available_at` exceeds its snapshot's `cutoff_at` | CONSTRAINT | no |
| `81` | an `evidence_snapshot_items` row **understating** an item's `available_at` | CONSTRAINT (composite FK) | no |
| `82` | UPDATE/DELETE a **bound** `evidence_snapshots` row | TRIGGER (bind-gated) | **yes** |
| `83` | INSERT/UPDATE/DELETE items of a **bound** snapshot | TRIGGER | **yes** |
| `84` | a `run_input_sessions` row pinning a derivation that is not `complete` | CONSTRAINT (composite FK) | no |
| `85` | mark a run `completed` while any case's explanation job is unsettled | TRIGGER (entry predicate) | **yes** |
| `86` | UPDATE/DELETE `eval_cases` of a **frozen** dataset, or INSERT into one | TRIGGER | no |
| `87` | `frozen → draft` on an `eval_datasets` row | TRIGGER (one-way) | no |
| `88` | a privileged `analysts` row that is not an **active human** | CONSTRAINT | no |
| `89` | a second `analysts` row for one `clerk_user_id` or one `system_key`, or a **second system analyst** | CONSTRAINT (UNIQUE, partial unique index) | no |
| `90` | INSERT/UPDATE/DELETE `analysts.is_privileged` as the application role | PRIVILEGE | no |
| `91` | INSERT/UPDATE/DELETE `run_leases` other than appending an epoch or superseding the current one | TRIGGER (append-only) | no |
| `92` | reserve against a `budget_ledger` row beyond its cap, or beyond its daily-call ceiling | CONSTRAINT under row lock | **yes** |
| `93` | bind a snapshot whose `cutoff_at` differs from its job's | CONSTRAINT (paired composite FK) | no |
| `94` | bind a second snapshot to one job | CONSTRAINT (primary key) | no |
| `95` | commit an explanation citing a snapshot **not bound** to that job | CONSTRAINT (composite FK) | no |
| `96` | a historical job whose `cutoff_at` is after its run's `cutoff_at` | CONSTRAINT | no |
| `97` | pin a **complete derivation of an unsealed session** | CONSTRAINT (composite FK) | no |
| `98` | a **second current** `run_leases` row for one run | CONSTRAINT (partial unique index) | no |
| `99` | supersede an already superseded lease | TRIGGER | no |
| `100` | write a `backtest_results` row under an epoch that is **not the current lease** | TRIGGER (fence under the lease lock) | **yes** |
| `101` | a `backtest_results` row with a zero or absent denominator and a non-null value | CONSTRAINT | no |
| `102` | a `run_case_inputs` row whose case cutoff is after its run's cutoff, or whose snapshot carries a cutoff other than the case's (revision 2.12: each case keeps its own cutoff) | CONSTRAINT (CHECK and paired composite FK) | no |
| `103` | an `explanation_attempt_results` row for an attempt that does not exist | CONSTRAINT (composite FK) | no |
| `104` | a **second** result for one attempt | CONSTRAINT (primary key) | no |
| `105` | a `budget_reservations` row whose amount disagrees with its attempt's reserved estimate | CONSTRAINT (composite FK) | no |
| `106` | a **second** reservation for one attempt | CONSTRAINT | no |
| `107` | a `reclaimed` settlement releasing less than it reserved, or a settlement claiming an amount the reservation does not have | CONSTRAINT | no |
| `108` | a **second** settlement for one reservation | CONSTRAINT (primary key) | no |
| `109` | a second `system`-scope `budget_ledger` row, or a second account ledger for one analyst | CONSTRAINT (partial unique index) | no |
| `110` | an `explanation_jobs` row whose **system** budget slot names an **account** ledger, or the converse | CONSTRAINT (composite FK on a constant generated column) | no |
| `111` | reserve beyond the **per-account** cap while the system ledger has room | CONSTRAINT under row lock | **yes** |
| `112` | a `run_case_inputs` row citing an `explanation_jobs` row that belongs to **another run** | CONSTRAINT (composite FK) | no |
| `113` | a `run_case_inputs` row whose snapshot is **not the job's bound snapshot** | CONSTRAINT (composite FK) | no |
| `114` | a **second** case bound to one job within a run | CONSTRAINT | no |
| `115` | a `run_case_results` row for a run/case/job/snapshot identity that was never **bound** | CONSTRAINT (four-column composite FK) | no |
| `116` | a `run_case_inputs` or `run_case_results` row under an epoch that is **not the current lease** | TRIGGER (shared fence) | **yes** |
| `117` | a **run-scoped `explanation_jobs` row** created under a non-current epoch | TRIGGER (shared fence) | **yes** |
| `118` | an `explanation_jobs` row whose declared `run_cutoff_at` disagrees with its run's `cutoff_at` | CONSTRAINT (composite FK) | no |
| `119` | `queued → running`, or any terminal transition, **without a final input manifest** | TRIGGER (entry predicate under the manifest's lock) | **yes** |
| `120` | any `backtest_runs` transition outside the declared lifecycle | TRIGGER (state machine) | no |
| `121` | UPDATE or DELETE of a **terminal** run | TRIGGER (terminal freeze) | no |
| `122` | DELETE of a run that is not explicitly `disposable` | TRIGGER | no |
| `123` | rewrite, unfinalize or delete of a **final** `run_input_manifests` row | TRIGGER (close-gated) | no |
| `124` | a settlement whose `ledger_charge_cents` **exceeds** the reservation it settles | CONSTRAINT | no |
| `125` | an `explanation_attempt_results` row whose `provider_reported_cents` is not the figure its stored usage and rates derive | CONSTRAINT | no |
| `126` | a result priced with rates that are **not** its `price_ref`'s rates | CONSTRAINT (composite FK) | no |
| `127` | a result priced with a **different `price_ref`** than its attempt reserved under | CONSTRAINT (composite FK) | no |
| `128` | UPDATE/DELETE an `llm_prices` row | TRIGGER (append-only) | no |
| `129` | a `budget_daily_usage` increment past that day's `calls_cap` | CONSTRAINT under row lock | **yes** |
| `130` | a second `budget_daily_usage` row for one `(budget_ref, utc_date)` | CONSTRAINT (primary key) | **yes** |
| `131` | **attempt initiation** on a run-scoped job under a lost lease | TRIGGER (fence through the job) | **yes** |
| `132` | **reservation creation** on a run-scoped job under a lost lease | TRIGGER (fence through the job) | **yes** |
| `133` | an **attempt result** or a **settlement** on a run-scoped job under a lost lease | TRIGGER (fence through the job) | **yes** |
| `134` | a run-scoped **job state transition** under a lost lease | TRIGGER (fence) | **yes** |
| `135` | any fenced write by a worker that is **not the current lease's owner**, or by an unidentified process | TRIGGER (owner comparison under the lease lock) | **yes** |
| `136` | INSERT, UPDATE or DELETE of `run_input_sessions` once its manifest is **final** | TRIGGER (close-gated) | **yes** |
| `137` | moving a `run_input_sessions` row **out of** a final manifest | TRIGGER | no |
| `138` | an `explanation_attempts` row whose `reserved_cents` is **not** the bound its own columns derive — too small **or** too large | CONSTRAINT | no |
| `139` | an attempt whose `provider`/`model_id` disagree with its `price_ref`'s row | CONSTRAINT (composite FK) | no |
| `140` | an attempt whose rates are not that `price_ref`'s rates | CONSTRAINT (composite FK) | no |
| `141` | an attempt whose `input_tokens_counted` is **not the recorded count of its packet** under its tokenizer, or whose packet was never counted | CONSTRAINT (composite FK) | no |
| `142` | a result whose `reasoning_tokens` exceed its `output_tokens` | CONSTRAINT | no |
| `143` | a result **mislabelled** against its own figures: `ok` while the provider's cost exceeds the reservation, or `over_bound` while it does not | CONSTRAINT | no |
| `144` | **reading `run_leases.capability_sha256`** as the application role | PRIVILEGE (column-level) | no |
| `145` | a **direct** INSERT/UPDATE/DELETE on any fenced table as the application role | PRIVILEGE | no |
| `146` | **executing `acquire_run_lease`** as the application role | PRIVILEGE | no |
| `147` | a fenced procedure called with a **guessed or absent capability** | PROCEDURE (digest comparison under the lease lock) | **yes** |
| `148` | a fenced procedure called with a **superseded epoch's** capability | PROCEDURE | **yes** |
| `149` | UPDATE of `explanation_jobs` as the application role (the epoch and state must go through a procedure) | PRIVILEGE | no |
| `150` | a `capped` settlement with no `note`, with a charge other than the reservation, or with the provider's figure **relabelled** as the charge | CONSTRAINT | no |
| `151` | a `settled` settlement whose charge is not the provider's reported figure, or a `reclaimed` one carrying a provider figure | CONSTRAINT | no |
| `152` | a settlement whose `provider_reported_cents` is not the figure on its attempt's result | CONSTRAINT (composite FK) | no |
| `153` | a `budget_reservations` row against a ledger whose `fault_state` is not `none` | TRIGGER (under the ledger's lock) | **yes** |
| `154` | an `explanation_attempt_results` row **labelled `ok` while the provider's figure exceeds the reservation**, or labelled `over_bound` when it does not | CONSTRAINT | no |
| `155` | an `explanations` row for an attempt whose result is `over_bound` | CONSTRAINT (composite FK on `is_ok`) | no |
| `156` | acquiring a lease on a run that is **not `running`** — `queued` or any terminal state | PROCEDURE (state guard under the run's lock) | **yes** |
| `157` | `acquire_run_lease` executed as `edgewise_app` | PRIVILEGE | no |
| `158` | `CREATE` in the application schema as either application role | PRIVILEGE | no |
| `159` | a direct write to `budget_ledger`, `explanation_jobs` or any fenced table as `edgewise_worker` | PRIVILEGE | no |
| `160` | an `explanation_attempts` row whose `packet_sha256` is **not the packet bound to that job** | CONSTRAINT (composite FK) | no |
| `161` | UPDATE/DELETE an `explanation_job_evidence` row | TRIGGER (append-only) | no |
| `162` | a binding written for a snapshot that is **not frozen** | CONSTRAINT (composite FK on `is_bound`) | no |
| `163` | binding a snapshot whose `cutoff_at` differs from the job's | PROCEDURE (checked under the snapshot's lock) | **yes** |
| `164` | UPDATE/DELETE an `evidence_items` row | TRIGGER (append-only) | no |
| `165` | an `explanation_evidence` row naming an explanation that does not exist, or a snapshot other than that explanation's | CONSTRAINT (composite FK) | no |
| `166` | a citation of an evidence item **absent from that snapshot** | CONSTRAINT (composite FK) | no |
| `167` | a citation **misstating** an item's `available_at`, or citing one later than the job's cutoff | CONSTRAINT (composite FK, then CHECK) | no |
| `168` | UPDATE/DELETE an `explanation_evidence` row | TRIGGER (append-only) | no |
| `169` | an explanation whose `citation_count` does not match its citation rows | TRIGGER (deferred constraint, at COMMIT) | no |
| `170` | a **supported** classification with `citation_count = 0` | CONSTRAINT | no |
| `171` | an `explanation_jobs` transition absent from `explanation_job_transitions` | TRIGGER (matrix lookup) | no |
| `172` | `running → done` with **no `ok` attempt result**, or a `done` job with **no committed explanation** | TRIGGER, then deferred constraint at COMMIT | no |
| `173` | UPDATE or DELETE of a **terminal** job; a retry that does not increment `retry_count`; the retry past its bound | TRIGGER, then CONSTRAINT | no |
| `174` | an `ok` result with no `input_tokens`, `output_tokens` or `provider_reported_cents` | CONSTRAINT | no |
| `175` | binding evidence to a job that is **not `queued`** — running, done, failed or deferred | PROCEDURE (checked under the job's lock) | **yes** |
| `176` | binding a **second** snapshot or packet to a job | PROCEDURE, then CONSTRAINT (primary key) | **yes** |
| `177` | an `explanation_evidence` row added **after** its explanation was committed, breaking the declared count | TRIGGER (deferred constraint on the citation side) | no |
| `178` | citation ordinals that are not **contiguous `1..citation_count`** | TRIGGER (deferred constraint) | no |
| `179` | a citation row for a job with **no committed explanation** | CONSTRAINT (composite FK), and the trigger behind it | no |
| `180` | INSERT/UPDATE/DELETE on `explanations` or `explanation_evidence` as either application role | PRIVILEGE | no |
| `181` | a `retry_count` change on any transition **other than** `running → queued`, with no transition at all, or by more than one | TRIGGER | no |
| `182` | INSERT/UPDATE/DELETE on `explanation_job_transitions` | TRIGGER (append-only), and PRIVILEGE | no |
| `183` | an `explanation_request_packets` row claiming `canonical_bytes = 0`, or any write to its `payload_ref` | CONSTRAINT, and generated column | no |
| `184` | an attempt citing a packet digest whose **bytes were never retained** | CONSTRAINT (composite FK through the binding) | no |
| `185` | UPDATE/DELETE an `explanation_request_packets` or `llm_response_artifacts` row | TRIGGER (append-only) | no |
| `186` | an `ok`, `invalid_output`, `schema_violation`, `citation_invalid` or `over_bound` result with **no retained response artifact** | CONSTRAINT | no |
| `187` | a result reporting token usage with **no retained response artifact** | CONSTRAINT | no |
| `188` | a `timeout` result **carrying** a response artifact | CONSTRAINT | no |
| `189` | a result citing a `response_sha256` with no artifact row | CONSTRAINT (FK) | no |
| `190` | a snapshot whose declared `item_count` disagrees with its membership, on either side of the relation | TRIGGER (deferred constraint, at COMMIT) | no |
| `191` | adding or deleting a snapshot item **without** adjusting `item_count` | TRIGGER (deferred constraint) | no |
| `192` | raising `item_count` with no matching membership change | TRIGGER (deferred constraint) | no |
| `193` | `sweep_orphans()` run while a capture session, a `running` job, an unsettled attempt, an unsettled reservation or a live run lease exists | PROCEDURE (liveness gate) | **yes** |
| `194` | `sweep_orphans()` deleting a blob referenced from **any** registered column, however old | PROCEDURE (five-source inventory) | no |
| `195` | `sweep_orphans()` deleting a blob younger than `min_age`, referenced or not | PROCEDURE (age guard) | no |
| `196` | a reference-shaped column (`payload_ref`, `%_payload_ref`) that is **not registered** in the sweep/restore inventory | META-TEST (catalog sweep) | no |
| `197` | a **registered** reference column that no longer exists in the schema | META-TEST (reverse catalog sweep) | no |
| `198` | `sweep_orphans()` run as the application role | PRIVILEGE | no |
| `199` | a terminal transition on `backtest_runs` while the run **still holds a current lease** | TRIGGER (under the lease's `FOR UPDATE`) | **yes** |
| `200` | `terminalize_run` called with a guessed, absent or superseded-lease capability | PROCEDURE (digest comparison under the lease lock) | **yes** |
| `201` | `terminalize_run` to `completed` with any **unsettled case** (PROC-02), or with a non-final manifest | PROCEDURE | no |
| `202` | `terminalize_run` on a run that is not `running`, including terminalizing twice | PROCEDURE | no |
| `203` | any run-worker write after terminalization | TRIGGER (the fence finds no current lease) | **yes** |
| `204` | `terminalize_run` to `completed` refused because of an **unsettled case in another run** | the scoped PROC-02 predicate — a regression test, not a refusal | no |
| `205` | any procedure or trigger locking `run_leases` **before** `backtest_runs` | LINT over the migration tree | **yes** |
| `206` | an `analysts` row whose `analyst_kind` disagrees with its identity: a `system` analyst with a `clerk_user_id` or without a `system_key`, a `human` one without a `clerk_user_id` or with a `system_key` | CONSTRAINT | no |
| `207` | UPDATE of an analyst's identity (`analyst_kind`, `system_key`, `clerk_user_id`, `created_at`), or DELETE of any analyst | TRIGGER | no |
| `208` | an `explanation_jobs` row **created** in a state other than `queued`, or with a non-zero `retry_count` | TRIGGER | no |
| `209` | any binding, transition, attempt, settlement or commit on a **run-scoped** job without the current lease's capability — before MR-C, with any capability at all | PROCEDURE (`assert_capability`) | no |
| `210` | an `eval_cases` row whose `case_key` is not its `discrepancy_id` | CONSTRAINT | no |
| `211` | a `backtest_runs` row for a dataset that is not frozen | CONSTRAINT (composite FK on `is_frozen`) | no |
| `212` | freezing a dataset whose case count differs from the count the caller was shown, or freezing twice | PROCEDURE (under the dataset's lock) | **yes** |

Paths `210`–`212` are added by revision 2.12. Paths `206`–`209` are added by revision 2.11, and `88`–`90` move with `analysts` into MR-A (§2.2).

`explanation_jobs`, `backtest_runs` and `eval_datasets` each become a state machine in the registry — so
**the meta-test driver extended in Wave 3 must gain three more drivers**, and the omission test from
Wave 3 (E-13) is what proves each is really registered. Criterion **D-5**.

---

## 10 Acceptance criteria

### Track A — explanation pipeline

| # | Criterion | Evidence |
| --- | --- | --- |
| **A-1** | One live job per episode revision; distinct replay jobs permitted (path `74`) | refusal of a second live job **plus** acceptance of two replay jobs and of the live one |
| **A-2** | An explanation cannot exist for a `queued`, `running`, `failed` or **`deferred`** job (path `75`) | four refusals plus the accepted `done` case |
| **A-3** | **`deferred` is never recorded as `unresolved`**: a budget stop yields `state = 'deferred'`, `defer_reason = 'budget_exhausted'`, and **no** `explanations` row | integration test driving the guard to zero remaining budget |
| **A-4** | `unresolved` is a committed result with no confidence, on a `done` job (paths `75`, `77`) | both directions |
| **A-5** | Invalid structured output is **not** committed; the bounded retry policy applies and a terminal failure is `failed`, not `unresolved` (VAL-03) | fixture returning malformed JSON; attempts recorded with `invalid_output` |
| **A-6** | **Replay reads the bound snapshot and performs no evidence query** | socket/query guard over the historical path, as Wave 2 guarded providers |
| **A-7** | The snapshot is **bound before** any inference call | ordering test: the call site refuses an unbound snapshot |
| **A-8** | **Concurrent workers cannot overspend**: the reservation is a locked ledger increment whose cap is a CHECK, and the daily-call ceiling likewise (path `92`) | two-worker race test asserting the second reservation is refused and the ledger shows one call, not two; plus a restart test showing no fresh allowance |
| **A-8b** | A reservation is a **row with amount, expiry and attempt**, settled once against the provider's returned usage; an unsettled reservation past its expiry is reclaimed **at its full amount**, and the reclaimable set is one query (paths `105`–`108`) | pairs on each relation, plus a reclaim test asserting the charged amount equals the reserved amount |
| **A-8c** | **Both halves of RES-01 are enforced**: a system ledger and a per-account ledger, reserved in one transaction in a fixed system-then-account order; the account cap refuses while the system ledger has room; exactly one system ledger exists; a job's system slot cannot name an account ledger (paths `109`–`111`) | the account-cap refusal, the duplicate-system-ledger refusal, the mis-scoped slot refusal, each with its acceptance |
| **A-22** | **An attempt is recordable at initiation**, before any outcome, cost or token count is known; its result is zero-or-one; an attempt with no result is the crashed-mid-call state and is queryable (paths `103`, `104`) | acceptance at initiation, refusal of a second result, and a query showing the unsettled attempt |
| **A-23** | A live job carries a **system-analyst actor** and a replay job the requesting analyst; no job exists without one | NOT NULL plus a test that the live path resolves the system analyst |
| **A-24** | **The provider call is issued only after the attempt-and-reservation transaction commits**: the call site cannot reach the provider while that transaction is open, a refusal anywhere in it means no call, and a run-scoped job cannot begin an attempt at all until MR-C (path `209`) | an ordering test over the call site with a fake provider that records whether the reservation was committed when it was called, plus the fail-closed refusal |
| **A-24b** | Every spend step of a **replay** job — attempt initiation, reservation, result, settlement and job transition — is refused under a lost lease or without the current capability (paths `131`–`135`) | five refusal/acceptance pairs and the unidentified-worker refusal |
| **A-25** | **The budget cannot be made inaccurate by a real call**: the reservation is a conservative bound from `max_tokens` and an immutable `price_ref`; the **ledger charge** never exceeds the reservation; `provider_reported_cents` is derived from the stored usage and rates and is **never capped or relabelled**; a price change is a new `price_ref` (paths `124`–`128`) | the over-settlement refusal, the wrong-cost refusal, the wrong-rate refusal, the price-mismatch refusal, the append-only refusal, each with its acceptance; plus a boundary test settling at the worst case the bound allows and asserting the cap CHECK holds |
| **A-48** | **One global lock order**, `backtest_runs → run_input_manifests → run_leases → the rows written under a lease`, obeyed by every procedure and trigger, with `backtest_runs` first because it is the row every path needs and therefore the point that serialises the rest. Concurrent terminalization and expired-lease acquisition **cannot deadlock**; after serialisation the terminal run has no current lease and re-acquisition is refused (path `205`, and the interleaving under `199`–`203`) | the two-connection interleaving run against **both** orders, showing `ERROR: deadlock detected` under the 2.9 order and zero deadlocks under the global one; plus the lint |
| **A-47** | **A terminal run holds no lease, so it cannot block the sweep.** The lifecycle trigger refuses a terminal transition while a lease is current; `terminalize_run` is capability-guarded and atomically locks the current lease, validates the manifest and PROC-02's settlement precondition, **supersedes the lease, then transitions the run**; afterwards no run-worker write succeeds, no lease can be re-acquired because `acquire_run_lease` requires `state = 'running'`, and the §8.2 liveness predicate reports zero live leases (paths `199`–`203`) | the refusal of a terminal transition with a live lease; guessed/absent capability refusals with the holder's acceptance; the `completed`-with-unsettled-case refusal beside the `partial` acceptance; post-terminalization write refusals; the re-acquire refusal; a sweep-proceeds assertion on a fully settled run; and **a two-run test asserting an unsettled case in one run does not prevent another completing** (path `204`) |
| **A-43** | **The payload-reference inventory is complete and cannot silently shrink.** `sweep_orphans()` and the restore drill resolve **five** sources — `poll_responses.payload_ref`, `poll_attempt_results.response_payload_ref`, `evidence_items.payload_ref`, `explanation_request_packets.payload_ref`, `llm_response_artifacts.payload_ref` — and a meta-test reconciles the declared list against the catalog **in both directions**, so a new `*_payload_ref` column fails the build until registered and a removed one fails too (paths `194`, `196`, `197`) | the five-source sweep test with a blob referenced from each column surviving; the unregistered-column failure; the registered-but-absent failure |
| **A-44** | **The sweep refuses while anything could be mid-write** — a capture session active/closing/draining, a `running` explanation job, an attempt with no result, a reservation with no settlement, or a run lease not superseded — **and** never deletes a blob younger than `min_age`, which is what actually covers the `put()`-to-commit window, since a worker that has written bytes and committed nothing is invisible to every liveness query (paths `193`, `195`, `198`) | the refusal for each of the five liveness conditions, the age-guard test, and the privilege refusal |
| **A-45** | **The call-site ordering is write-then-reference**: `PayloadStore.put()` fsyncs and returns a `StoredPayload`; the metadata row and the attempt or result are inserted **only from that value**; a rollback leaves an age-protected orphan, which is the intended outcome; and no reference is ever written before its blob exists | a rollback test asserting the orphan is present, unreferenced and younger than `min_age`; and a lint asserting no insert of a `payload_ref` is built from a digest computed outside `put()` |
| **A-46** | **The restore drill re-reads and re-hashes every referenced artifact across all five sources**, with a missing object and a digest mismatch reported as distinct named failures. It is the only check in this record that detects a blob a sweep should not have deleted | drill output listing per-source counts, plus induced-failure tests for a deleted object and a corrupted one |
| **A-41** | **The exact request and the exact response are retained, not merely hashed.** The canonical request packet is stored content-addressed with `payload_ref` **generated from** `packet_sha256`, so reference and digest cannot drift; `canonical_bytes > 0`; an attempt cannot cite an unretained packet; and the response artifact is written **before parsing or settlement**, so a malformed or schema-invalid body is retained for inspection. A response-bearing outcome requires its artifact, reported usage requires one, and a `timeout` must not have one (paths `183`–`189`) | re-read-and-re-hash of the retained request bytes against the key; one refusal/acceptance pair per outcome class, including the schema-invalid body and the timeout; and an append-only pair on both artifact tables |
| **A-42** | **`evidence_snapshots.item_count` is reconciled, not asserted**, against `evidence_snapshot_items` at commit, from **both** sides (paths `190`–`192`) | the matching acceptance, the declare-2-with-1 refusal, the add-without-count refusal, the raise-count-alone refusal, the delete-without-count refusal, and the matched-pair acceptance |
| **A-38** | **Binding is a lifecycle rule, not a convention.** `bind_job_evidence` locks the **job** and requires it to be `queued`, unbound and unattempted before locking and freezing the snapshot; it writes only `bound_at`, because `is_bound` is generated; and `coalesce` keeps the first freeze instant (paths `175`, `176`) | the queued acceptance plus refusals for running, failed and already-bound, and a test that the procedure runs at all against the generated column |
| **A-39** | **The citation count cannot drift after commit.** The deferred reconciliation is attached to the **citation** side as well as to `explanations`, asserts the count **and** contiguous ordinals `1..n`, and `commit_explanation` is the only writer because direct DML on both tables is revoked from every application role (paths `177`–`180`) | the post-commit extra-citation refusal, the `{1,3}` refusal with the `{1,2}` acceptance, and per-role privilege refusals |
| **A-40** | **The transition matrix is policy, not data.** It is seeded by the migration and then append-only, with DML revoked from both application roles, so nothing outside a reviewed migration can legalise a transition; and `retry_count` may change **only** on `running → queued` and **only** by one (paths `181`, `182`) | INSERT/UPDATE/DELETE refusals on the matrix, and four refusals plus one acceptance on the retry rule |
| **A-33** | **Citations are persisted and the API reads them.** `explanation_evidence` is append-only, one row per cited item with its ordinal; four composite keys prove the citation names a real explanation, that explanation's snapshot, an item **in** that snapshot, and the item's own `available_at`, with `available_at <= cutoff_at`; `citation_count` is reconciled **at COMMIT**; a supported classification cites at least one item (paths `165`–`170`) | one refusal/acceptance pair per key, the commit-time mismatch refusal, the VAL-05 refusal, and a reader test asserting the evidence panel is served from this relation and not from the model output |
| **A-34** | **Settling is atomic.** One procedure inserts the terminal result, writes the settlement, moves **both** ledgers and raises `fault_state` where needed, with no intermediate commit; a concurrent reservation attempted mid-settle **blocks on the ledger lock and is refused**; the guard locks the ledger rows **unconditionally**, since a predicated `FOR SHARE` locks nothing and lets a reservation through (path `153`) | the two-connection interleaving test asserting zero reservations, run against **both** forms of the guard to show the predicated one fails |
| **A-35** | **The bound packet is the sent packet.** An attempt's `packet_sha256` must be the one bound to that job; the binding is written by one procedure that locks the snapshot, freezes it and inserts the row together; the binding and the snapshot's items are immutable thereafter (paths `160`–`164`) | the different-valid-packet refusal with the bound-packet acceptance, the cutoff-mismatch refusal, and append-only pairs on the binding and on `evidence_items` |
| **A-36** | **The job lifecycle is a declared matrix**, held in `explanation_job_transitions` and read by the meta-test: only the listed transitions are legal, `done` requires an `ok` result **and** a committed explanation, `failed`/`deferred`/`done` are terminal and reject UPDATE and DELETE, and a retry must increment a bounded counter (paths `171`–`173`) | a refusal per illegal transition, the two `done` preconditions, the terminal freeze pair, and the retry-bound refusal |
| **A-37** | **An `ok` result carries auditable usage**: non-null input tokens, output tokens and provider-reported cost, so no explanation can rest on a result with no settlement basis (path `174`) | pair |
| **A-31** | **An anomalous provider response is recorded, not rejected.** A response whose reported cost exceeds the reservation is **stored** with its real usage and its real figure, classified `over_bound`; it cannot be labelled `ok` and a within-bound response cannot be labelled `over_bound`; **no explanation may be committed from it**; the ledger is charged the reservation and no more; and the budget's `fault_state` blocks further reservations until reconciled (paths `150`–`155`) | the over-bound acceptance with `exceeds_bound = true`, both mislabelling refusals, the explanation refusal, the `capped` settlement pair, and the fault-state block/unblock pair |
| **A-32** | **The accounting record is never falsified.** `provider_reported_cents` and `ledger_charge_cents` are separate columns; the provider's figure is carried from the result **by key**, is never capped, relabelled or overwritten, and `provider_reported_cents - ledger_charge_cents` is the knowingly-understated amount, computable at any time (paths `150`–`152`) | the relabelling refusal, the wrong-figure refusal, one pair per disposition, and a reconciliation query asserting the gap |
| **A-27** | **The bound is enforced, not explained.** `reserved_cents` must equal the figure its own columns derive — a too-small reservation is refused **before** any call, and so is a too-large one; the price row must match the attempt's provider and model; `input_tokens_counted` must be the recorded count of the exact canonical packet; `output_tokens` is the provider's **total billable completion tokens including reasoning**, with `reasoning_tokens <= output_tokens` the only token-count rule — **an over-run is classified, never refused** (A-31); a derived cost exceeding the reservation settles as **`capped` with a note** and halts further calls on that budget (paths `138`–`143`, `150`) | a refusal/acceptance pair per constraint, a deliberately understated input count refused **before any fake-provider call**, a boundary test deriving exactly the reserved amount, and a `capped` test asserting the halt |
| **A-29** | **The privilege model is three roles.** `edgewise_owner` (no login) owns the schema, tables and every `SECURITY DEFINER` function; `edgewise_app` may neither acquire a lease nor execute a spend procedure nor write a fenced table; `edgewise_worker` holds only the needed `EXECUTE`. Neither application role may `CREATE` in the schema. Every definer function declares `SET search_path = pg_catalog, public`, excludes `pg_temp`, is owned by a non-application role, and has `EXECUTE` revoked from `PUBLIC` before any grant (paths `157`–`159`) | per-role privilege tests from real login roles, plus a lint over the migration tree asserting every `SECURITY DEFINER` carries an explicit `SET search_path` and a non-application owner |
| **A-30** | **A lease may be acquired only on a `running` run**, so a `queued` or terminal run can never be leased and therefore never written; the scheduler finalises the manifest and transitions before acquiring, and recovery finds the run already `running` (path `156`) | refusals for `queued`, `completed` and `aborted`, the acceptance for `running`, and a second-live-lease refusal |
| **A-28** | **Lease authority is a capability, not a convention.** The application role cannot read `capability_sha256`, cannot write any fenced table, cannot execute `acquire_run_lease` and cannot UPDATE `explanation_jobs`; a fenced procedure refuses a guessed, absent or superseded-epoch capability and accepts only the current holder's; **the token never appears in a log, an error message or persisted state** (paths `144`–`149`) | privilege tests from a non-superuser role, the guessed/absent/superseded refusals with the holder's acceptance, and a lint asserting the capability is never logged or formatted into a message |
| **A-26** | **The daily allowance needs no reset**: usage is a row per `(budget_ref, utc_date)` reached by create-then-lock, the cap is a CHECK on that row, and a new day is a new row with the previous day's usage retained (paths `129`, `130`) | the concurrent-create test converging on one row, the over-cap refusal, and a two-day history assertion |
| **A-16** | The snapshot bound to a job has the **job's own cutoff**, and a job may bind **only one** (paths `93`, `94`) | pairs |
| **A-17** | A committed explanation **must cite the bound snapshot** (path `95`) | refusal of an unbound snapshot plus acceptance of the bound one |
| **A-18** | A historical job cannot look **past its run's cutoff** (path `96`) | pair |
| **A-19** | **Strict JSON Schema**: `json_schema` with strict mode, all fields required, `additionalProperties: false`, nullables explicit — and **deterministic validation still runs**, rejecting a citation outside the bound snapshot, a citation after the cutoff, and an unsupported category | one test per validator check, each with a schema-valid payload |
| **A-20** | **No provider tools.** The request sends no tool definitions; a lint asserts no hosted-tool, Compound or agent parameter is ever set (§4.5a) | request-shape test plus the lint |
| **A-21** | **No test can instantiate the real Groq client or read `GROQ_API_KEY`** | a lint over the test tree, plus a guard that raises if the real client is constructed under test |
| **A-9** | **No enabled paid call, key or spend-triggering command exists** (§3.1) | `EDGEWISE_LLM_ENABLED=false` default; startup refuses `true` without cap and key; a lint asserting no test constructs a real client; `scripts/check` asserts no credential in the shell |
| **A-10** | **G5a**, after D5 only: bounded real structured calls to **`openai/gpt-oss-120b`** on **fixture-based development data with no held-out leakage**, `usage` captured, cost settled per attempt against the ledger | G5a evidence file; attempt rows with real token counts; a test asserting the G5a input set is disjoint from any frozen held-out set |
| **A-11** | Paths `74`–`79` each refuse **and** their permitted case is accepted, each asserting which constraint fired | pairs on fresh parent rows |
| **A-49** | **Internal identity is explicit and stable**: `analyst_kind` decides whether a row carries a `system_key` or a `clerk_user_id`, never both or neither; `clerk_user_id` is unique when present; exactly one system analyst exists, seeded by the migration; identity is immutable and no analyst is deleted; a privileged analyst is an active human (paths `88`, `89`, `206`, `207`) | one refusal/acceptance pair per rule, and a test that the seeded system analyst is the one live jobs are attributed to |
| **A-50** | **A job is born `queued`**, and **replay work fails closed until MR-C**: no procedure binds, transitions, attempts, settles or commits a run-scoped job, whatever capability is offered (paths `208`, `209`) | the non-queued insert refusal with the queued acceptance, and one refusal per procedure on a run-scoped job beside the live job's acceptance |

### Track A — BR-07

| # | Criterion | Evidence |
| --- | --- | --- |
| **A-12** | `available_at` is the **later** of publication and first observation, for all three cases | the three-row table: observed-later, published-later, no-publish-time |
| **A-13** | **An item first available after the cutoff is refused** (path `80`) | the refusal, plus acceptance of in-cutoff items |
| **A-14** | **Understating an item's availability is refused** (path `81`) | the back-dated row refused on the FK |
| **A-15** | A bound snapshot is immutable: mutate, add and delete are all refused, and the item set is unchanged (paths `82`, `83`) | three refusals plus an unchanged count |

### Track E — identity (formerly Track B; MR-E, delivered last)

| # | Criterion | Evidence |
| --- | --- | --- |
| **B-1** | JWKS is cached, refreshed on an unknown `kid` with a bound, and a fetch failure **denies** | unit tests with mocked transport; no network in tests |
| **B-2** | Algorithm, issuer and audience are **allowlisted**: `none`, an unexpected HMAC, a wrong issuer and a wrong audience are each rejected | four refusals plus the accepted token |
| **B-3** | Provisioning is **idempotent by Clerk user id**; repeated attempts create at most one profile (PROC-04, path `89`) | concurrent provisioning test |
| **B-4** | A `pending` or absent profile is **denied**, not partially admitted | route tests for both |
| **B-5** | **Privilege is never read from the token** (SEC-02) | a structural lint over the auth and route modules |
| **B-6** | Every privileged operation re-checks server-held status, and a non-privileged request is **denied server-side** (SEC-03, path `88`) | per-operation tests on the dataset routes |
| **B-7** | The application role cannot write `analysts.is_privileged` (path `90`). **Moved to MR-A with the table** (revision 2.11) | privilege test, both directions |
| **B-8** | With no verifier configured, protected routes still answer **501** | unchanged Wave 1 behaviour, re-asserted |

### Track C — evaluation and analytics

| # | Criterion | Evidence |
| --- | --- | --- |
| **C-1** | A run pins a **sealed session and a complete derivation**; a complete derivation of an **unsealed** session is refused, and a `building` derivation of a sealed session is refused (paths `84`, `97`) | three cases: the accepted pin and both refusals, each naming the constraint |
| **C-1b** | The evaluation migration adds `session_derivations.is_complete` and `UNIQUE (id, is_complete)`, and the chain applies cleanly from an empty database **and** from the merged head each MR was branched from. The test asserts the **shape** — one unbranched chain, each Wave 4 revision's `down_revision` equal to the head that existed at its branch creation — not particular revision numbers, which §2.1 does not fix | `alembic upgrade head` from empty and from the branch-point head, plus an `alembic heads` assertion of a single head |
| **C-11** | **Lease, fence and recovery**: a result under the current epoch is accepted; recovery supersedes and appends an epoch with earlier results surviving; a stale epoch write is refused; a second current lease is refused; lease rows are append-only (paths `91`, `98`, `99`, `100`) | pairs, with the fence as a race test |
| **C-12** | A `backtest_results` row with a zero or absent denominator and a value is refused; with a NULL value accepted (path `101`) | pair |
| **C-13** | `run_case_inputs` binds one immutable snapshot per case at **the case's own** cutoff, at or before the run's provenance cutoff (path `102`, revision 2.12) | pair |
| **C-15** | **The case binding is a four-column identity**: a job from another run is refused, a snapshot that is not the job's bound snapshot is refused, a second case per job is refused, and a result for a never-bound identity is refused (paths `112`–`115`) | four refusals plus the accepted identity, each naming the constraint |
| **C-16** | **Every run-worker write is lease-fenced**, not only aggregate results: case binding, case results, aggregate results and run-scoped job creation each refuse a stale epoch and accept the current one, with the check made **under the lease's lock** (paths `116`, `117`) | four pairs, each a race test |
| **C-17** | **The run lifecycle is structural**: only `queued→running`, `queued→aborted` and `running→{completed,partial,failed}` are legal; `running` and every terminal state require a **final manifest**; a terminal run rejects UPDATE and DELETE with its results surviving; only an explicitly `disposable` queued or aborted run may be deleted (paths `119`–`122`) | one pair per rule |
| **C-18** | A **final** manifest cannot be rewritten, unfinalized or deleted, and a run cannot enter `running` before one exists (paths `119`, `123`) | three refusals plus the accepted finalization |
| **C-19** | A job's declared `run_cutoff_at` must be its run's `cutoff_at` — the cross-run key is **composite** (path `118`) | pair |
| **C-20** | **Finalisation freezes membership.** The digest is computed over the **ordered** membership with the manifest locked; afterwards INSERT, UPDATE and DELETE of `run_input_sessions` are each refused, the member count is unchanged, and the recomputed digest still matches (paths `136`, `137`) | three refusal/acceptance pairs, plus a recomputation assertion and a same-input reproducibility test for C-2 |
| **C-14** | Results and case inputs are **retained for a settled run in any terminal state**, including `failed` and `aborted`, and a correction is a **new run** | retention test plus an append-only refusal |
| **C-2** | The manifest is **frozen** with a hash before processing starts, and re-running the same manifest reproduces the same case set | manifest hash test |
| **C-3** | **`completed` is earned**: a run with any unsettled job cannot be `completed` and becomes `partial`; partial output is excluded from completed-run aggregates (PROC-02, path `85`) | both directions plus a reader test |
| **C-4** | PROC-06 pre-flight rejects an invalid period, scope, empty eligible set or incompatible dataset **before** cost-incurring processing | four refusals, each asserting nothing was spent |
| **C-5** | `draft → frozen` is one-way; a frozen dataset's cases reject INSERT, UPDATE and DELETE (paths `86`, `87`) | pairs |
| **C-6** | Every `eval_cases` field IN-04 requires is present and non-empty | schema plus a validation test |
| **C-7** | **Reference labels cannot reach explanation input** — a structural test that the prompt-assembly module neither imports nor queries the dataset tables | the `test_api_has_no_write_path` device applied to the pipeline |
| **C-8** | Every metric reports **numerator, denominator and method version**; an uncomputable metric is **unavailable with its reason**, never zero; with no completed runs, trends still display | OUT-03 tests including the zero-denominator and no-runs cases |
| **C-9** | `ambiguous` and `unresolved` are distinct reference values, and EVAL-04's rate uses the stated numerator and denominator | metric test |
| **C-10** | **No claim of calibrated significance, final accuracy or PERF-06 compliance** (§3.3) | a lint over code, tests, reports and dashboard strings |
| **C-21** | **Every case is explained at its own cutoff**, never the run's: a case input's cutoff equals its snapshot's and its job's, and is at or before the run's provenance cutoff (path `102`, revision 2.12) | an earlier case bound at its own cutoff accepted beside a later case in the same run; a case snapshot at the run cutoff refused; evidence available between the two cutoffs absent from the earlier case |
| **C-22** | **B21 and the dataset digest**: a case carries the IN-04 fields keyed by its discrepancy; freezing digests the ordered cases into `manifest_sha256`, exposed as `sha256:<hex>`; a stale case count or a second freeze is refused (paths `210`–`212`) | contract fixtures and tests, the digest recomputation, the refusals |
| **C-23** | **Runs are pinned at creation** from the frozen dataset — sessions, derivations, transform versions and method references — and the development-only `dev:` analysts let the core routes run before Clerk without weakening `AUTH_MODE=required` (path `211`) | the creation test, the unfrozen-dataset refusal, and the 501-with-no-verifier re-assertion |

### Track D — integration and exit

| # | Criterion | Evidence |
| --- | --- | --- |
| **D-1** | **B19 landed**: OpenAPI, fixtures, contract checker, reader models, frontend types and rendering tests in one MR | `check_contract.py` asserts every new field and enum value |
| **D-2** | The report view renders **every** explanation state and both result cases, including `deferred` and `unresolved`, with their distinct copy (OUT-05) | one UI test per state |
| **D-3** | **Exactly five** operations still answer `501` (§8.1), in both directions | lint |
| **D-4** | Replay reproducibility: the same manifest, dataset and configuration produce the same classifications and the same metric values | end-to-end test on fixtures |
| **D-5** | The Wave 3 meta-test driver gains drivers for `explanation_jobs`, `backtest_runs` and `eval_datasets`, and the omission test proves each is registered | meta-test run plus the omission case |
| **B21-1** | **B21** is recorded in `DECISIONS.md` and the dataset-case contract carries the IN-04 fields in OpenAPI, fixtures, readers, frontend types and rendering in one MR | `check_contract.py` asserts the fields |
| **D-6** | Every path in §9 has a rejection test **paired with its acceptance case**, each asserting which constraint fired; every lock-guarded path has a race test | the suite |
| **B20-1** | **B20** is recorded in `DECISIONS.md` with the provider, model, request contract, the no-tools rule and the removed configuration; Build Plan §05/§06/§14/§26 are listed as controlled cleanup, not silently diverged from | `DECISIONS.md` entry plus a Build Plan §25 change-register row |
| **B10-1** | The **B10** design is recorded: stages, the adjudication condition, and what "multi-agent" will mean when approved | `DECISIONS.md` |
| **B10-2** | **No FR-16 multi-agent compliance claim** anywhere until B10 is approved **and its design is implemented and evidenced** (§3.2); approval alone (13 Oct 2026) does not license the claim | lint over code, tests, docs and dashboard strings |
| **D-7** | Requirement IDs registered **before** any marker uses them (§11) | each MR registers the IDs its own tests use (revision 2.11) |
| **D-8** | The §10↔§14 criterion-coverage check passes | the Wave 3 check, re-run |
| **G-1** | `scripts/check --with-services --with-linux-shutdown` passes with all of Wave 4 merged | attached output |

**A-3, A-13, A-14, C-3 and C-7 are the criteria this wave exists to satisfy.** Each prevents a specific
false claim: a budget stop presented as an analytical result; evidence from the future entering a
historical explanation, by lateness or by back-dating; a partial run counted as complete; and reference
labels leaking into the input they are meant to score.

---

## 11 Requirement IDs

Registered at **`foundation`**, **before any marker uses them** — collection rejects unknown IDs.

**Revision 2.11: each MR registers the IDs its own tests evidence.** Up to 2.10 every ID below was to be
registered by the first Wave 4 MR. The traceability run **fails** any registered ID with no collected
test, so registering MR-C's or MR-E's IDs in MR-A would either fail MR-A's gate or tempt a placeholder
test — the second being worse. MR-A registers **FR-16, VAL-03, VAL-05, IN-05, BR-07, RES-01, REP-03 and
OUT-05** (DATA-01 and PROC-04 are already registered); MR-C registers PROC-02, PROC-06, PROC-08, IN-04,
BR-09, OUT-03, EVAL-04 and PERF-06; MR-E registers SEC-02 and SEC-03.

| ID | Level | Why |
| --- | --- | --- |
| **FR-16** | `foundation` | **B10** not approved; no multi-agent compliance claim |
| **VAL-03**, **VAL-05** | `foundation` → candidate | implemented; the retry/evidence thresholds are Quality Plan values |
| **IN-05**, **BR-07** | `foundation` → candidate | structurally enforced (§5); promotes when the Quality Plan records the availability rule |
| **PROC-02**, **PROC-06**, **PROC-08** | `foundation` → candidate | implemented; promotion needs a measured run |
| **PROC-04**, **SEC-02**, **SEC-03** | `foundation` → candidate | Track B implements all three; promotion needs a real Clerk instance |
| **RES-01** | `foundation` | the concrete limits are Quality Plan values |
| **REP-03** | `foundation` → candidate | references stored and immutable; promotion needs a completed run |
| **IN-04**, **BR-09** | `foundation` | needs a **frozen held-out dataset**, which does not exist |
| **OUT-03**, **OUT-05** | `foundation` → candidate | implemented; OUT-03 needs completed runs |
| **EVAL-04** | `foundation` | needs held-out reference cases (**B8**) |
| **PERF-06** | `foundation` | needs the **compliant full-workload benchmark** |
| **DATA-01** | `foundation` → candidate | Wave 4 adds the remaining authoritative domain state |

All 25 existing IDs carry forward at `foundation`. **DATA-03 is not registered**: notifications are Phase
12.

---

## 12 Out of scope — binding

| Deferred | Where |
| --- | --- |
| `GET /api/exports/{run_id}.csv` — run export | **Phase 12 / Wave 5**; route stays `501` |
| `GET`/`PUT /api/config` — configuration administration, `analysis_configs` | **Phase 12 / Wave 5**; routes stay `501` |
| `GET`/`PUT /api/prefs` — notification preferences | **Phase 12 / Wave 5**; routes stay `501` |
| Notifications: `notification_jobs`, `notification_prefs`, `outbox_events`, `consumer_effects`, DATA-03, B12 | **Phase 12** |
| Full Clerk sign-up, recovery and UX hardening (UC15, UC16) | **Wave 5** |
| Replacing `cross-venue-range-v1` | after **B7** baselines |
| The third venue | **V-1 outcome B**: two venues, SCAL-01/PERF-02 stay `foundation` |
| **Provider-hosted tools**: hosted web search, code execution, browser tooling, **Groq Compound**, autonomous model agents | **out of scope, by design** (§4.5a) — not deferred, excluded |
| Any model other than `openai/gpt-oss-120b` | only on a later controlled decision requiring a fallback |
| Final hardening, performance and release evidence | **Phase 13** |

---

## 13 What has been verified against PostgreSQL 16

Probed before this record was written; each negative case on a fresh parent row.

| Checked | Result |
| --- | --- |
| `UNIQUE (episode_id, episode_revision, run_id)` for a live job | **accepted a second live job — the defect demonstrated.** Under the partial index: **refused**, with two replay jobs and one live job accepted (3 total, 1 live) |
| An explanation for a `queued` job; for a `deferred` job | both **refused** on `(job_id, is_done)` |
| A `deferred` job with no `defer_reason` | **refused**; with a reason **accepted** |
| `available_at = greatest(coalesce(published_at, first_observed_at), first_observed_at)` in a **stored generated column** | **accepted**; observed-later → observation time, published-later → publication time, no-publish-time → observation time |
| An item available **after** the cutoff | **refused** by `CHECK (available_at <= cutoff_at)` |
| The same item **back-dated** to slip past the CHECK | **refused** by the `(evidence_item_id, available_at)` FK |
| Two in-cutoff items | **accepted** |
| Mutating, adding to and deleting from a **bound** snapshot | all three **refused**; item count unchanged at 2 |
| A 69-byte canonical packet stored, then `payload_ref` compared with `'sha256:' \|\| encode(sha256(bytes),'hex')` | **equal**: `sha256:bad121d8a4ce84f6389c250b90e77dc587483b853e0bf2814e5ecc875065253d` |
| **Re-reading the retained bytes and re-hashing** | **reproduces `packet_sha256`**, and `octet_length` **matches** `canonical_bytes` |
| Writing `payload_ref` directly; `canonical_bytes = 0` | **refused** (`can only be updated to DEFAULT`); **refused** by CHECK |
| An attempt citing a packet digest that was never retained | **refused** on `(job_id, packet_sha256)` |
| An `ok` result with **no** retained response; with the 48-byte response retained | **refused**; **accepted**, joining `payload_ref = sha256:7a198ecc…48d89`, `byte_length 48`, `http_status 200` |
| A **schema-invalid** response with no artifact; with its malformed body retained | **refused**; **accepted**, stored digest matching the bytes — *the case 2.6 could not inspect* |
| A **timeout** carrying an artifact; without one | **refused**; **accepted** |
| Usage reported with no artifact; a **connect failure** with no response | **refused**; **accepted** |
| A snapshot declaring 2 items with 2 rows; with 1 row | **accepted**; **refused at COMMIT**: `snapshot 6 declares 2 items but 1 rows exist` |
| Adding a third item without the count; raising `item_count` to 5 alone; deleting an item without the count; adding item and count together | **refused at COMMIT**; **refused**; **refused**; **accepted** at 3 and 3 |
| **A `CASE` expression over `TG_TABLE_NAME` in `reconcile_item_count()`** | failed with `record "old" has no field "snapshot_id"` — **the 2.4 finding, repeated by me in a new function.** Rewritten with `IF` statements |
| **The current `sweep_orphans()` inventory against all five reference sources** | protects **1** reference, leaves **4 unprotected** — the HTTP-error response blob, the evidence item, the request packet and the response artifact, each listed by digest |
| The catalog sweep for reference-shaped columns | found all **five**, including `poll_attempt_results.response_payload_ref`, which the sweep does not consult today |
| A new `future_artifacts.payload_ref` table; a registered column that no longer exists | reported **UNREGISTERED**; reported **REGISTERED BUT ABSENT** |
| The Wave 4 liveness predicate with one attempt and no result | `unsettled_attempts = 1`, `running_jobs = 1` — sweep refuses; after the result and the job settle, both **0** |
| **The 2.9 `completed` precondition, counting unsettled cases across every run** | **refused Run A** — whose single case was settled — because Run B had one unsettled, with the message still naming `run 1`. *The misleading message is what hid it from the 2.9 probe.* Scoped with `i.run_id = p_run`: Run A **completes**, Run B is still refused for its **own** case, and `partial` is accepted |
| **The 2.9 lock order (lease then run) against a concurrent run-then-lease acquisition** | **`ERROR: deadlock detected`** — PostgreSQL aborted one transaction. Reproduced on two live connections |
| The same interleaving under the global order (run → manifest → lease) | **zero deadlocks**; the two transactions serialised, terminalization committed, acquisition **refused** with `run 4 is completed, not running`, final state `completed` with **0 live leases** and re-acquisition refused |
| **A terminal transition while the run still holds a current lease** | **refused**: `run 4 still holds lease epoch 1: supersede it before terminalizing` — *the 2.8 defect, which would have blocked artifact cleanup for ever* |
| `terminalize_run` with a **guessed** capability; with **none**; by the holder | **refused**; **refused**; **accepted** — lease superseded and run `completed` with `settled_at`, in one transaction |
| The invariant query *terminal runs holding a current lease* | **0** |
| A stale worker's case-input and case-result writes after terminalization | **both refused**: `run 4 holds no current lease` |
| Re-acquiring a lease on the terminal run; terminalizing twice | **refused** on `state <> 'running'`; **refused** — no current lease |
| `terminalize_run` to `completed` with one unsettled case; to `partial` with the same case | **refused** (`has 1 unsettled case(s): it may be partial, not completed`); **accepted**, lease superseded |
| The §8.2 sweep predicate after terminalization | `live_leases = 0`, `running_runs = 0` — **the sweep proceeds** |
| Epoch-1 case inputs after terminalization | **survive** |
| **`NEW.is_terminal` in a BEFORE trigger** | **NULL** — a STORED generated column is computed *after* BEFORE triggers run, so the first draft of the lease guard was **dead code and silently did nothing**. Isolated with a `RAISE NOTICE` probe: `OLD.is_term=f \| NEW.is_term=<NULL>`. The record's other triggers read only `OLD.is_terminal`, which is correct; audited |
| A run pinning a `complete` derivation of a **sealed** session | **accepted** |
| A `complete` derivation of an **active** session | **refused** on `(session_id, is_sealed)` |
| A **building** derivation of a sealed session | **refused** on `(derivation_id, is_complete)` |
| Binding a snapshot whose cutoff differs from the job's; the matching one | **refused** on `(job_id, cutoff_at)`; **accepted** |
| An explanation citing an **unbound** snapshot; the bound one | **refused** on `(job_id, evidence_snapshot_id)`; **accepted** |
| A historical job with `cutoff_at` after its run's cutoff | **refused** by CHECK |
| **One mutable lease row with results FK'd to `(run_id, epoch)`** | the epoch UPDATE was **refused** — *recovery would have been impossible once any result existed, and the stale worker then wrote successfully.* **The design was changed because of this probe** |
| Append-only leases: result under the current epoch; recovery; stale-epoch write; new-epoch write | **accepted**; **accepted with earlier results surviving under epoch 1**; **refused by the fence**; **accepted** |
| A second current lease; re-superseding; deleting; rewriting lease identity | all four **refused** |
| A result with a zero denominator and a value; with a NULL value | **refused**; **accepted** |
| **Budget ledger under two concurrent connections**, cap 100 with 90 spent, each reserving 8 | A **accepted** (committed 98); B **blocked on the row lock**, then **refused** at 106 > 100. Committed 98, and one call counted, not two |
| A second `system`-scope `budget_ledger` row | **refused** on `uq_system_budget` |
| A job whose **system** slot names the account ledger `acc1` | **refused** on `(system_budget_ref, system_scope)`; the correct `('sys','accS')` pairing **accepted**. The constant generated column `GENERATED ALWAYS AS ('system'::text) STORED` is accepted by PostgreSQL 16 |
| An **account** cap of 100 reserved 95 then 20, with the system ledger at cap 1000 | **refused at the account ledger** (115 > 100) while the system ledger had room — a single ledger could not have refused it |
| An `explanation_attempts` row inserted at **initiation**, with no outcome, tokens or cost | **accepted** |
| A result for a nonexistent attempt; one result; a second result for the same attempt | **refused** on `(job_id, attempt_no)`; **accepted**; **refused** on the primary key |
| A query over attempts and results after a simulated crash | attempt 1 `has_result = true, settled`; attempt 2 `has_result = false, reclaimed` — **the crashed-mid-call state is representable** |
| A reservation whose amount disagrees with its attempt's estimate; the matching one; a second for the same attempt | **refused** on `(job_id, attempt_no, reserved_cents)`; **accepted**; **refused** |
| A `reclaimed` settlement releasing 0 of 8; one claiming 999 against a reservation of 8; the `settled` case at 7; a second settlement; a full-amount `reclaimed` on a fresh reservation | **refused** by the disposition CHECK; **refused** on `(reservation_id, amount_cents)`; **accepted**; **refused** on the primary key; **accepted** |
| A case citing a job belonging to **another run** | **refused** on `(explanation_job_id, run_id)` |
| A case whose snapshot is **not the job's bound snapshot** | **refused** on `(explanation_job_id, evidence_snapshot_id)`; the bound triple **accepted** |
| A second case bound to the same job within a run | **refused** on `(run_id, explanation_job_id)` |
| A `run_case_results` row for a never-bound run/case/job/snapshot identity | **refused** on the four-column FK; the bound identity **accepted** |
| Case input, case result and **run-scoped job** writes under a superseded epoch | all **refused by the shared fence**; each **accepted** under the current epoch. The epoch-1 case input **survived** recovery and still cites epoch 1 |
| A job declaring `run_cutoff_at = 2026-10-09` against a run whose cutoff is `2026-10-06` | **refused** on `(run_id, run_cutoff_at)` |
| `queued → running` with no manifest; with a **non-final** manifest; with a final one | **refused**; **refused again**; **accepted** |
| Rewriting, unfinalizing and deleting a **final** manifest | all three **refused** |
| `running → queued` | **refused** as an illegal transition |
| A **terminal** run: an unrelated UPDATE; a DELETE; its case results | both **refused**; results **survive** |
| DELETE of a `queued` run that is not `disposable`; after setting `disposable` | **refused**; **accepted** |
| The 2.2 bound, before the input margin existed: 2000 input + 4096 output at 15 and 75 cents per MTok | **0.3372 cents**. Superseded by the 2.3 bound with `input_margin_tokens`, below |
| A result claiming rates 1/1 under a `price_ref` whose rates are 15/75 | **refused** on `(price_ref, input_cents_per_mtok, output_cents_per_mtok)` |
| A result whose `provider_reported_cents` is `9.9999` against usage 1800/900 at 15/75; the derived `0.0945` | **refused** by the derivation CHECK; **accepted** |
| A settlement charging `0.9000` against a reservation of `0.3372`; the real `0.0945` | **refused** by `ledger_charge_cents <= amount_cents`; **accepted** |
| `reserved + spent` before the call and after settling | `0.3372` → **`0.0945`** — the move is monotone |
| **The boundary case**: cap `0.3372`, settling at the worst case the bound allows | ledger landed on `reserved 0, spent 0.3372, cap 0.3372`, **CHECK satisfied**; the next reservation **refused before any call** |
| Two concurrent `ON CONFLICT DO NOTHING` inserts of the same `(budget_ref, utc_date)` | **one** row |
| The 26th call against a day cap of 25; the next date | **refused** by the day row's CHECK with `calls_used` left at **25**; the next date is a **separate row** at 1 — two days of history, no reset executed |
| **A single trigger function selecting its key with a `CASE` expression over `TG_TABLE_NAME`** | **every insert failed** with `record "new" has no field "reservation_id"`, including the acceptance cases. PL/pgSQL plans an expression whole; **the implementation was changed to `IF` statements**, which compile lazily |
| Attempt, reservation, result, settlement and job transition under the current epoch **and owner** | **all five accepted** |
| Each of those five after the lease was lost to another owner | **all five refused**, each naming its table or the epoch |
| A superseded holder rebinding its job to the current epoch 2 | **refused** — under 2.4 by **privilege**, since no application role has UPDATE on `explanation_jobs`; the transition goes through a capability-checked procedure |
| A fenced write with no capability | **refused**. (The 2.2 session-variable form of this check is retracted: `SET edgewise.worker_id` is executable by the application role, verified, so it was never an authority boundary) |
| The **current capability holder** rebinding and proceeding; a **live** job completing while holding no capability at all | **accepted**; **accepted** — the run fence does not touch the live path |
| `run_input_sessions` INSERT while the manifest is **open**; finalisation over the ordered membership | **accepted** (2 members); digest computed under `FOR UPDATE` |
| INSERT, UPDATE and DELETE of membership **after** finalisation | **all three refused**; members unchanged at **2**, tampered rows **0** |
| The digest recomputed from the stored membership | **matches** the stored value |
| The bound from a 2000-token packet, 256-token margin, `max_tokens` 4096, rates 15/75 | **0.3410 cents** |
| `reserved_cents` of `0.0500`; of `9.9999`; of `0.3410` | **refused** by the bound CHECK; **refused** by the same CHECK — it is exact, not a minimum; **accepted** |
| `input_tokens_counted` of 10 against a packet counted at 2000; an **uncounted** packet digest | both **refused** on `(packet_sha256, tokenizer_ref, input_tokens_counted)` |
| `price_ref = 'other-pX'` claimed under `provider = 'groq'`; rates 1/1 under the Groq `price_ref` | both **refused** on `(price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)` |
| `reasoning_tokens` 1200 against `output_tokens` 900; usage 1800/900 with reasoning 600 | **refused** by the subset CHECK; **accepted** at the derived `0.0945` |
| `output_tokens` 9000 against `max_tokens` 4096, as `over_bound` | **accepted and stored** — 2.3's refusal of this is removed; only `reasoning_tokens <= output_tokens` remains |
| The worst case the bound permits — input at `counted + margin`, output at `max_tokens` | derives **0.3410**, exactly the reserved amount: `actual <= amount` holds **at the boundary** |
| **`SET edgewise.worker_id = 'alpha'` as the application role** | **succeeded**, `current_setting` returned `alpha` — **the 2.2 owner check was not an authority boundary, and the claim is retracted** |
| Reading `run_leases.capability_sha256` as the application role; reading `(run_id, epoch, owner)` | **refused**, `permission denied for table run_leases`; **accepted** |
| A **direct** INSERT into `explanation_attempts` as the application role | **refused**, `permission denied for table explanation_attempts` |
| `acquire_run_lease` as the application role | **refused**, `permission denied for function acquire_run_lease` |
| A **guessed** 32-byte capability; a **NULL** capability; with `edgewise.worker_id` spoofed to the owner | all three **refused**: `capability does not match the current lease on run 1`, with **0** rows written |
| The **holder of the token returned by `acquire_run_lease`** | **accepted** |
| UPDATE of `explanation_jobs` as the application role | **refused** by privilege — the job's epoch and state must also go through a procedure |
| A provider response of 2000 input and **9000 output against `max_tokens` 4096** | **accepted and stored**: `provider_reported_cents` 0.7050, `reserved_cents` 0.3410, `exceeds_bound` **true** |
| That same response labelled `ok`; a within-bound response labelled `over_bound`; the honest within-bound row | **refused**; **refused**; **accepted** |
| An `explanations` row on the **over-bound** attempt; on the sound attempt | **refused** on `(job_id, attempt_no, is_ok)`; **accepted** |
| A `capped` settlement with the provider's figure **relabelled** as the charge | **refused** by the disposition CHECK |
| A `capped` settlement carrying the true `0.7050` with a `0.3410` charge and a note | **accepted** — the actual is preserved and the ledger is not endangered |
| A charge **above** the reservation; a `settled` charge **below** the provider's figure; the honest settlement | **refused**; **refused**; **accepted** |
| **`budget_reservations` with constant `'none'` columns keyed to `budget_ledger (budget_ref, fault_state)`** | raising the fault state was **refused**: `Key (budget_ref, fault_state)=(sys, none) is still referenced` — **the same mutable-parent-state defect this record disproved in revision 2.0, reproduced by me. Replaced with a trigger** |
| Raising `fault_state` with reservations present, under the trigger | **accepted** |
| A reservation against a `capped_underrecorded` ledger; against `reconciling`; after reconciling to `none` | **refused**; **refused**; **accepted** |
| A fault on the **account** ledger alone, system ledger clean | **refused** — each ledger blocks independently |
| Leasing a `queued` run; a `completed` run; an `aborted` run; a `running` run; a second live lease | **refused** (`run 1 is queued, not running`); **refused**; **refused**; **leased**, 64-hex token; **refused** |
| **A `SECURITY DEFINER` function whose owner lacks privileges on the tables** | failed at run time with `permission denied for table backtest_runs` — **the definer owner must own or be granted the tables**, which is why the owner role is the migration role |
| `acquire_run_lease` as `edgewise_app`; as `edgewise_worker` on a running run | **refused**, `permission denied for function`; **accepted** |
| `CREATE TABLE` in the schema as `edgewise_app`; as `edgewise_worker` | both **refused**, `permission denied for schema` |
| A direct `UPDATE budget_ledger` as `edgewise_worker`; reading `capability_sha256` as `edgewise_worker` | **refused**, `permission denied for table budget_ledger`; **refused**, `permission denied for table run_leases` |
| **The 2.5 procedure body, `UPDATE evidence_snapshots SET is_bound = true, bound_at = now()`** | **refused**: `column "is_bound" can only be updated to DEFAULT`. `is_bound` is a generated column, so **the 2.5 procedure could not have run once**; writing only `bound_at` derives it correctly |
| `bind_job_evidence` on a **queued, unbound, unattempted** job with a matching snapshot | **accepted**: `bound_at` stamped and `is_bound` deriving to true in the same transaction as the binding row |
| Binding the **same job twice** | **refused**: `job 1 is already bound` |
| Binding a **running** job; a **failed** job | **refused**: `job 2 is running, not queued`; `job 3 is failed, not queued` |
| An attempt inserted for an **unbound** job | **refused** on `(job_id, packet_sha256)` — so a job with an attempt necessarily has a binding, and the no-attempt precondition is defence in depth |
| A **later extra citation** after the explanation was committed | **refused** by the citation-side trigger: `explanation 1 declares 2 citations but 3 rows exist`; stored count unchanged at **2** |
| Ordinals `{1,3}` at `citation_count = 2`; `{1,2}` | **refused**: `citation ordinals are not 1..2 (min 1, max 3)`; **accepted** |
| A citation row for a job with **no committed explanation** | **refused** on `(job_id, evidence_snapshot_id)` |
| Direct `INSERT` into `explanations`; `INSERT` into `explanation_evidence`; `UPDATE` of a citation — as a non-superuser application role | all three **refused**, `permission denied`; `SELECT` still returns the ordered citations |
| `retry_count` changed on `queued → running`; with **no** transition; by **more than one**; by exactly one | **refused** (`may change only on running -> queued`); **refused** (`attempted queued -> queued`); **refused** (`must increase by exactly one`); **accepted** |
| INSERT, UPDATE and DELETE on `explanation_job_transitions` | all three **refused**, append-only; six rows intact |
| Binding a snapshot whose cutoff is `2026-10-09` to a job whose cutoff is `2026-10-05` | **refused** inside the procedure, under the snapshot's `FOR UPDATE` |
| UPDATE and DELETE of an `explanation_job_evidence` row | both **refused**, append-only |
| An attempt sending a **different valid** packet; the **bound** packet | **refused** on `(job_id, packet_sha256)`; **accepted** |
| An `ok` result with null tokens and null cost; with usage 1800/900 and `0.0945` | **refused** by the usage CHECK; **accepted** |
| `output_tokens` 9000 against `max_tokens` 4096 labelled `over_bound` | **accepted and stored**, `exceeds_bound` true — 2.3's refusal removed |
| An explanation committed with 2 citations in one transaction | **accepted**, declared count matching the rows |
| A citation naming a snapshot other than its explanation's | **refused** on `(job_id, evidence_snapshot_id)` |
| A citation of an item absent from the bound snapshot | **refused** on `(evidence_snapshot_id, evidence_item_id)` |
| A snapshot item **understating** an item's `available_at` (`00:00` where `greatest()` gives `00:30`) | **refused** on `(evidence_item_id, available_at)` — path `81`, caught in a fixture of my own |
| UPDATE and DELETE of a citation row | both **refused**; count intact at 1 |
| An explanation declaring 2 citations with 1 row written | **refused at COMMIT**: `explanation 90 declares 2 citations but 1 rows exist` |
| A **supported** classification with `citation_count = 0`; with 1 | **refused** by the VAL-05 CHECK; **accepted** |
| The evidence reader query | returns the ordered citations joined to `source_id`, `source_ref` and `available_at` |
| `running → done` with no `ok` result | **refused**: `job 3 cannot be done without an ok attempt result` |
| The retry `running → queued` with the counter incremented; without; the **fourth** retry | **accepted** (`retry_count = 1`); **refused**; **refused** by `retry_count <= 3` |
| UPDATE and DELETE of a **terminal** job | both **refused** |
| UPDATE and DELETE of an `evidence_items` row | both **refused**, append-only |
| **`settle_attempt` across two live connections**, A settling an over-bound attempt while B reserves | A returned `capped`, both ledgers `spent 0.3410` and both `capped_underrecorded`, the provider's `0.7050` preserved; B **blocked on the ledger lock** then **refused**, **0** reservations written |
| **The same test against a `FOR SHARE` carrying the `fault_state <> 'none'` predicate** | B's reservation was **ACCEPTED** with the budget already blown — *a predicated locking read locks only the rows it returns*. **The guard was rewritten to lock unconditionally** |

**Not yet verified, and therefore still claims:** paths `85`, `86`, `87`, `88`, `90`, `128`; the three new
meta-test drivers; the JWKS verifier's behaviour; the structural label-isolation test of C-7; the
*reclaimer's own ledger arithmetic* in A-8b — the relations, the disposition rule and the settlement
ceiling are verified, the sweep that moves `reserved_cents` to `spent_cents` on both ledgers is not; the
**commit-before-call ordering** of A-24, which is a call-site property no constraint can express; and
every behaviour of the Groq client, which has no code yet.

**A tenth probe error, and the third of exactly one kind.** A capability probe called
`begin_attempt(1, …)` with a guessed token and it was **accepted** — because job `1` was the *live* job
created by an earlier file and the run-scoped job was id `2`, so the function correctly skipped every run
check. Hardcoded surrogate key, third occurrence this session after `last_event_id = 2` and
`job_id = 1`. The rule is already written down; what was missing was applying it. Re-run against the
run-scoped job, all three refusals fired.

**Groq's published rates are not yet confirmed.** The `15` and `75` cents per MTok used above are
placeholders for arithmetic, not a quoted price. The real figures are read from the provider's pricing
page and recorded as an `llm_prices` row with its `source`, under **D5**. Until that row exists the
reservation bound cannot be computed, which is itself the right behaviour: `EDGEWISE_LLM_ENABLED` stays
`false`.

**A ninth probe error, the same one as the sixth.** My `\gset` variables were written `snapA`, `jobA`,
`jobOther`; PostgreSQL folds unquoted output-column identifiers to lower case, so psql set `snapa`,
`joba`, `jobother` and left every `:snapA` unsubstituted. Six cases failed as *syntax errors* rather than
as refusals, and one printed `case_inputs = 0` next to a line claiming it was accepted. Earlier in the
same probe a refused insert had consumed a `bigserial` value, so a hardcoded `job_id = 1` pointed at the
skipped row — **the identical error the sixth probe made with `last_event_id = 2`.** The standing rule
gains a clause: **never hardcode a surrogate key, and never name a `\gset` variable with a capital
letter.**

**A seventh probe error, a new variety.** My `body_sha256` fixture was one byte rather than 32, so the
`octet_length` CHECK rejected every evidence row and three subsequent cases ran against an **empty
table** — two of them "passing" by failing on a foreign key to a row that never existed. Re-run with
32-byte digests, all behaved. Added to the standing rule: an acceptance case asserts a **row count**, and
a rejection case asserts **which constraint fired**.

---

## 14 Merge requests

Four Wave 4 MRs plus **MR-E**, **taken strictly one at a time**. Each branches from the merged `main`, is
pushed on its own, is reviewed and merged, and only then does the next one begin. Revision 2.11 put the
core first and Clerk last:

```
origin/main --> MR-A 0017 --> merge --> main
                                         |
                                         +--> MR-C --> merge --> main
                                                                  |
                                                                  +--> MR-D --> merge --> main
                                                                                           |
                                                                                           +--> MR-E --> merge
```

### 14.1 One at a time, and why

Wave 2 and Wave 3 were built as **stacked** branches off a common base, reviewed in parallel, and merged
in a prescribed order. That bought parallel review and cost three things every time: MR-B had to be
rebased onto MR-A before its `0016` could revise `0015`; the Alembic `down_revision` of every later
migration had to be rewritten whenever the order moved; and `tasks/MR-TRACKER.md` had to carry a
paragraph of per-branch rebase instructions so the order could be reconstructed. The Wave 3 tracker still
reads *"rebase onto MR-A first … the registry/DECISIONS/chain conflicts are add/add"*.

**Wave 4 does not stack.** The sequence is:

1. `git checkout main && git pull --ff-only origin main`
2. `git checkout -b <the next MR's branch>` — from **merged `main`**, never from a sibling branch
3. build it and run `scripts/check`
4. **commit locally** — every phase is committed as it completes, whether or not it is ready to push
5. **push only that branch** — but **not before any live run that phase needs**: see §14.1a
6. open the MR, obtain a substantive peer review and Kelvin's approval, let the checks pass
7. Kelvin merges to protected `main`
8. return to step 1 for the next MR

### 14.1a Commit after every phase; push only when no live run is pending

NTU GitLab is reachable only from the NTU network — verified twice in this project, once as a TLS
timeout off-network and once as a successful fetch on it. A phase that needs a **live run** therefore
cannot be pushed while that run is in progress, because the machine is not on the network that can reach
`origin`. The rule is:

| Phase needs | Commit | Push |
| --- | --- | --- |
| no live run | locally, as the phase completes | immediately after `scripts/check` passes |
| a live run | locally, as the phase completes | **after** the live run finishes and the machine is back on the NTU network |

**Committing is never deferred.** Local commits accumulate across a live run and are pushed together
afterwards; nothing is left uncommitted in a working tree while a run is in flight, because a live run is
the point at which losing uncommitted work costs the most — the run cannot be cheaply repeated.

**Expected live-run status per phase**, to be confirmed before each is branched rather than assumed.
The rows below deliberately do **not** start with a bolded MR identifier: §14.2's ownership table is the
one the criterion-coverage gate reads, and a second table in §14 using that row shape makes every
criterion it mentions look doubly claimed — which is exactly what happened when this table was first
written, and the gate reported `CLAIMED BY MORE THAN ONE MR: B-1, A-10`.

| Phase | Live run expected | Why |
| --- | --- | --- |
| MR-A, explanation | **yes, for G5a only** | A-10's bounded real calls to `openai/gpt-oss-120b` are the one paid step, and they are gated on **D5**. Everything else in MR-A is testable with fake and recorded clients, and `EDGEWISE_LLM_ENABLED=false` by default (§3.1a) |
| MR-C, evaluation | **no** | backtests run over the frozen manifest and fixture datasets; the runner makes no provider call |
| MR-D, integration exit | **decided (2.13)** | the **offline** full gate (`scripts/check --with-services --with-linux-shutdown`) is MR-D's implementation evidence. The bounded live session is a **separately recorded demonstration and acceptance step**, run only with the owner's explicit approval on a personal network; until it succeeds, Wave 4's live path is **not** called proven |
| MR-E, identity (last) | **no** | B-1 requires the JWKS verifier to be tested with mocked transport and **no network in tests**; a Clerk development instance is configuration, not a run |

**A live-run-gated MR extends the serial chain by the duration of its run.** MR-C cannot be branched
until MR-A has merged, and MR-A cannot be pushed until G5a has run — so if D5 is still open when MR-A is
otherwise complete, the options are to hold the chain or to split G5a into its own later MR. That choice
is **not** pre-made here: it depends on whether D5 has closed, and making it in advance would be the same
mistake as predicting a migration number.

This is the repository workflow in `CLAUDE.md` applied without the parallel shortcut: *"Start each scoped
change from the latest `origin/main` on your own short-lived branch"* and *"After merge, update local
`main` with `git pull --ff-only origin main` before creating the next dependent branch."* Stacking was
always the exception; Wave 4 drops it.

**What this removes, concretely:**

| Problem in Waves 2–3 | Why it cannot recur |
| --- | --- |
| rebasing a branch onto a sibling before it applies | no branch is ever based on a sibling |
| renumbering a migration when the merge order moves | each migration is written against the real `main` head, so its number is fixed when written and never moves — revision 2.11's re-sequencing renumbered **nothing**, because no Wave 4 migration had yet been written |
| `down_revision` conflicts in the Alembic chain | there is only ever one unmerged head |
| add/add conflicts in `DECISIONS.md`, the integrity registry and the migration chain | the later MR starts from a `main` that already contains the earlier one's lines |
| a tracker paragraph explaining how to reconstruct the order | the git history **is** the order |

**The cost, stated plainly:** no parallel review, so the wall-clock time is the sum of four review
cycles rather than the longest of them. Revision 2.11 puts the core (MR-A) first rather than the
smallest MR, because the team's priority is working explanation, evaluation and integration before
external identity. The team accepted this trade to remove the rebase class of problem; it is a sequencing
decision, not a technical constraint, and it is recorded here so it is not quietly reversed under
schedule pressure.

**The dependency order is enforced by the git history rather than by instructions:** `MR-A -> MR-C ->
MR-D -> MR-E`. MR-A depends on nothing unmerged, because it creates `analysts` itself (§6.0); MR-C is
independent of MR-A in content except for the two composite keys it adds onto `explanation_jobs`; MR-E
adds Clerk behaviour to a table that already exists. They are taken in sequence because the point is to
have one unmerged head at a time rather than to minimise the dependency graph.

### 14.2 The order, and what each MR owns

The **MR identifier stays the first column**: the §10↔§14 criterion-coverage gate anchors on
`^| **MR-x**`, so moving it broke the gate the first time this table was reshaped — it reported *no MR
rows found* rather than passing silently, which is the behaviour to want. A table a gate reads is part
of the gate's contract.

| MR | Taken | Branch | Contents | Criteria |
| --- | --- | --- | --- | --- |
| **MR-A** | **1st** | `feat/wave4-explanation-pipeline` | MR-A's requirement IDs registered (§11); **`0017_explanation_layer`** as written in §17 — the `edgewise_worker` role, **`analysts` with `analyst_kind` and the one seeded system analyst** (§6.0), `budget_ledger`, jobs with `run_id` **unconstrained**, the transition matrix, attempts, the evidence layer, `explanation_job_evidence`, `explanations`, `explanation_evidence`, `llm_prices`, `explanation_request_packets`, `llm_response_artifacts`, `explanation_attempt_results`, `budget_daily_usage`, `budget_reservations`, `budget_reservation_settlements`; the `bind_job_evidence`, `begin_attempt`, `settle_attempt`, `commit_explanation`, transition and reclaim procedures with **replay work fail-closed**; MR-A's three payload sources registered in the existing sweep (§8.2); the Groq client behind `EDGEWISE_LLM_ENABLED=false`; the strict-schema request and validator; the two-ledger reservation and the reclaimer; `.env.example`; **B19** and **B20** records; **B10** record; **G5a** after D5; paths `74`–`83`, `88`–`90`, `92`–`96`, `103`–`111`, `124`–`130`, `138`–`143`, `150`–`155`, `160`–`192`, `206`–`209` | **A-1 to A-27** (including **A-8b**, **A-8c**), **A-31 to A-42**, **A-49**, **A-50**, **B-7**, **B10-1**, **B10-2**, **B20-1**, **D-1** |
| **MR-C** | **2nd** | `feat/wave4-evaluation-and-analytics` | the **evaluation migration** (runs, leases, manifests, run inputs, case inputs, **`run_case_results`**, results, datasets, cases) **plus the four additions of §2.1**, the **shared lease fence**, the **fence-through-job spend guard** under **capability authority** (replacing MR-A's fail-closed `assert_capability` body), and the **run-lifecycle, manifest-freeze and membership-freeze triggers**; the runner; the 9 implemented operations; analytics; paths `84`–`87`, `97`–`102`, `112`–`123`, `131`–`137`, `144`–`149`, `156`–`159`, `199`–`205`; the **lease-capability procedures**, the **`edgewise_owner` role and three-role grants** and the **definer hardening** | **C-1 to C-23**, **C-1b**, **A-24b**, **A-28**, **A-29**, **A-30**, **A-47**, **A-48**, **B21-1** |
| **MR-D** | **3rd** | `chore/wave4-integration-exit` | **one explanation worker processing one job at a time (B20 concurrency 1), enforced in-process — cross-worker enforcement stays deferred (revision 2.13)**; automatic explanation queued by the live detector and first-party market-data evidence (2.13); replay reproducibility, the `501` boundary lint, the three meta-test drivers, **the payload-store lifecycle (§8.2) beyond MR-A's three sources: the five-source restore inventory, the widened liveness gate, the reference-column meta-test and the extended restore drill — including the `poll_attempt_results.response_payload_ref` repair, which is a Wave 2 defect**, paths `193`–`198`; exit evidence, level promotions, lessons | **D-2 to D-8**, **A-43 to A-46**, **G-1** |
| **MR-E** | **4th** | `feat/wave4-identity-boundary` | Clerk JWKS verifier, algorithm/issuer/audience allowlists, idempotent **human**-analyst provisioning from Clerk `user_…` identifiers into §6.0's table, frontend integration, privileged checks; no change to MR-A's system actor | **B-1 to B-6**, **B-8** |

**Ordering constraints inside MRs**, each a case where the test is the specification:

- in MR-A, **A-3, A-13 and A-14 are written before the pipeline**, and so are A-49's identity tests;
- in MR-C, **C-3 and C-7 are written before the runner**.

**MR-A was branched on 13 Oct 2026** from `main` at `6eadde6`, with head `0016_feed_health`. From here
**no Wave 4 branch is ever rebased onto anything** — the `fix/wave3-episode-outcome-closure` base used for
local planning is not a base any MR ships from. This record's B20 edits to `DECISIONS.md` and the Build
Plan are re-applied on top of `main` in MR-A's first commit, not carried across as a working-tree diff.

Each MR links its backlog item and requirement IDs, names the gate it closes, and attaches
`scripts/check` output. Unfinished work stays draft. No self-approval; no merging around a failed check.

**A migration's revision and `down_revision` are read from the actual head at branch creation, never
predicted.** The step before writing any migration is `alembic heads` on the freshly pulled `main`; that
head becomes the new revision's `down_revision`, and the new revision is numbered from it. So:

- MR-A's was determined at its branch creation: head `0016_feed_health`, so `0017_explanation_layer`;
- MR-C's is determined after **MR-A** has merged;
- MR-E's, if it needs one, after **MR-D** has merged.

Each is decided once, at its own branch creation, from a head that already exists. Nobody computes all
three in advance — that was the stacked model's habit, and it is the thing that had to be renegotiated
whenever the order moved.

The evaluation and identity labels in §2.1 are therefore **labels for the order and the content**, not
assigned identifiers. The order and the content are binding; the digits
are whatever the chain gives.

---

## 15 Exit evidence

Wave 4 is complete when, on the merge commit of MR-D:

1. `scripts/check --with-services --with-linux-shutdown` prints `ALL CHECKS RAN AND PASSED`.
2. The traceability matrix is **full**, not PARTIAL, and every declared level is evidenced.
3. The three meta-tests pass, including the state-machine test over **five** machines (sessions, episodes,
   jobs, runs, datasets — revision 2.13), and their negative suite still fails on each introduced omission.
4. Every path in §9 has its rejection test **paired with the acceptance case that proves the refusal was
   the right one**, and every lock-guarded path its race test.
5. **A-3, A-13, A-14, C-3 and C-7 pass.**
6. **A-9, A-20 and A-21 pass**: no enabled model call, secret or spend-triggering command exists; no
   provider tools are ever requested; and no test can instantiate the real client or read `GROQ_API_KEY`.
   If D5 closed, **A-10** has its G5a evidence; if not, A-10 is explicitly not closed and the reason is
   recorded.
7. **B10** is recorded, and **B10-2** shows no multi-agent compliance claim.
8. **C-10** shows no claim of calibrated significance, final accuracy or PERF-06 compliance.
9. **D-3** shows exactly five operations still answering `501`.
10. The §10↔§14 criterion-coverage check passes.
11. **The DDL-as-written check passes**: every `CREATE TABLE`, `CREATE INDEX`, trigger and procedure body
    in this record is extracted verbatim and applied to an empty PostgreSQL 16 database, in migration
    order, and the result matches the schema the migrations produce. Revision 2.6 exists because a
    procedure here wrote to a generated column declared twenty lines above it, and a probe of a
    *variant* schema had passed. A record whose own DDL has never been run together is unverified.
    **For MR-A (revision 2.11)** the executable form is §17: its `sql` blocks are applied verbatim, in
    order, to an empty database migrated to the branch-point head `0016_feed_health`, and the catalog —
    tables, columns, constraints, indexes, triggers, function bodies and settings, grants and the seeded
    rows — is compared with a database migrated to `0017_explanation_layer`. Every `CREATE TABLE` and
    complete `CREATE FUNCTION` for an MR-A object that appears in §4–§6 must equal its §17 text, so the
    narrative and the executable form cannot drift apart. **For MR-C (revision 2.12)** the same holds
    for §18 against the branch-point head `0017_explanation_layer` and `0018_evaluation_layer`.
12. **The key-resolution check passes**: every composite `REFERENCES tbl (cols)` in this record resolves
    to a `PRIMARY KEY` or `UNIQUE` declared on that table, or to a prior-wave key named in §2.1. Added
    after it found a four-column foreign key with no matching unique constraint.
13. **The restore drill passes across all five reference sources** (§8.2), re-reading every referenced
    object and re-hashing it against the digest its `payload_ref` encodes, with per-source counts
    reported; and the reference-column meta-test reports neither an unregistered nor a
    registered-but-absent column.
14. **The procedure-body checks pass**, both added in 2.10 because neither of that revision's defects
    was reachable by any earlier gate:
    (a) **lock order** — every `CREATE FUNCTION` body in this record takes its row locks in §7.1b's
    declared order, `backtest_runs → run_input_manifests → run_leases → the rows written under a
    lease`;
    (b) **scoped aggregates** — every `count(*)` inside a procedure that takes an identity parameter is
    filtered by that parameter.
    Both are **verified to fail** against the revision 2.9 body — the lock-order check reports
    `terminalize_run(): run_leases -> backtest_runs -> run_input_manifests` and the aggregate check
    reports `count(*) over run_case_inputs i with no identity predicate` — because a check that has
    never failed is not evidence.
15. **The git history shows serial delivery** (§14.1): each Wave 4 branch's merge base is a commit on
    `main` that already contains the previous MR's merge, every Wave 4 migration's `down_revision` is
    the head that existed when it was written, and no Wave 4 branch was rebased. Checkable with
    `git merge-base --is-ancestor <previous merge> <next branch point>` for each consecutive pair, and
    by `alembic history` being a single unbranched chain. This item exists because the rebase and
    renumbering work in Waves 2 and 3 was the avoidable cost the sequence is meant to remove.
16. **The provenance-retention proofs pass**, each on real bytes rather than on fixtures of digests:
    (a) the retained request bytes hash to `packet_sha256` and their length matches `canonical_bytes`;
    (b) an attempt cannot reference a packet without its retained artifact;
    (c) a schema-**valid** and a schema-**invalid** model response each retain the correct response
    artifact, byte for byte;
    (d) a `timeout` has **no** response artifact;
    (e) a snapshot whose `item_count` disagrees with its membership **fails at commit**, from either
    side of the relation.

A gate is not claimed without its evidence.

---

## 16 Change log

**2.14 — 13 Oct 2026.** The dashboard follow-up, on `feat/frontend-dashboard` from `main` at the MR-D
merge (`d14188e`), carrying a teammate's `feat/frontend-ui` work. Decisions by the owner, 13 Oct 2026.

| # | Change | Where |
| --- | --- | --- |
| 1 | **`discrepancies.observed_at`, beside `detected_at`.** `detected_at` keeps its meaning — when EDGEWISE made the detector decision (for a batch scope, the processing time) — and stays the audit, feed-order, filter and evidence-cutoff time. `observed_at` is new, immutable and NOT NULL: the triggering market snapshot's `received_ts`, with `observed_at <= detected_at` (`discrepancies_observed_before_detected`). Migration `0020_discrepancy_observed_at` backfills existing rows from their own detector input. The API's `observed_at` now serves the market time and a required `detected_at` field is added to `DiscrepancySummary` and `DiscrepancyDetail`; venue quote ages and first-party quote-age evidence are measured from `observed_at` (evidence method `observed-age-v2`, part of every source reference, so an item built by the earlier method is never silently reused). Found in the 13 Oct demo: all 18 discrepancies of a batch scope carried one processing timestamp, so the report aged quotes by the processing lag | §3, §5, §8; `0020` |
| 2 | **Runs from the dashboard: datasets and backtests only.** The UI may create and freeze a dataset and start a backtest through the three existing procedures; the controlled worker drains queued backtests under the same guards as live explanation (one process, the call cap, the model switch). There is **no** live-capture button and **no** direct explanation button: live explanations stay automatically queued by the detector and processed by the worker, and the UI shows their queued/deferred/done state | §7, §8.1 |
| 3 | **MR-E (Clerk) is withdrawn.** Wave 4 ends at MR-D; required auth stays fail-closed `501` and the development identities remain the only principals | §2, §14 |
| 4 | **The dataset list is open to any provisioned analyst; everything else about a dataset stays privileged.** `GET /api/eval-datasets` returns names, states, case counts, dates and the manifest digest — never a reference label — so a backtest is started by choosing a frozen dataset, not by typing an id. Detail (the labelled cases), the blinded packet, create and freeze remain privileged; a pending principal is still refused. The feed shows each episode once — its latest observation in full and the earlier ones in a compact table — since one explanation covers the episode | §8.1, §7.3; `routers/evaluation.py` |
| 5 | **Capture sessions started from the dashboard; supersedes row 2's "no live-capture button".** Owner decision, 14 Oct 2026. An administrator requests one bounded session (1–5 minutes, the mapped FOMC decision only) through one granted procedure, `request_capture_session`; the API records intent and never captures. A separate capture worker (`EDGEWISE_INGEST_MODE=requests`) claims the request, plans the session, attaches it and runs the runbook's L2 path — capture, seal, derive, detect under `live-policy-v2`, finalize — with the detector queueing one explanation per new episode when `EDGEWISE_DETECT_QUEUE_EXPLANATIONS=1`, so the explanation worker explains it under its own call cap. One request is open at a time (`capture_requests_one_open`); a second is `409`. A **live** request calls the venues only on a worker the operator started with `EDGEWISE_CAPTURE_ALLOW_LIVE=1`; otherwise it fails with a fixed sentence and no call is made. Failure reasons are fixed sentences, never provider or exception text. Two operations are added to the contract: `GET` and `POST /api/capture-requests` | §7, §8.1; `0021`, `app/ingest/capture_requests.py`, `routers/capture.py` |
| 6 | **The demo origin.** Owner decision, 14 Oct 2026: demonstration sessions are allowed if, and only if, they are labelled. `collection_sessions.origin` is `live` or `demo`, set when the session is planned and immutable. A demo session runs the same capture → derivation → detector path over a separate **demo mapping** (`config/demo/world-events-demo-mapping-v1.json`: politics & elections, geopolitics & world events; fictional provider keys) under its own demo policy (the v2 threshold and freshness, a 10 s cadence), and its transport generates each order book in the venue's own format: in each session one market per topic disagrees by 4–6 points and the rest agree. It makes no network call, never feeds venue health, never touches the FOMC markets (they stay live-only), and detects in its own scope (`wave2-demo-world`). The demo markets are inserted into a development database by the capture worker, never by a migration. `origin` is served on sessions, discrepancies, datasets (demo when any case is) and backtest runs (their dataset's), always derived from the capturing session and never typed by a client, and the dashboard shows **Demo** wherever such a record appears. `mode` (live/replay) keeps its meaning: a demo session's discrepancies are processed by the live detector path, so they appear in the feed, labelled. Demo records are never evidence for a live gate or metric | §5, §8, BR-08; `0021`, `app/ingest/demo_world.py` |
| 7 | **First-party evidence method `observed-age-v3`.** Owner decision, 14 Oct 2026, after every explanation came back `liquidity_driven`. Two facts the evidence left out: (a) Kalshi publishes resting **bids** on both sides of a binary market, so its YES ask is the complement of its NO bid; v2 recorded no ask and reported every Kalshi book as `one_sided` with no spread, which reads as missing liquidity. v3 states the ask as implied by the opposite outcome's bid, with `ask_basis` (`direct` or `implied_from_opposite_bid`) so the basis is never hidden; (b) the detector compares only quotes inside the 70 s freshness reference, so `beyond_freshness` is always false on a qualifying discrepancy; v3 adds each quote's `older_than_freshest_quote_by_seconds`, so a lagging venue is visible. The method is part of every source reference, so no v2 item is reused. The model instruction is unchanged. Explanations already committed under v2 — the live FOMC episodes and their backtests — are immutable and stay as they ran | §8, decisions 3–4; `app/explain/first_party.py` |
| 8 | **Demo markets cover every explanation class; evidence method `observed-age-v4`; simulated demo news.** Owner decision, 14 Oct 2026. (a) Each quote-age item also states whether its lag behind the freshest compared quote exceeds the live policy's **alignment window (15 s)** — quotes further apart are not from the same poll cycle — so a lagging venue is stated against an approved reference, not left to inference; the freshness flag is unchanged. (b) The six demo markets carry two stories per class: a thin Kalshi book (liquidity), a Polymarket book ~50 s behind with equal depth (stale pricing), and a fresh, deep repricing after a **simulated headline** (information). (c) The headline comes from `config/demo/world-events-demo-news-v1.json` through a separate source, `edgewise-demo-simulated-news`, marked simulated in its id, title and body and labelled "Simulated demo news (not real reporting)" on the report. It is bound **only** to an episode whose session has origin `demo`; a live episode never receives it, so live evidence stays first-party only and `information_driven` stays refused for live explanations (rev 2.13). The model instruction is unchanged; the classification is the model's own, and an `unresolved` answer stands | §8, decisions 3–4; `app/explain/demo_news.py`, `app/explain/first_party.py`, `app/ingest/demo_world.py` |
| 9 | **Feed health between sessions: a reachability probe.** Owner decision, 14 Oct 2026: a venue that can be fetched shows **Up**, one that cannot shows **Down**, instead of *No data* outside a session. Captured-data health (Wave 3 §4) is unchanged and still binds to the latest live session. Between sessions the capture worker — only when the operator enabled live capture — sends one GET every 30 s to each venue's public status endpoint (TLS verified, no key, no market data, no body kept) and records reachable or a fixed failure kind (`timeout`, `connect_failure`, `tls_failure`, `http_error`, `transport_failure`) through one granted procedure into append-only `venue_probes` (migration 0022). `VenueHealth.reachability` serves the latest probe under 90 s old, else null. The dashboard shows the session's own state during a session; between sessions, Up or Down from the probe with "checked N s ago"; with neither, *No data*. A probe never overrides a session's state and never enters the session's health history | §4 (Wave 3), MON-01; `0022`, `app/ingest/venue_probe.py` |
| 10 | **Export a discrepancy report (client-side).** Owner decision, 14 Oct 2026. The report page offers *Export report* as JSON (`edgewise-discrepancy-report-v1`, nested) or CSV (one row per venue quote), built in the browser from the report as served: event and outcome, venue prices with quote and observation times, threshold reference, explanation state, classification and confidence, cited evidence metadata, `origin`, and flags (`experimental`, uncalibrated confidence, demo threshold, simulated market data, simulated news cited, never a trading recommendation). No field is recomputed; no API operation or contract change; CSV cells that could run as spreadsheet formulas are written as text. The backtest CSV export (`/api/exports/{run_id}.csv`) is unchanged | §8; `src/frontend/src/lib/reportExport.ts` |

**2.13 — 13 Oct 2026.** MR-D's first commit, on `chore/wave4-integration-exit`, branched from MR-C's
local tip (`ea0c25e`) and **dependent on MR-C**. Four decisions and one design correction, approved by the
owner on 13 Oct 2026, written before any MR-D code.

| # | Change | Where |
| --- | --- | --- |
| 1 | **Concurrency: a scoped deferral.** Exactly one explanation worker runs, processing one job at a time; it refuses to start unless `EDGEWISE_LLM_MAX_CONCURRENCY = 1`. This is documented as a **process-local** setting. **No database-wide cross-worker guarantee is claimed**; that remains later work | §4.5, §14 |
| 2 | **Wave 4 exit.** The offline full gate is MR-D's implementation evidence. The bounded live session is a separately recorded demonstration/acceptance step, run only with the owner's explicit approval on a personal network. Wave 4's live path is **not** called proven until that run succeeds | §14, §15 |
| 3 | **First-party evidence, no new thresholds.** The evidence source reads only stored market data — `discrepancy_quotes` → `outcome_quotes.venue_observation_id` → `venue_observations` — and emits deterministic facts. **Stale pricing:** each quote's age at detection against the already versioned live-policy freshness reference, **70 s** (`config/wave2/live-policy-v1.json`), whose policy reference is carried in the evidence. **Liquidity:** observed facts only — bid/ask availability, spread, displayed depth, and a one-sided or empty book — labelled **liquidity context, not proof of a liquidity cause**. No numeric spread or depth threshold is introduced; a future one needs its own approved policy and version. Evidence binds before inference; no web, news or tool call exists. Every explanation stays `experimental` | §5 |
| 4 | **`information_driven` is retained in the B19 contract** for future compatibility, but the validator **rejects** it when every bound evidence item is first-party market data. MR-D's source therefore permits only `stale_pricing`, `liquidity_driven` or `unresolved`; insufficient evidence is `unresolved`. A future approved news source adds the evidence capability `information_driven` needs | §4.6, §5 |
| 5 | **Automatic explanation is created by the detector, drained by the worker.** When the live detector produces a new eligible live episode revision, it creates the queued job **in the same transaction**, through `create_live_explanation_job`, whose one-job-per-live-episode-revision key makes it idempotent. The worker drains queued live jobs on startup and then serially, so jobs produced while it was down are recovered. Nothing backfills historical episodes during migration or deployment. Retries reuse the bound snapshot and packet; `EDGEWISE_LLM_ENABLED = false` leaves jobs queued; a budget or daily-limit stop **defers** the job (`budget_exhausted`, `daily_call_limit`), never `unresolved`. Known limit: a job left `running` by a crash mid-call is not resumed automatically — its reservation is reclaimed at expiry and the job is reported for the operator | §4.4, §5.4 |
| 6 | **The sweep's liveness gate, approved by the owner on 13 Oct 2026** (corrected after review). It refuses while: a capture session is `active`, `closing` or `draining`; any explanation job is `running`; any explanation attempt has no result; a **poll** attempt has no result **and its session is neither `sealed` nor `failed`** — a sealed session's `no_result_at_seal` attempts are permanent and must not block the sweep forever; any budget reservation is unsettled; or a current lease's run is `running`. The lease condition is the A-44 condition made explicit, not a narrowing: `terminalize_run` supersedes the current lease before the terminal transition, under the lock order `backtest_runs` → `run_input_manifests` → `run_leases`, and `run_lifecycle()` refuses any terminal transition while a current lease exists (path `199`), so a terminal run never holds one and a stale capability cannot write after terminalization (A-47, path `203`). **The original row 6 said `terminalize_run` does not supersede the lease; that was wrong and is withdrawn.** The five-source inventory and `min_age` are unchanged | §8.2, paths `193`, `199`, `203` |
| 7 | **D-5 registers two more state machines**, `backtest_runs` and `eval_datasets`, from `run_lifecycle()` and `eval_dataset_lifecycle()`, each with a driver and an entry predicate (`running_requires_a_final_manifest`, `frozen_requires_its_digest`); exit item 3 now counts five machines. **D-8** is the Wave 3 §10↔§14 check re-run against this record (`tests/meta/test_wave4_criteria_coverage.py`) | §10, §15 |
| 8 | **A spent process-level call cap stops locally, with no money (owner, 13 Oct 2026).** When `EDGEWISE_EXPLAIN_MAX_CALLS` is spent, the pipeline checks the client's capacity **before** `begin_attempt`, so the next attempt — a first attempt or a retry — is never created: no reservation, no settlement, no provider usage and no ledger charge. The job is deferred with the new reason **`local_call_cap`** (migration `0019_local_call_cap` widens `explanation_jobs_defer_reason_listed`; downgrade refuses while any job carries it), visible as `deferred` on the report and by reason in `live_preflight --status`. An attempt actually handed to the provider whose answer is unknown (timeout, provider error) keeps the existing conservative path: its reservation is settled `reclaimed` and charged in full | §4.4, §5.4 |
| 9 | **The live detector threshold is 0.01 (owner decision, 13 Oct 2026).** `config/wave4/live-policy-v2.json` (`wave2-live-policy-v2@eab6a85dabf2`) carries every value of `live-policy-v1` unchanged except `detector_threshold`, 0.05 → **0.01**; v1 stays as history. Basis: four bounded sessions at 0.05 found no qualifying gap, the two venues' aligned quotes sitting a steady ~0.0101 apart (max 0.0101, none at 0.02). The first-party evidence cites v2's freshness reference; the preflight passes only v2's threshold with a `threshold_ref` that still hashes its body; the runbook runs under v2. Flags stay `experimental`: no calibration or significance is claimed (B7), and a flag at 0.01 may reflect the venues' standing offset rather than an informative divergence. The demo session of 13 Oct ran under the separately versioned `demo-policy-0.01` before this adoption (same threshold, a different file) | §5, §15; `WAVE-04-DEMO-SCRIPT.md` |

**2.12 — 13 Oct 2026.** MR-C's first commit, after MR-A merged. Five decisions (§2.3), one DDL
correction, and MR-C's executable DDL.

| # | Change | Where |
| --- | --- | --- |
| 1 | **B21**: dataset cases carry the IN-04 fields, keyed by their discrepancy | §2.3 (1), §7.3, §18.2, path `210`, C-22, B21-1 |
| 2 | **Runs pinned at creation from the frozen dataset**, every case explained at **its own cutoff**; methods and transform versions persisted; PROC-06 refusals in the creation procedure | §2.3 (2), §7.1, §18.3, §18.9, C-21, C-23 |
| 3 | **`run_case_inputs` corrected**: the case's own `cutoff_at` plus `run_cutoff_at` keyed to the run, `cutoff_at <= run_cutoff_at`; the 2.11 key forced every case onto the run's cutoff | §2.3, §7.1a, §18.5, path `102` |
| 4 | **Development-only `dev:` analysts** for the disabled-auth principals; principal → `clerk_user_id`; `AUTH_MODE=required` unchanged | §2.3 (3), C-23 |
| 5 | **`eval_datasets.manifest_sha256`**, digested at freeze over the ordered cases, exposed as `sha256:<hex>` | §2.3 (4), §18.2, path `212`, C-22 |
| 6 | **`clv` unavailable with its reason** — the contract's `Figure` already allows it | §2.3 (5), §7.4 |
| 7 | **`terminalize_run` takes a reason** for `failed`, recorded in `backtest_runs.failure_reason` (the contract's `BacktestDetail.failure_reason`); trigger functions that lock rows the worker cannot lock are `SECURITY DEFINER` with a pinned search path; `fence_current_lease` short-circuits a live job; `fence_through_job` also serves the `explanation_jobs` UPDATE sibling; `pgcrypto` supplies the 256 random bits | §18 |
| 8 | **The three-role model lands**: `edgewise_owner` (NOLOGIN) owns every application table, view, sequence and function; `evaluate_feed_health` gains `pg_catalog` in its search path | §7.1a, §18.10 |
| 9 | **Found while building MR-C's tests: adding the generated `session_derivations.is_complete` broke every derivation completion.** Wave 2's `enforce_derivation_transition()` compares `to_jsonb(NEW)` with `to_jsonb(OLD)`, and a STORED generated column is NULL in `NEW` inside a BEFORE trigger — the record's read-late trap, a third time. `0018` re-creates the function with `is_complete` excluded from that comparison and nothing else changed; its downgrade restores the original | §18.1 |
| 10 | **C-13 restated with path `102`**: a case input binds one immutable snapshot at **the case's own** cutoff, at or before the run's provenance cutoff; the 2.11 wording ("at the run's cutoff") described the defect row 3 corrects | §15 C-13 |
| 11 | **Wave 1's no-write-path meta-test evolves, it is not dropped.** The API serves exactly three writes (§8.1); each is ONE granted procedure (`create_eval_dataset`, `freeze_eval_dataset`, `create_backtest_run`) called from `app/evaluation/commands.py`, outside `app/api`, whose SQL is only `SELECT <procedure>(`. `app/api` still imports no driver outside its two read modules and holds no data-modifying statement. The only non-GET stubs left are `PUT /api/config` and `PUT /api/prefs` | §8.1; `tests/meta/test_api_has_no_write_path.py` |
| 12 | **B21 in the contract**: `EvalDatasetCreate.cases[]` is `EvalCaseInput` (the six IN-04 fields a caller supplies; the labeller is the caller, never client-asserted); `EvalDatasetDetail.case_ids` becomes `cases[]` of `EvalCase` (with `labeller_id`); the dataset's `name` is stored as `eval_datasets.slug`; `scripts/check_contract.py` asserts the fields (B21-1) and that no fixture serves `clv` as a number. The development principals are renamed `dev:analyst` and `dev:admin`, so they resolve to the `dev:` rows and can never collide with a Clerk id | §2.3 (1), (3), (5); C-22, B21-1 |
| 13 | **Metric definitions as implemented** (`wave4-metrics-v1`, Build Plan §15): coverage = supported attributions ÷ all dataset cases; accuracy = prediction equals reference ÷ cases whose reference is not `ambiguous` (abstentions, failures, deferrals and unfinished cases score incorrect); ambiguity = `ambiguous` references ÷ all cases. **To confirm:** EVAL-04's wording "unresolved/ambiguous reference cases" is read as the `ambiguous` label, per Build Plan §15 and §7.3 — an `unresolved` reference is scorable. `GET /api/analytics` serves the latest **completed** run's figures and never merges runs; with none, every figure is unavailable with the reason `no completed runs` | §7.4; C-8, C-9 |
| 14 | **Replay with the model path disabled** defers each case's job with `provider_unavailable` before any reservation — never classified, never sent — and the case's outcome is `deferred`, scored as not covered. A job bound under a lost epoch can never finish and is scored `failed` under the recovering epoch; its epoch-1 binding is retained. `attempted_count` counts cases whose job made at least one provider attempt | §5.4, §7.1a, §7.2; C-3, C-11 |
| 15 | **Known limit, fail-closed:** `uq_run_explanation_job` allows one job per episode revision per run, so two cases whose discrepancies share an episode revision cannot both be bound in one run — the second `bind_case` is refused and the run ends `partial`. Datasets should hold one case per episode revision until this is decided | §18.6 |
| 16 | **Not registered yet: PROC-08 and PERF-06** — no MR-C test can exercise either, so neither is claimed. The blinded packet's `evidence[]` is empty until MR-D binds first-party evidence | §11 |
| 17 | **EVAL-04 decided (user, 13 Oct 2026): the ambiguity rate counts only `ambiguous` references.** An `unresolved` reference is a valid, scorable label — the correct model result can itself be `unresolved` — and is never collapsed into ambiguity; row 13's "to confirm" is closed. The model's own `unresolved` outcomes are reported as a separate figure, **`model_unresolved`** = cases whose outcome is `unresolved` ÷ all cases, never combined with ambiguity. `AnalyticsFigures` gains the field in the contract, its fixtures and the frontend types | §7.4; C-9, EVAL-04 |
| 18 | **One case per episode revision, enforced when a case is added — supersedes row 15 (user, 13 Oct 2026).** `eval_cases` stores the case's `episode_id` and `episode_revision`, resolved by `create_eval_dataset` from the discrepancy and held to it by the composite key `eval_cases_episode_provenance` onto `discrepancies (id, episode_id, episode_revision)` (a new unique key on that immutable table); `eval_cases_one_case_per_episode_revision` makes the pair unique per dataset. A duplicate refuses the whole dataset before it exists — no draft, and so never a run — and the API answers 422. `uq_run_explanation_job`'s `bind_case` refusal stays as a fail-closed backstop that a frozen dataset can no longer reach | §7.3, §18.2, §18.9 |

---

**2.11 — 13 Oct 2026.** A **delivery re-sequencing** decided by the team — core first, Clerk last — and
the five decisions it forced, recorded before any MR-A code.

| # | Change | Where |
| --- | --- | --- |
| 1 | **Order is MR-A → MR-C → MR-D → MR-E.** The Clerk-first MR-B is withdrawn; its Clerk work is MR-E, last. The MR-B → MR-A dependency was on the `analysts` **table**, which MR-A now creates itself, so it is no longer actionable | header, §2, §2.1, §14 |
| 2 | **`public` schema everywhere.** The record's `pg_catalog, edgewise` search paths and `table_schema = 'edgewise'` queries named a schema `main` has never had | §2.2 (1), §4.4, §5.2a, §7.1a, §8.2 |
| 3 | **MR-A creates `edgewise_worker` only**; `edgewise_owner`, the role hardening and the A-29 lint stay MR-C's. Definer functions are owned by the migration role, which owns the tables | §2.2 (2), §7.1a, §17.1, §17.12 |
| 4 | **Replay work fails closed until MR-C**: `assert_capability` refuses every run-scoped job. A-24 is split: A-24 (commit before call, fail-closed) is MR-A's, A-24b (lost-lease refusals) MR-C's | §2.2 (3), §10, path `209` |
| 5 | **MR-A registers its three payload sources in the existing sweep**; the Wave 2 repair, inventory meta-test, liveness expansion and restore drill stay MR-D's | §2.2 (4), §8.2 |
| 6 | **Internal identity is explicit**: `analyst_kind`, a nullable unique `clerk_user_id`, a `system_key`, one seeded system analyst, no fake Clerk identifier. Paths `88`, `89` amended; `206`, `207` added; criterion A-49; B-7 moves to MR-A with the table | §6.0, §9, §10 |
| 7 | **`explanations` gains `attempt_no` and `is_ok`** with the `(job_id, attempt_no, is_ok)` key §4.3 and path `155` already relied on — the 2.10 DDL had no such columns, so the key could not resolve | §4.2, §17.9 |
| 8 | **A bound snapshot accepts a no-op UPDATE**, compared on plain columns, because `bind_job_evidence`'s `coalesce` re-stamps an already frozen snapshot when a second job binds it; the item guard is a definer function because `FOR SHARE` needs UPDATE privilege the worker does not hold | §5.3, §17.5 |
| 9 | **A job is created `queued`** (path `208`), and `settle_attempt` derives the cost and classifies `over_bound` itself, so no caller-supplied figure can make the post-call insert fail | §4.4, §17.10, §17.11 |
| 10 | **Each MR registers its own requirement IDs**, because the traceability run fails a registered ID with no test | §11, D-7 |
| 11 | **§17 is MR-A's executable DDL**, and the DDL-as-written gate applies it and compares catalogs; procedure signatures the record left as `(...)` — `begin_attempt`, `commit_explanation`, the transition and reclaim procedures — are now written out | §15 (11), §17 |
| 12 | **Cross-worker concurrency enforcement is deferred to MR-D.** MR-A enforces caps and daily calls in the database and is serial by construction (G5a only); it does not claim `EDGEWISE_LLM_MAX_CONCURRENCY` is enforced across workers | §4.5, §14.2 |
| 13 | **B10 and B19 approved 13 Oct 2026** (reported by Aarnesh). B10's design is not implemented, so B10-2's no-claim lint stays in force | §3, §10 |

**Why this round is a record change and not an implementation detail.** Every one of the five decisions
is a place where implementing the record literally would have meant either inventing a rule (a fake
Clerk identifier, a schema nobody created) or shipping a known defect (blobs the sweeper deletes). The
rule from 2.6 applies: the record is what MR-A is judged against, so it has to say what MR-A does.

---

**2.10 — 12 Oct 2026.** Two P0s in the `terminalize_run` body written in 2.9. Both are mine, both sit in
code the DDL gate applies without complaint, and neither is the kind of thing a structural check finds.

| # | Defect in 2.9 | Fix |
| --- | --- | --- |
| 1 | **The `completed` precondition counted unsettled cases across every run.** `SELECT count(*) FROM run_case_inputs i WHERE NOT EXISTS (…)` had no `i.run_id = p_run`, so one unfinished case anywhere refused completion everywhere — and the exception message still interpolated `p_run`, so it read as a correct per-run refusal | §7.1a: `WHERE i.run_id = p_run AND NOT EXISTS (…)`. Verified: Run A with every case settled now **completes** while Run B has an unsettled case, and Run B is still refused `completed` for its own. Path `204` |
| 2 | **It locked in the reverse order from `acquire_run_lease`** — lease then run, against run then lease — which is a deadlock against concurrent recovery. **Reproduced** on two live connections: `ERROR: deadlock detected` | New §7.1b declares **one global order**, `backtest_runs → run_input_manifests → run_leases → the rows written under a lease`, with a table of every procedure and trigger that obeys it and a lint asserting no function locks `run_leases` before `backtest_runs`. `terminalize_run` is rewritten to take the run first. Verified: the identical interleaving produces **zero deadlocks**, the transactions serialise, and the loser is refused on a non-running state. Path `205`, criterion **A-48** |

**Why the 2.9 probe passed.** Twelve cases, all green, both defects present. The cross-run leak was
invisible because K3 terminalized Run A before Run B existed, so the global count happened to be zero at
that moment — and when K9 did refuse, the message named the run I had passed in, which read as the
intended behaviour. The deadlock was invisible because every case ran on **one connection**, and a lock
order is only wrong when two transactions disagree.

So the discipline that has caught most things this wave — pairs, fresh rows, assert which constraint
fired — does not reach either of these. **A single-session probe cannot test a lock order, and a
single-row fixture cannot test a predicate's scope.** Both now have a rule: any procedure taking two
locks gets a two-connection test in both orders, and any aggregate inside a procedure gets a second,
unrelated row that must not change the answer.

**And the error message was part of the defect.** A message interpolating an identifier while reporting a
figure computed without it is a message that lies exactly when it matters. The figure and the identifier
must come from the same predicate.

---

**2.9 — 12 Oct 2026.** One P0, which **revision 2.8 introduced**, plus the DDL that should have let the
gate catch it.

| # | Defect in 2.8 | Fix |
| --- | --- | --- |
| 1 | **A terminal run kept its lease for ever, permanently blocking the orphan sweep.** 2.8 added "a `run_leases` row with `superseded_at IS NULL`" to the sweep's liveness gate, and nothing on the terminal path supersedes it — the only `superseded_at = now()` in the record is inside `acquire_run_lease`, for *expired* leases. So one completed backtest stopped all artifact cleanup, for ever | §7.1a: the lifecycle trigger now **refuses a terminal transition while a lease is current**, and `terminalize_run(p_run, p_capability, p_state)` is the capability-guarded procedure that atomically locks the current lease, proves the caller holds it, validates the final manifest and PROC-02's settlement precondition, **supersedes the lease, then transitions the run**. Superseding first means the fence refuses every run-worker write from that point, so the interval between the two statements is closed in the safe direction. Paths `199`–`203`; criterion **A-47** |

**The run lifecycle trigger was prose, and that is why this survived two rounds.** The explanation-job
lifecycle got a full function body in 2.5; the run lifecycle was described in sentences through 2.4 and
never written out. A function body that cannot be extracted is invisible to the DDL-as-written gate
(§15, item 11), so the gate had nothing to check and the missing supersede was unreachable by any
automated check in this record. **`run_lifecycle()` is now written out in full.** The general rule: if a
guard matters enough to describe, it matters enough to make extractable.

**And the first draft of the new guard was dead code.** I wrote `IF NEW.is_terminal THEN`, which never
fires: a **STORED generated column is computed after BEFORE triggers run**, so `NEW` holds NULL for it.
The terminal transition was accepted with a live lease and two dependent cases passed for the wrong
reason. Isolated with a `RAISE NOTICE` probe — `OLD.is_term=f | NEW.is_term=<NULL>` — and rewritten
against the plain `NEW.state`. The record's other triggers read only `OLD.is_terminal`, which is correct;
audited across every trigger body.

This is the second generated-column trap in four revisions, after 2.6's `UPDATE … SET is_bound = true`.
Generated columns are write-once *and* read-late, and both halves have now cost a revision.

---

**2.8 — 12 Oct 2026.** One P0, and it is the first in this series that lands on **merged code** rather
than on the plan. It also retracts two claims revision 2.7 made.

| # | Defect | Fix |
| --- | --- | --- |
| 1 | **The content-addressed store is outside PostgreSQL, and `sweep_orphans()` would delete Wave 4's artifacts.** Its referenced set is built from one column, `poll_responses.payload_ref` (`src/backend/app/ingest/payload_store.py:181`), so every blob referenced only elsewhere is deleted once past `min_age`. No foreign key can prevent it: a composite key proves the *metadata row* exists, not the blob | New §8.2. The inventory becomes **five** declared sources, reconciled against the catalog by a meta-test **in both directions**; the liveness gate widens from capture sessions to any `running` job, unsettled attempt, unsettled reservation or live run lease; the call-site write-then-reference ordering is stated as an invariant with the rollback orphan named as the intended outcome; and the restore drill walks all five sources, re-reading and re-hashing each object. Paths `193`–`198`; criteria **A-43** to **A-46** |

**Two claims retracted.** Revision 2.7 said "an attempt cannot cite a packet whose bytes were never
retained" and "never deleted while any row references it". Both overstate what the schema can do. The
first is now: the foreign key makes the **metadata row** mandatory, and the blob's existence rests on the
call-site ordering plus the sweep inventory. The second is a property of `sweep_orphans()`'s inventory,
not of the schema — which is exactly why that inventory is now catalog-checked.

**And following the P0 one table further found a defect in merged Wave 2 code.** The review named four
reference sources; there are **five**. `poll_attempt_results.response_payload_ref` was added by
`0012_http_response_evidence`, and `capture_worker._write_result` stores a blob for it — its own comment
says *"including for HTTP errors"*. A `poll_responses` row is written only for a successful capture
(`capture.py:119` refuses the insert when the outcome is not `ok`), so for an HTTP error the **only**
reference to that blob is the column the sweep does not consult. **The sweep therefore deletes the
HTTP-response evidence that `0012` exists to preserve.** Verified against a schema holding all five: the
current inventory protects one reference and leaves four unprotected. The repair is carried in MR-D and
named as a Wave 2 defect rather than folded into Wave 4's own additions.

**One thing stated plainly that earlier revisions left implicit.** The liveness gate can only see what
has already committed, so a worker between `PayloadStore.put()` and its first insert is invisible to
every query in it. What actually covers that window is `min_age` — a blob younger than it is never swept,
referenced or not. The two guards cover different failure modes and §8.2 says so rather than implying
either is sufficient.

---

**2.7 — 12 Oct 2026.** Two provenance P0s and one tightening. Both P0s are the same omission in two
places: **a digest was treated as the artifact.**

| # | Defect in 2.6 | Fix |
| --- | --- | --- |
| 1 | **The request packet was hashed and counted but never retained.** A SHA-256 proves bytes only while the bytes exist, and `prompt_ref`, `schema_ref` and `model_ref` cannot reconstruct the exact request indefinitely — a template reference is a version label, not rendered bytes, and the evidence packet's serialisation changes between releases | §4.3: `explanation_request_packets` gains `payload_ref`, **generated from** `packet_sha256` as `'sha256:' \|\| encode(…)`, so the store reference and the digest cannot drift; `canonical_bytes > 0`, keyed with the digest so the token count is bound to the retained bytes; `UNIQUE (payload_ref)` so one object serves one packet; append-only. An attempt already resolves that row, so it **cannot cite a packet whose bytes were never retained**. Paths `183`–`185`; criterion **A-41** |
| 2 | **The provider's response artifact was not retained**, which loses auditability exactly where it matters most — a malformed body, a schema-invalid payload or a provider error is the thing an analyst needs to read, and the parsed columns cannot reconstruct it | §4.3: `llm_response_artifacts`, content-addressed the same way, append-only, written **before parsing or settlement** so a body that fails to parse is already stored when the parse fails. Three CHECKs on the result: any outcome reached by reading a body (`ok`, `invalid_output`, `schema_violation`, `citation_invalid`, `over_bound`) requires its artifact; reported usage requires one; and a `timeout` must **not** have one, because a timeout is the absence of a complete response. `provider_error` is permitted either way — a connect failure has no body, an HTTP 500 has one. Paths `186`–`189`; criterion **A-41** |
| 3 (P1) | **`evidence_snapshots.item_count` was writable metadata** with nothing reconciling it against `evidence_snapshot_items`, so a frozen artifact could quietly misstate its own size | §5.2: a deferred constraint trigger on **both** sides, the same device as `explanations.citation_count`. It cannot be a generated column, because a generated expression may not read another table. Paths `190`–`192`; criterion **A-42** |

**Both P0s were verified on real bytes, not on digest fixtures.** A 69-byte canonical packet was stored
and its `payload_ref` compared against `'sha256:' || encode(sha256(bytes),'hex')` — equal; re-reading the
retained bytes reproduced the primary key and the stored length. The response cases used an actual
48-byte valid JSON body and an actual truncated `{"catgory":"oops"` to show that the **invalid** body is
retained too. Writing a digest fixture would have proved the constraints and nothing about the retention.

**And I repeated the 2.4 PL/pgSQL finding in a new function.** The first `reconcile_item_count()` selected
its key with a `CASE` expression over `TG_TABLE_NAME` and failed with `record "old" has no field
"snapshot_id"` — the identical defect, in the identical construct, four revisions after I wrote the rule
into this document. Rewritten with `IF` statements. Noted here because the frequency is the signal: a
lesson recorded in prose is not a lesson applied, and this one now belongs in the `scripts/check` lint
rather than in my memory.

**A fourth hardcoded surrogate key, in the same session.** The `item_count` probe used `snapshot_id = 1`
after rolled-back transactions had advanced the sequence, so three cases ran against a nonexistent
snapshot. Re-run with `RETURNING id … \gset`. Fourth occurrence after the lesson was written three times.

---

**2.6 — 12 Oct 2026.** Three blockers and two tightenings. The first blocker is a **procedure that could
not have executed**, and the reason it survived a probe is recorded below, because it is the most useful
thing in this round.

| # | Defect in 2.5 | Fix |
| --- | --- | --- |
| 1 | **`bind_job_evidence()` could not run.** `evidence_snapshots.is_bound` is a generated column and the procedure executed `UPDATE … SET is_bound = true, bound_at = now()`. PostgreSQL refuses outright: `column "is_bound" can only be updated to DEFAULT`. The DDL and the procedure in the same section contradicted each other | §5.2a writes **only `bound_at`**, and `is_bound` derives to true — verified. `coalesce(bound_at, now())` keeps the first freeze instant, so binding a snapshot already bound to another job is idempotent rather than a re-stamp |
| 2 | **Citation-count integrity held only for the initial commit.** The deferred reconciliation was declared `AFTER INSERT ON explanations` alone, so it caught "declare 2, insert 1" inside `commit_explanation()` and then nothing rechecked. A later valid `explanation_evidence` row left the count silently wrong | §4.2a attaches the reconciliation to the **citation side** as well — `AFTER INSERT OR UPDATE OR DELETE ON explanation_evidence`, deferred — with UPDATE and DELETE listed defensively so that removing the append-only trigger could not silently remove the reconciliation too. And the boundary is privilege, not the net: `INSERT`/`UPDATE`/`DELETE` on `explanations` and `explanation_evidence` are **revoked from both application roles**, making `commit_explanation()` the only writer. Paths `177`, `180`; criterion **A-39** |
| 3 | **The binding procedure could bind a terminal or already-running job.** It locked the snapshot and only *read* the job's cutoff, so a failed or deferred job could acquire a new "pre-inference" binding after the fact — which made "bind before inference" a convention | §5.2a locks the **job** `FOR UPDATE` first and requires `state = 'queued'`, no existing binding and no existing attempt. The third precondition is **defence in depth and the record says so**: `explanation_attempts` foreign-keys to the binding, so a job with an attempt necessarily has one, and the already-bound check fires first. Paths `175`, `176`; criterion **A-38** |
| 4 | **The retry rule had a hole and the matrix was writable.** `retry_count` was only constrained on `running → queued`, so a worker could reset it to zero on `running → failed` and the bound would never bite. And a data table anything can INSERT into is not a policy boundary — a row would legalise `done → queued` | §4.1a: `retry_count` may change **only** on `running → queued` and **only** by exactly one, with a no-transition change refused as well. The matrix gets an append-only trigger installed **after** its seed rows plus revoked DML, so the migration writes it and nothing else does — and dropping that trigger is a reviewable act. Paths `181`, `182`; criterion **A-40** |
| 5 | **Citation order was not fully validated.** `cited_ordinal >= 1` with uniqueness permits `{1, 3}` at a count of 2 | The deferred check now asserts the count **and** contiguity: ordinals exactly `1..n`. Path `178`, criterion **A-39** |

**Why a probe did not catch the first one, which is the lesson.** My probe schema declared
`is_bound boolean NOT NULL DEFAULT false` with a `CHECK (is_bound = (bound_at IS NOT NULL))`. The
procedure body I then wrote into the record was copied from that working probe — but the DDL I wrote into
the record used a **generated** column, which is the better design and the one I kept. So I verified a
*variant* of what I wrote down, and the two halves of the same section had never been run together.

The rule this produces is sharper than "probe it": **probe the DDL as written, not a convenient
rewrite of it.** A probe whose schema differs from the record in any respect proves something about the
probe. Exit-evidence item 11 now extracts the record's own DDL and procedure bodies and applies them to
an empty PostgreSQL 16 database in dependency order, then compares the catalog against what the record
declares.

**Running it for the first time found three more defects, all of which five review rounds and I had read
past:**

| Found by the DDL-as-written check | Why it mattered |
| --- | --- |
| `done_job_has_explanation()` was **named by a `CREATE CONSTRAINT TRIGGER` and never declared** | §4.1a's second `done` precondition — that a `done` job must have a committed explanation — did not exist. The body was in my probe and was never carried into the record |
| `capability_sha256` was declared **both** in the `run_leases` table and added again by `ALTER TABLE` | the migration would fail on `column … already exists`; §7.1a's ALTER was 2.3 residue left behind when 2.4 put the column in the table |
| `no_reservation_under_fault()` was declared **twice — and the second copy was the defective predicated version** | the worst of the three. A reader working top to bottom through §4.4 would have implemented the guard the interleaving test had just disproved, because the broken form appeared *after* the fixed one |

After the fixes the check reports **no missing tables, functions, triggers or indexes**. The third finding
is the argument for the check existing: prose can retract a design, and a second code block can
reinstate it silently.

**And the contiguity gap is the same shape as `uq_live_detector_scope` in Wave 2.** "Unique and positive"
felt like it pinned the ordinals the way `UNIQUE (a, b, nullable_c)` felt like it pinned one live row.
Both are true statements about each row that say nothing about the set.

---

**2.5 — 12 Oct 2026.** Five P0s, one P1 and two cleanups. The P1 is residue from my own 2.4 edit, and the
interleaving test found a locking defect in a guard I had written two revisions earlier.

| # | Defect in 2.4 | Fix |
| --- | --- | --- |
| 1 | **The bound evidence packet was not bound to the provider request.** `explanation_job_evidence.packet_sha256` and `explanation_attempts.packet_sha256` were **independent columns**, so an attempt could send a different, well-formed packet from the one recorded as bound — and BR-07 provenance would describe a request never made. The binding row was mutable, and nothing set `bound_at` atomically with it | §5.2a: `UNIQUE (job_id, packet_sha256)` on the binding and a composite FK from the attempt onto it, so **the sent packet must be the bound packet**; the binding's packet must itself be a counted packet, so the reservation bound is computed from the same bytes; `evidence_snapshots.is_bound` as a generated column with the binding keyed to it, so a binding cannot name an unfrozen snapshot. One `bind_job_evidence` procedure locks the snapshot `FOR UPDATE`, freezes it, and inserts the binding in the same transaction; the binding row is **append-only**. The soundness argument is stated: the packet is a pure function of the bound snapshot, `prompt_ref`, `schema_ref` and `model_ref`, which is what makes replay reproducible at all. Paths `160`–`164`; criterion **A-35** |
| 2 | **Citations were validated and never stored.** §4.6 checked every cited id against the bound snapshot and then persisted nothing; `explanations` held a snapshot id, so a reader could see *which snapshot* but never *which sources*. An audit trail that stops one level above the evidence is not one | §4.2a: append-only `explanation_evidence`, one row per cited item with its `cited_ordinal`, and **four composite keys each closing a different lie** — the citation cannot name a nonexistent explanation, a snapshot other than that explanation's, an item absent from that snapshot, or a false `available_at` — plus `CHECK (available_at <= cutoff_at)` so BR-07 holds at the citation too. `citation_count` on `explanations` carries VAL-05's minimum as a CHECK and is reconciled against the rows **at COMMIT** by a deferred constraint trigger. **The API reads evidence from this relation**, not from the model output. Paths `165`–`170`; criterion **A-33** |
| 3 | **The job lifecycle was an enum, not a state machine.** Any transition between the five states was legal, including `done → queued` and `failed → running`; retry was unbounded; and `done` could be set with no successful attempt and no explanation | §4.1a: `explanation_job_transitions` as a **data** matrix the meta-test reads, a trigger refusing anything absent from it, `is_terminal` freezing UPDATE and DELETE on `done`/`failed`/`deferred`, and a bounded `retry_count` that a retry must increment. `done` requires **both** an `ok` result (BEFORE trigger) **and** a committed explanation (deferred constraint trigger) — two checks because `explanations` foreign-keys to `(id, is_done)`, so the explanation cannot exist until the job is already `done`. Registered in the state-machine meta-test. Paths `171`–`173`; criterion **A-36** |
| 4 | **The over-bound result, the capped settlement and the budget fault were three steps, not one.** A crash after recording `over_bound` and before raising `fault_state` left a **blown budget usable**. The text also said "the application sets" the fault, when no application role may write `budget_ledger` at all | §4.4: one `settle_attempt` procedure inserting the terminal result, writing the settlement, moving **both** ledgers and raising the fault, with no intermediate commit — so a crash either leaves the reservation unsettled (the reclaimer's conservative path) or the fault raised, and nothing between. Criterion **A-34** |
| 5 | **An `ok` result could carry no usage at all.** `input_tokens`, `output_tokens` and `provider_reported_cents` could all be null while `is_ok` stayed true, so an explanation could rest on a result with no auditable usage and no settlement basis | §4.3: `CHECK (outcome <> 'ok' OR (input_tokens IS NOT NULL AND output_tokens IS NOT NULL AND provider_reported_cents IS NOT NULL))`. `over_bound` necessarily has usage, because `exceeds_bound` is computed from a non-null provider figure. Path `174`; criterion **A-37** |
| 6 (P1) | **2.4 contradicted itself about token over-run** in four live places — the §4.3 verification text, path `143`, A-27 and §13 — all still claiming `output_tokens > max_tokens` is refused, after 2.4 removed the CHECK | All four corrected. `reasoning_tokens <= output_tokens` is now the **only** token-count rule, and §13 records the over-run as **accepted and stored**. Path `143` is repurposed to the mislabelling refusal that actually exists. Path `79` is also corrected: the schema requires `cutoff_at` on **every** job, so the refusal is of a historical job without `run_cutoff_at` or a live job **with** one |

**Two cleanups, both taken.** `evidence_items` is **append-only** by trigger — a source body, digest,
availability or reference could otherwise be rewritten after a frozen snapshot had used it, silently
changing what a committed explanation is deemed to have cited. And MR-C's contents row said the spend
guard works by "owner identity", which 2.3 retracted; it now reads **capability authority**.

**The interleaving test found a locking defect in my own guard.** `no_reservation_under_fault()` read
`... WHERE budget_ref IN (...) AND fault_state <> 'none' FOR SHARE`. **A locking read locks only the rows
it returns**, and that predicate returns none while the settling transaction is still open — so nothing
blocked, and the concurrent reservation **was accepted with the budget already blown.** Observed on two
live connections. The rows are now locked **unconditionally** and the state tested afterwards, and the
same test then blocks and refuses with zero reservations written. This is §7.1a's *under the lock* lesson
in a second place: the lock must actually cover the row, and a filter in the locking query silently
narrows what it covers. I ran the test against **both** forms of the guard, which is the only reason the
difference was visible.

**And a fixture of mine broke BR-07 in the direction the schema catches.** I wrote a snapshot item's
`available_at` as the item's `published_at` when `greatest(published_at, first_observed_at)` gives the
later observation time — the exact understatement path `81` exists for. The foreign key refused it, which
is the mechanism working, and is why that fixture error cost minutes rather than a wrong record.

---

**2.4 — 12 Oct 2026.** Four defects in 2.3, one of them a defect **this record had already corrected
once** and that I reintroduced in a different column. All verified against PostgreSQL 16, the privilege
cases from three real roles.

| # | Defect in 2.3 | Fix |
| --- | --- | --- |
| 1 | **Lease authority was half-specified.** `acquire_run_lease` was revoked from `edgewise_app` and the record never said **who may acquire a lease**, with what credentials, or how the one-time capability reaches the worker. The function also locked the run and checked **nothing about its state**, so a `queued` or terminal run could be leased and then written — defeating §7.1's terminal freeze by the side door | §7.1a: three roles — `edgewise_owner` (no login, owns the schema, tables and every definer function), `edgewise_app` (no acquisition, no spend procedure, no fenced write), `edgewise_worker` (only the needed `EXECUTE`); `CREATE` revoked from both application roles; every `SECURITY DEFINER` function owned by a non-application role with `SET search_path = pg_catalog, edgewise`, `pg_temp` excluded, `EXECUTE` revoked from `PUBLIC` first, enforced by a lint. `acquire_run_lease` now **requires `state = 'running'`**, with the ordering stated: finalise, transition, then acquire. The capability's transport is specified in full — returned over the worker's own authenticated connection, held in memory only, never persisted, logged, metered or exposed through the API, expiring with the lease, and unrecoverable after a restart **by design**, because losing the token is the same event as losing the lease. Paths `156`–`159`; criteria **A-29**, **A-30** |
| 2 | **`capped` falsified the accounting record.** A single `actual_cents` column was set to the *reservation* when the provider reported more, so the field named "actual" was knowingly not the actual — at exactly the moment the record most needs to be truthful | §4.4: `provider_reported_cents` and `ledger_charge_cents` are **separate columns**. The provider's figure is carried from the result **by composite key**, is never capped, relabelled or overwritten, and is NULL only when no usage was reported. The charge is what moved the ledger, ceilinged at the reservation. One CHECK per disposition: `settled` charges exactly the reported figure, `reclaimed` carries no figure and charges the reservation, `capped` requires `reported > reserved`, charges the reservation and requires a note. `provider_reported_cents - ledger_charge_cents` is the knowingly-understated amount, computable rather than lost. Paths `150`–`152`; criterion **A-32** |
| 3 | **The schema rejected the evidence of the failure it needed to diagnose.** 2.3's `CHECK (output_tokens <= max_tokens)` refused the result insert **after** the paid call, so a provider that ignored the cap left no durable record of the anomalous usage. This is the **same post-call failure mode** this record corrected in revision 2.2, reintroduced one column over | §4.3: the CHECK is **removed**. An over-run is **classified**, not rejected: a new `over_bound` outcome, a stored generated `exceeds_bound` comparing the **provider's own figure** against the reservation (so an input-side over-run counts too), and `CHECK (exceeds_bound = (outcome = 'over_bound'))` so the anomaly can be neither hidden nor faked. `is_ok` is `outcome = 'ok'`, so §4.2's existing key already stops an explanation being committed from it — no new mechanism. The ledger is charged the reservation and no more, and the budget's `fault_state` halts it. Paths `154`, `155`; criterion **A-31** |
| 4 | **Stale worker-ID wording survived its own retraction**: "under the current epoch and owner", `worker alpha`, `worker_id` in live text | All residual wording replaced with capability-holder semantics. The lease's `owner` column is renamed **`owner_label`** and documented as operational display that **no guard consults**. The retraction itself, and the probe rows recording the spoof, keep the old terms because that is what they are about |

**And the probe caught me repeating revision 2.0's disproved design.** The first `fault_state` guard gave
`budget_reservations` constant generated columns `'none'` keyed to `budget_ledger (budget_ref,
fault_state)` — the same device as the `scope` slots. Raising the fault state was then **refused**:
`Key (budget_ref, fault_state)=(sys, none) is still referenced`. A composite foreign key onto a
**mutable, non-terminal** parent state is forbidden by this record's own mechanism rules, and
`fault_state` cycles `none → capped_underrecorded → reconciling → none`. Replaced with a trigger reading
the ledger under its lock. **Third time in this wave that a composite FK has been reached for where only
a close-gated trigger is legal**, and the second time the probe has disproved a design of mine that four
review rounds accepted.

**One deployment fact the probe surfaced.** A `SECURITY DEFINER` function executes as its **owner**, so an
owner without privileges on the tables fails at run time with `permission denied for table
backtest_runs` — observed. The owner role must therefore be the migration role that owns the tables, not
a bare role created for the purpose. Recorded in §7.1a because it is the kind of thing that costs an hour
in a pipeline.

---

**2.3 — 12 Oct 2026.** Three defects in 2.2, one of which is a **retracted claim** rather than a missing
constraint. All verified against PostgreSQL 16, the privilege cases from a non-superuser login role.

| # | Defect in 2.2 | Fix |
| --- | --- | --- |
| 1 | **The bound was explained and not enforced.** §4.4 gave the formula; `explanation_attempts.reserved_cents` had no constraint tying it to anything, so a caller could insert a too-small reservation and the post-call settlement would then fail — precisely the condition 2.2 claimed to have eliminated. And `price_ref` alone pinned neither provider nor model, so an attempt could say `groq`/`gpt-oss-120b` while pricing from another vendor's row | §4.3: the rates are **frozen onto the attempt** and the bound becomes a **CHECK on that row**, exact in both directions; the price key becomes `(price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)`; the result resolves the attempt's rates and `max_tokens` by composite FK. **`output_tokens` is defined as the provider's total billable completion tokens, reasoning included**, with `reasoning_tokens <= output_tokens` and (in 2.3 only) `output_tokens <= max_tokens` as CHECKs — without that definition `max_tokens` caps nothing and the bound is not a bound. **The second CHECK was itself a defect and 2.4 removed it**: it refused the record of an over-run after the paid call. Only the `reasoning_tokens` rule survives. A derived cost above the reservation settles as **`capped` with a note** and halts calls on that budget. Paths `138`–`143`, `150`; criterion **A-27** |
| 2 | **`edgewise.worker_id` was described as a security mechanism and is not one.** Any session on the application role can `SET` it, so 2.2's "an unidentified process cannot spend at all" was false. **Verified false**: the application role set it to the current owner's name successfully | §7.1a carries an explicit **retraction**, and the boundary becomes an **unguessable lease capability** — 256 random bits returned once by a `SECURITY DEFINER` `acquire_run_lease`, stored only as `sha256`, with column-level `GRANT` making the digest unreadable to the application role, every fenced write behind a definer procedure that compares the digest under the lease's `FOR SHARE`, and INSERT/UPDATE/DELETE revoked on the fenced tables. Same mechanism class as path `90`. The residual exposure — memory, environment, a log that echoed the token, a superuser — is **stated** rather than implied away. Paths `144`–`149`; criterion **A-28** |
| 3 | **The bound trusted a client-supplied input estimate.** `input_tokens_estimate` had no relation to the packet actually sent, so understating it reintroduced the post-call failure | §4.3: `explanation_request_packets (packet_sha256, tokenizer_ref, token_count)`, written by the one canonicalise-and-count path, with the attempt resolving `(packet_sha256, tokenizer_ref, input_tokens_counted)` against it — **a small count cannot be paired with a large packet**. Plus `input_margin_tokens` for residual tokenizer disagreement. The record is explicit that the *agreement* between bytes and count is a foreign key while the *correctness* of the count is a unit-tested property of one function, because no trigger can tokenize. Path `141`, criterion **A-27** |

**A tenth probe error, and the third of one kind.** A capability probe called `begin_attempt(1, …)` with a
guessed token and it was **accepted**, because job `1` was a *live* job from an earlier file and the
run-scoped job was id `2` — so the procedure correctly skipped every run check. Hardcoded surrogate key,
third occurrence this session. The lesson was already written down after the first; what was missing was
applying it.

---

**2.2 — 12 Oct 2026.** Four defects in 2.1 — three about money, one about a hash that described nothing —
plus one stale-wording repair. All verified against PostgreSQL 16.

| # | Defect in 2.1 | Fix |
| --- | --- | --- |
| 1 | **A real call could make the budget inaccurate.** `actual_cents` had no ceiling, so a settlement above the estimate could push `spent + reserved` past the cap — a constraint failure *after* the provider had billed, which is the one moment refusing achieves nothing. And B20's removal of the Anthropic pricing left **no data to compute `actual_cents` from** at all | §4.3 and §4.4: an append-only `llm_prices` book; the attempt stores `price_ref`, `max_tokens` and an input estimate (replaced in 2.3 by a counted, digest-bound figure) and reserves a **conservative upper bound** from them — which 2.3 then made a CHECK rather than a convention; the result carries the rates with composite FKs to both the price book and the attempt's own `price_ref`, and `cost_cents` is **derived by CHECK** from the stored usage; the settlement carries a charge ceiling (split in 2.4 into `provider_reported_cents` and `ledger_charge_cents`). Because the charge can never exceed the reservation, `reserved + spent` after settling is never greater than before the call — **verified at the exact boundary**, settling at the worst case the bound allows, with the cap CHECK satisfied. Paths `124`–`128`, criterion **A-25** |
| 2 | **The daily-call reset was undefined.** `daily_window` plus a mutable counter has no safe rollover: comparing and resetting is read-then-act and grants the allowance twice under concurrency; not resetting blocks every call after the first day; and either way the previous day's usage is destroyed | §4.4: `budget_daily_usage (budget_ref, utc_date)` reached by **create-then-lock** — Wave 2's detector-checkpoint pattern — with the cap copied from the ledger under its row lock and `CHECK (calls_used <= calls_cap)` on the day row. A new day is a **new row**; nothing is ever reset, and the history is auditable. The cap is copied rather than foreign-keyed because a legitimate cap change would orphan every past day. Paths `129`, `130`, criterion **A-26** |
| 3 | **A stale worker could still spend.** The shared fence covered the four tables that carry `run_id` and `epoch`, and left attempt initiation, reservation creation, the result, the settlement and the job's own state transition unguarded — so a worker that had lost its lease could create an attempt and call Groq | §7.1a: `fence_through_job()` reaches the lease **through the job** and guards all five, with the sibling trigger on `explanation_jobs` UPDATE; the provider call is issued **only after that fenced transaction commits**, which is the handoff guard. **And the fence now compares owner identity**, not just epoch currency — epoch equality is satisfiable by any session that reads the current epoch. ~~An unidentified process cannot spend.~~ **That sentence was wrong and is retracted in 2.3**: the owner comparison read a session variable the application role can set. Paths `131`–`135`, criterion **A-24** |
| 4 | **Finalising a manifest froze the row and not its membership.** `run_input_sessions` had no guard, so a final hash could describe one input set while the membership changed afterwards — the exact failure the hash exists to detect, made undetectable | §7.1: a close-gated trigger refusing INSERT, UPDATE and DELETE once the manifest is final, including a row **moved out of** one; finalisation locks the manifest `FOR UPDATE` and digests the **ordered** membership in the same statement, because an unordered aggregate would hash differently run to run and break C-2 for reasons unrelated to the data. Paths `136`, `137`, criterion **C-20** |

**One finding that changed an implementation, not just a record.** The first `fence_through_job()`
selected its key with a `CASE` *expression* over `TG_TABLE_NAME`. PL/pgSQL plans an expression whole, so
`NEW.reservation_id` resolved even on tables without that column and **every** insert failed —
acceptance cases included, which is how it surfaced. `IF` statements compile lazily and work. A single
trigger function may serve tables with different key columns only through branching **statements**.

**Stale wording repaired (P1).** §2 said Tracks A and C are independent, and §14's diagram said MR-A is
"independent of B in content", while §2.1's revised chain correctly has `0018` referencing `analysts`.
Both now state that **MR-A and MR-C each depend on MR-B in content**; A and C remain independent of each
other.

---

**2.1 — 12 Oct 2026.** Four remaining integrity defects in 2.0, all verified against PostgreSQL 16.

| # | Defect in 2.0 | Fix |
| --- | --- | --- |
| 1 | **`explanation_attempts` could not represent an attempt.** It was append-only, yet `outcome`, `cost_cents` and `reserved_cents` were all `NOT NULL` — none of them known when a request *starts*. The row could only be written after the call returned, so a worker that died mid-call left no durable record and no reservation to reclaim. The table asserted append-only and fill-in-later at once | §4.3: the Wave 1 split, applied again — `explanation_attempts` (immutable initiation: stage, start, provider, model, schema, prompt, request digest, reserved estimate) and `explanation_attempt_results` (**zero-or-one** terminal outcome, usage, actual cost) keyed on the same `(job_id, attempt_no)`. An attempt with no result **is** the crash state, and it is queryable. `explanations` now resolves `(job_id, attempt_no, is_ok)`. Paths `103`, `104`; criterion **A-22** |
| 2 | **The ledger could not reclaim a crashed reservation**, because `reserved_cents` is only a total — no amount, owner, expiry, attempt or settlement, so nothing could decide **what** to release. And RES-01 requires per-account **and** system-wide control: there was one ledger and live jobs had **no actor at all** | §4.4: `budget_reservations` (amount, expiry, attempt, both ledgers) with a composite FK proving its amount **is** the attempt's estimate, and `budget_reservation_settlements` as a once-only terminal row. **Reclamation is conservative**: an expired, unsettled reservation is charged in full, because the call may have been billed — a CHECK enforces it, so a crash loop cannot release budget it may have spent. Both RES-01 halves are structural: `explanation_jobs.requested_by`, a **system analyst** for automated live explanations, a `scope` column with one system ledger and one ledger per analyst, and both reserved in one transaction in a fixed **system-then-account** order. The constant generated columns `system_scope`/`account_scope` make the slot-to-scope agreement a foreign key. Paths `105`–`111`; criteria **A-8b**, **A-8c**, **A-23** |
| 3 | **Case, job and snapshot identity was not bound.** `run_case_inputs` had a single-column `explanation_job_id`, so a case could cite a job belonging to **another run**, or cite snapshot A while its job was bound to snapshot B. Both break REP-03 while looking well-formed | §7.1a: the case binding becomes the parent identity — `UNIQUE (run_id, case_key, explanation_job_id, evidence_snapshot_id)` with `(explanation_job_id, run_id)` proving the job is this run's, `(explanation_job_id, evidence_snapshot_id)` proving the snapshot is the one **bound before inference**, and `UNIQUE (run_id, explanation_job_id)` giving one case per job. New `run_case_results` resolves the whole four-column identity. **And the fence now covers every run-worker write** — case binding, case results, aggregate results and run-scoped job creation — through one trigger function reading the current lease `FOR SHARE`; 2.0 fenced `backtest_results` alone, which left most of the damage reachable. Paths `112`–`117`; criteria **C-15**, **C-16** |
| 4 | **The run lifecycle existed only as prose.** `run_input_manifests` had no final state, no immutability guard and no structural link to `queued → running`; `backtest_runs` had no terminal UPDATE/DELETE freeze and no transition guard | §7.1 and §7.1a: `run_input_manifests.is_final` with a close-gated freeze trigger; `backtest_runs.is_terminal` and `disposable`; a lifecycle trigger admitting only `queued→running`, `queued→aborted` and `running→{completed,partial,failed}`, requiring a **final manifest** under `FOR SHARE` to enter `running` or any terminal state, refusing UPDATE and DELETE on a terminal run, and allowing deletion only of an explicitly `disposable` queued or aborted run. Paths `119`–`123`; criteria **C-17**, **C-18** |

**And the cross-run key is composite.** 2.0 said `0019` adds `run_id → backtest_runs(id)`. A job also
declares `run_cutoff_at`, so a single-column key lets it claim a cutoff its run does not have. `0019` adds
**`(run_id, run_cutoff_at) → backtest_runs (id, cutoff_at)`** and
**`(run_id, epoch) → run_leases (run_id, epoch)`**. Path `118`, criterion **C-19**.

**One consequence for the MR structure.** `0018` now holds `budget_ledger.account_id` and
`explanation_jobs.requested_by`, both referencing `analysts`. **MR-A therefore depends on MR-B in content**,
not merely in chain position — 2.0's claim that MR-A was independent of both is withdrawn. Review may
still be parallel; application may not.

Nothing in the provider decision changed: Groq, `openai/gpt-oss-120b`, strict JSON Schema, no
provider-hosted tools, disabled by default, no real call in CI, deterministic evidence binding and
validation mandatory.

---

**2.0 — 12 Oct 2026.** Five structural defects, plus the approved provider decision.

| # | Defect in 1.0 | Fix |
| --- | --- | --- |
| 1 | **Cross-MR foreign keys made every migration unapplicable alone**: `explanation_jobs.run_id → backtest_runs` (MR-A referencing MR-C) and `backtest_runs.requested_by → analysts` (MR-C referencing MR-B). No MR was independently reviewable, which is what the parallel structure existed for | §2.1: the chain is linear — `0017_analysts` (MR-B) → `0018_explanation_layer` (MR-A, `run_id` **unconstrained**) → `0019_evaluation_layer` (MR-C, which **adds** the FK). Review may be parallel; the chain may not. Criterion **C-1b** |
| 2 | **No binding relation at all.** Binding was prose; the snapshot was reachable only from `explanations`, which exists *after* inference — so nothing recorded what the model was given, and the cutoff agreement was unenforceable | §5.2a: `explanation_job_evidence`, one snapshot per job, with paired FKs sharing `cutoff_at` so the snapshot's cutoff **is** the job's. `cutoff_at` is now **NOT NULL on every job** — revision 1.0 made it NULL for live jobs, disabling the check on the commonest path. Paths `93`, `94`, `96`; criteria **A-16**, **A-18** |
| 3 | **`explanations.evidence_snapshot_id` had no foreign key** — a committed explanation could cite any snapshot, or none | §4.2: FK to `explanation_job_evidence (job_id, evidence_snapshot_id)`, so it must cite the snapshot bound **before** inference. Path `95`, criterion **A-17** |
| 4 | **No sealed-session constraint on run inputs.** Only the derivation's completeness was checked, so a complete *live* derivation of a still-active session could be pinned — and `mode = 'live'` produces exactly that | §7.1: FK to `collection_sessions (id, is_sealed)`, which **already exists** from `0002` and was simply unused. Also found: `session_derivations` has **no `is_complete` column**, so 1.0's other FK referenced a nonexistent key — `0019` adds it. Path `97`, criteria **C-1**, **C-1b** |
| 5 | **No lease, epoch, fence, recovery, result or case-binding DDL.** A run is processed by a worker that can die, and none of that existed | §7.1a: append-only `run_leases` with a partial unique index for one current lease; `run_case_inputs`; `backtest_results` with OUT-03's zero-denominator rule as a CHECK; terminal retention. **The obvious design was disproved by probe**: with one mutable lease row and results FK'd to `(run_id, epoch)`, the epoch UPDATE is refused once any result exists — recovery impossible, and the stale worker then writes. So the FK is **provenance** and the fence is a **trigger comparing under the lease's lock**, which is what Build Plan §11 prescribes. Paths `91`, `98`–`102`; criteria **C-11** to **C-14** |
| 6 | **No reservation mechanism**: "check `sum(cost_cents)` before each attempt" is read-then-act, so two workers both find room and both proceed | §4.4: a `budget_ledger` row per budget, incremented **under its own row lock**, with the cap and the daily-call ceiling as **CHECKs on that row**. Verified across two live connections: the second reservation blocked, then was refused at 106 > 100, and the ledger recorded one call, not two. Path `92`, criteria **A-8**, **A-8b** |

**B20 — the provider decision**, recorded in `DECISIONS.md` and §25 of the Build Plan: Groq via the
OpenAI-compatible API, `openai/gpt-oss-120b`, strict JSON Schema, concurrency 1, 4096 max tokens, 25 daily
calls, 1000-cent initial cap, `GROQ_API_KEY` only, disabled by default. **No provider-hosted tools** —
Compound, hosted search, code execution and autonomous agents are excluded by design, because a model that
can fetch decides what evidence it may see after the cutoff (§4.5a). `EDGEWISE_LLM_API_KEY` and
`EDGEWISE_LLM_EFFORT` are removed with the Anthropic-specific lifecycle, pricing, caching and
thinking-effort material. D5's provider-side condition is **weakened deliberately**: no hard cap is
claimed unless Groq offers one and the team configures it — which makes §4.4's ledger the only enforcing
control where it is absent. Criteria **A-19** to **A-21**, **B20-1**.

**An eighth probe error, and the most useful one.** The lease design was not merely unverified — it was
**wrong, and the probe proved it**, by refusing the epoch bump that recovery depends on. Two earlier
rounds of review had not caught it because it only fails in the presence of a result row. That is the
argument for probing a design rather than reviewing it: three reviewers and I all read past it.

---

## 17 MR-A — the executable DDL

**This section is applied, not read.** The DDL-as-written gate (§15, item 11) extracts every `sql` block
below, in order, applies them in one transaction to a database migrated to `0016_feed_health`, and
compares the resulting catalog with `0017_explanation_layer`'s. The migration executes this same text.
It was probed against PostgreSQL 16 before this revision was committed: applied cleanly in one
transaction, creating 18 tables, the seeded system analyst and the six-row transition matrix.

### 17.1 The worker role and the shared append-only guard

```sql
DO $do$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'edgewise_worker') THEN
    CREATE ROLE edgewise_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $do$;
GRANT USAGE ON SCHEMA public TO edgewise_worker;

CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  RAISE EXCEPTION '% is append-only: % is not permitted', TG_TABLE_NAME, TG_OP
    USING ERRCODE = 'restrict_violation';
END $fn$;
```

### 17.2 Internal identity: the analyst, and the one system actor

```sql
CREATE TABLE analysts (
  id             bigserial PRIMARY KEY,
  analyst_kind   text NOT NULL CHECK (analyst_kind IN ('system','human')),
  system_key     text UNIQUE CHECK (system_key IS NULL OR btrim(system_key) <> ''),
  clerk_user_id  text UNIQUE CHECK (clerk_user_id IS NULL OR btrim(clerk_user_id) <> ''),
  state          text NOT NULL CHECK (state IN ('pending','active','suspended')),
  is_privileged  boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL,
  activated_at   timestamptz,
  CONSTRAINT analysts_kind_identity CHECK (
       (analyst_kind = 'system' AND clerk_user_id IS NULL AND system_key IS NOT NULL)
    OR (analyst_kind = 'human'  AND clerk_user_id IS NOT NULL AND system_key IS NULL)),
  CONSTRAINT analysts_active_iff_activated CHECK ((state = 'active') = (activated_at IS NOT NULL)),
  CONSTRAINT analysts_privileged_is_active_human
    CHECK (NOT is_privileged OR (state = 'active' AND analyst_kind = 'human'))
);
CREATE UNIQUE INDEX uq_one_system_analyst ON analysts (analyst_kind) WHERE analyst_kind = 'system';

CREATE FUNCTION analysts_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'analyst % may not be deleted', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.id <> OLD.id OR NEW.analyst_kind <> OLD.analyst_kind
     OR NEW.system_key IS DISTINCT FROM OLD.system_key
     OR NEW.clerk_user_id IS DISTINCT FROM OLD.clerk_user_id
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'analyst % identity is immutable', OLD.id USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_analysts_identity BEFORE UPDATE OR DELETE ON analysts
  FOR EACH ROW EXECUTE FUNCTION analysts_identity_guard();

INSERT INTO analysts (analyst_kind, system_key, state, created_at, activated_at)
VALUES ('system', 'system', 'active', now(), now());
```

### 17.3 The price book and the two retained artifacts

```sql
CREATE TABLE llm_prices (
  price_ref  text PRIMARY KEY CHECK (btrim(price_ref) <> ''),
  provider   text NOT NULL, model_id text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL CHECK (input_cents_per_mtok  >= 0),
  output_cents_per_mtok numeric(12,4) NOT NULL CHECK (output_cents_per_mtok >= 0),
  recorded_at timestamptz NOT NULL,
  source      text NOT NULL CHECK (btrim(source) <> ''),
  UNIQUE (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
);
CREATE TRIGGER trg_llm_prices_append_only BEFORE UPDATE OR DELETE ON llm_prices
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_request_packets (
  packet_sha256   bytea PRIMARY KEY CHECK (octet_length(packet_sha256) = 32),
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(packet_sha256,'hex')) STORED,
  canonical_bytes int   NOT NULL CHECK (canonical_bytes > 0),
  tokenizer_ref   text  NOT NULL CHECK (btrim(tokenizer_ref) <> ''),
  token_count     int   NOT NULL CHECK (token_count >= 0),
  prompt_ref      text  NOT NULL CHECK (btrim(prompt_ref) <> ''),
  schema_ref      text  NOT NULL CHECK (btrim(schema_ref) <> ''),
  model_ref       text  NOT NULL CHECK (btrim(model_ref)  <> ''),
  counted_at      timestamptz NOT NULL,
  UNIQUE (packet_sha256, tokenizer_ref, token_count),
  UNIQUE (packet_sha256, canonical_bytes),
  UNIQUE (payload_ref)
);
CREATE TRIGGER trg_request_packets_append_only BEFORE UPDATE OR DELETE
  ON explanation_request_packets FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE llm_response_artifacts (
  response_sha256 bytea PRIMARY KEY CHECK (octet_length(response_sha256) = 32),
  payload_ref     text GENERATED ALWAYS AS ('sha256:' || encode(response_sha256,'hex')) STORED,
  byte_length     int NOT NULL CHECK (byte_length >= 0),
  http_status     int CHECK (http_status BETWEEN 100 AND 599),
  received_at     timestamptz NOT NULL,
  UNIQUE (payload_ref)
);
CREATE TRIGGER trg_response_artifacts_append_only BEFORE UPDATE OR DELETE
  ON llm_response_artifacts FOR EACH ROW EXECUTE FUNCTION forbid_change();
```

### 17.4 The budget: ledger and daily allowance

```sql
CREATE TABLE budget_ledger (
  budget_ref       text PRIMARY KEY CHECK (btrim(budget_ref) <> ''),
  scope            text NOT NULL CHECK (scope IN ('system','account')),
  account_id       bigint REFERENCES analysts(id) ON DELETE RESTRICT,
  cap_cents        numeric(12,4) NOT NULL CHECK (cap_cents >= 0),
  reserved_cents   numeric(12,4) NOT NULL DEFAULT 0 CHECK (reserved_cents >= 0),
  spent_cents      numeric(12,4) NOT NULL DEFAULT 0 CHECK (spent_cents >= 0),
  daily_calls_cap  int NOT NULL CHECK (daily_calls_cap >= 0),
  fault_state      text NOT NULL DEFAULT 'none' CHECK (fault_state IN
                     ('none','capped_underrecorded','reconciling')),
  updated_at       timestamptz NOT NULL,
  UNIQUE (budget_ref, scope),
  CONSTRAINT budget_ledger_scope_owner CHECK ((scope = 'account') = (account_id IS NOT NULL)),
  CONSTRAINT budget_ledger_within_cap CHECK (reserved_cents + spent_cents <= cap_cents)
);
CREATE UNIQUE INDEX uq_system_budget  ON budget_ledger (scope)      WHERE scope = 'system';
CREATE UNIQUE INDEX uq_account_budget ON budget_ledger (account_id) WHERE scope = 'account';

CREATE TABLE budget_daily_usage (
  budget_ref text NOT NULL REFERENCES budget_ledger(budget_ref) ON DELETE RESTRICT,
  utc_date   date NOT NULL,
  calls_cap  int NOT NULL CHECK (calls_cap >= 0),
  calls_used int NOT NULL DEFAULT 0 CHECK (calls_used >= 0),
  created_at timestamptz NOT NULL,
  PRIMARY KEY (budget_ref, utc_date),
  CONSTRAINT budget_daily_usage_within_cap CHECK (calls_used <= calls_cap)
);
```

### 17.5 Evidence: items, snapshots and their membership

```sql
CREATE TABLE evidence_items (
  id                bigserial PRIMARY KEY,
  source_id         text NOT NULL,
  source_ref        text NOT NULL,
  published_at      timestamptz,
  first_observed_at timestamptz NOT NULL,
  available_at timestamptz GENERATED ALWAYS AS
    (greatest(coalesce(published_at, first_observed_at), first_observed_at)) STORED,
  title             text,
  body_sha256       bytea NOT NULL CHECK (octet_length(body_sha256) = 32),
  payload_ref       text NOT NULL CHECK (payload_ref ~ '^sha256:[0-9a-f]{64}$'),
  UNIQUE (source_id, source_ref),
  UNIQUE (id, available_at),
  CHECK (payload_ref = 'sha256:' || encode(body_sha256, 'hex'))
);
CREATE TRIGGER trg_evidence_items_append_only BEFORE UPDATE OR DELETE ON evidence_items
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE evidence_snapshots (
  id         bigserial PRIMARY KEY,
  cutoff_at  timestamptz NOT NULL,
  built_at   timestamptz NOT NULL,
  bound_at   timestamptz,
  is_bound   boolean GENERATED ALWAYS AS (bound_at IS NOT NULL) STORED,
  item_count int NOT NULL DEFAULT 0 CHECK (item_count >= 0),
  query_ref  text NOT NULL,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_bound)
);

CREATE TABLE evidence_snapshot_items (
  snapshot_id      bigint NOT NULL,
  evidence_item_id bigint NOT NULL,
  cutoff_at        timestamptz NOT NULL,
  available_at     timestamptz NOT NULL,
  PRIMARY KEY (snapshot_id, evidence_item_id),
  FOREIGN KEY (snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  CONSTRAINT evidence_snapshot_items_within_cutoff CHECK (available_at <= cutoff_at)
);

-- A bound snapshot is frozen. The compared columns are the PLAIN ones: is_bound is generated,
-- so NEW.is_bound is NULL in a BEFORE trigger and a whole-row comparison would always differ.
-- A no-op UPDATE of a bound snapshot is allowed, which is what bind_job_evidence's
-- coalesce(bound_at, now()) performs when a second job binds an already frozen snapshot.
CREATE FUNCTION evidence_snapshot_frozen() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'evidence snapshot % may not be deleted', OLD.id
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.bound_at IS NOT NULL
     AND (NEW.id, NEW.cutoff_at, NEW.built_at, NEW.bound_at, NEW.item_count, NEW.query_ref)
         IS DISTINCT FROM
         (OLD.id, OLD.cutoff_at, OLD.built_at, OLD.bound_at, OLD.item_count, OLD.query_ref) THEN
    RAISE EXCEPTION 'evidence snapshot % is bound and immutable', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_evidence_snapshot_frozen BEFORE UPDATE OR DELETE ON evidence_snapshots
  FOR EACH ROW EXECUTE FUNCTION evidence_snapshot_frozen();

-- The item set freezes once bound, checked under the snapshot's lock. SECURITY DEFINER because
-- FOR SHARE needs UPDATE privilege on evidence_snapshots, which the worker does not hold.
CREATE FUNCTION evidence_items_of_unbound_snapshot() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE sid bigint; b timestamptz;
BEGIN
  IF TG_OP = 'DELETE' THEN sid := OLD.snapshot_id; ELSE sid := NEW.snapshot_id; END IF;
  SELECT bound_at INTO b FROM evidence_snapshots WHERE id = sid FOR SHARE;
  IF b IS NOT NULL THEN
    RAISE EXCEPTION 'evidence snapshot % is bound: its items are frozen', sid
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.snapshot_id <> NEW.snapshot_id THEN
      SELECT bound_at INTO b FROM evidence_snapshots WHERE id = OLD.snapshot_id FOR SHARE;
      IF b IS NOT NULL THEN
        RAISE EXCEPTION 'evidence snapshot % is bound: its items are frozen', OLD.snapshot_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_evidence_items_unbound BEFORE INSERT OR UPDATE OR DELETE
  ON evidence_snapshot_items FOR EACH ROW EXECUTE FUNCTION evidence_items_of_unbound_snapshot();

CREATE FUNCTION reconcile_item_count() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE sid bigint; declared int; n int;
BEGIN
  IF TG_TABLE_NAME = 'evidence_snapshots' THEN
    IF TG_OP = 'DELETE' THEN sid := OLD.id; ELSE sid := NEW.id; END IF;
  ELSE
    IF TG_OP = 'DELETE' THEN sid := OLD.snapshot_id; ELSE sid := NEW.snapshot_id; END IF;
  END IF;
  SELECT item_count INTO declared FROM evidence_snapshots WHERE id = sid;
  IF declared IS NULL THEN RETURN NULL; END IF;
  SELECT count(*) INTO n FROM evidence_snapshot_items WHERE snapshot_id = sid;
  IF n <> declared THEN
    RAISE EXCEPTION 'snapshot % declares % items but % rows exist', sid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_item_count_snapshot
  AFTER INSERT OR UPDATE ON evidence_snapshots
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();
CREATE CONSTRAINT TRIGGER trg_item_count_items
  AFTER INSERT OR UPDATE OR DELETE ON evidence_snapshot_items
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_item_count();
```

### 17.6 The job and its lifecycle matrix

```sql
CREATE TABLE explanation_job_transitions (
  from_state text NOT NULL, to_state text NOT NULL,
  PRIMARY KEY (from_state, to_state)
);
INSERT INTO explanation_job_transitions VALUES
  ('queued','running'), ('queued','deferred'),
  ('running','done'), ('running','failed'), ('running','deferred'),
  ('running','queued');
CREATE TRIGGER trg_matrix_frozen BEFORE INSERT OR UPDATE OR DELETE
  ON explanation_job_transitions FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_jobs (
  id               bigserial PRIMARY KEY,
  episode_id       bigint NOT NULL,
  episode_revision int    NOT NULL,
  requested_by     bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  run_id           bigint,
  run_cutoff_at    timestamptz,
  epoch            bigint,
  is_live          boolean GENERATED ALWAYS AS (run_id IS NULL) STORED,
  state            text NOT NULL CHECK (state IN ('queued','running','done','failed','deferred')),
  is_done          boolean GENERATED ALWAYS AS (state = 'done') STORED,
  is_terminal      boolean GENERATED ALWAYS AS
                     (state IN ('done','failed','deferred')) STORED,
  retry_count      int NOT NULL DEFAULT 0
                     CONSTRAINT explanation_jobs_retry_bound
                     CHECK (retry_count >= 0 AND retry_count <= 3),
  defer_reason     text,
  cutoff_at        timestamptz NOT NULL,
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope     text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope    text GENERATED ALWAYS AS ('account'::text) STORED,
  prompt_ref       text NOT NULL CHECK (btrim(prompt_ref) <> ''),
  model_ref        text NOT NULL CHECK (btrim(model_ref)  <> ''),
  schema_ref       text NOT NULL CHECK (btrim(schema_ref) <> ''),
  created_at       timestamptz NOT NULL,
  settled_at       timestamptz,
  UNIQUE (id, is_done),
  UNIQUE (id, cutoff_at),
  UNIQUE (id, run_id),
  FOREIGN KEY (episode_id, episode_revision)
    REFERENCES episode_revisions (episode_id, revision) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CONSTRAINT explanation_jobs_deferred_has_reason
    CHECK ((state = 'deferred') = (defer_reason IS NOT NULL)),
  CONSTRAINT explanation_jobs_defer_reason_listed CHECK (defer_reason IS NULL OR defer_reason IN
         ('budget_exhausted','daily_call_limit','concurrency_limit','provider_unavailable')),
  CONSTRAINT explanation_jobs_settled_iff_terminal
    CHECK ((state IN ('done','failed','deferred')) = (settled_at IS NOT NULL)),
  CONSTRAINT explanation_jobs_run_cutoff_iff_run CHECK ((run_id IS NULL) = (run_cutoff_at IS NULL)),
  CONSTRAINT explanation_jobs_epoch_iff_run CHECK ((run_id IS NULL) = (epoch IS NULL)),
  CONSTRAINT explanation_jobs_within_run_cutoff
    CHECK (run_cutoff_at IS NULL OR cutoff_at <= run_cutoff_at)
);
CREATE UNIQUE INDEX uq_live_explanation_job
  ON explanation_jobs (episode_id, episode_revision) WHERE run_id IS NULL;
CREATE UNIQUE INDEX uq_run_explanation_job
  ON explanation_jobs (episode_id, episode_revision, run_id) WHERE run_id IS NOT NULL;
```

### 17.7 The binding, before inference

```sql
CREATE TABLE explanation_job_evidence (
  job_id               bigint PRIMARY KEY REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  evidence_snapshot_id bigint NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  bound_at             timestamptz NOT NULL,
  packet_sha256        bytea NOT NULL
                         REFERENCES explanation_request_packets(packet_sha256) ON DELETE RESTRICT,
  is_bound             boolean NOT NULL DEFAULT true CHECK (is_bound),
  UNIQUE (job_id, evidence_snapshot_id),
  UNIQUE (job_id, packet_sha256),
  FOREIGN KEY (evidence_snapshot_id, is_bound)
    REFERENCES evidence_snapshots (id, is_bound) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT
);
CREATE TRIGGER trg_job_evidence_append_only BEFORE UPDATE OR DELETE ON explanation_job_evidence
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
```

### 17.8 Attempts, results, reservations and settlements

```sql
CREATE TABLE explanation_attempts (
  job_id        bigint NOT NULL REFERENCES explanation_jobs(id) ON DELETE RESTRICT,
  attempt_no    int    NOT NULL CHECK (attempt_no >= 1),
  stage         text   NOT NULL,
  started_at    timestamptz NOT NULL,
  provider      text NOT NULL, model_id text NOT NULL, deployment_id text,
  schema_ref    text NOT NULL, prompt_ref text NOT NULL,
  request_sha256 bytea NOT NULL CHECK (octet_length(request_sha256) = 32),
  price_ref     text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  packet_sha256 bytea NOT NULL,
  tokenizer_ref text  NOT NULL,
  input_tokens_counted int NOT NULL CHECK (input_tokens_counted >= 0),
  input_margin_tokens  int NOT NULL CHECK (input_margin_tokens >= 0),
  max_tokens    int NOT NULL CHECK (max_tokens > 0),
  reserved_cents numeric(12,4) NOT NULL CHECK (reserved_cents > 0),
  PRIMARY KEY (job_id, attempt_no),
  UNIQUE (job_id, attempt_no, reserved_cents),
  UNIQUE (job_id, attempt_no, price_ref),
  UNIQUE (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok),
  UNIQUE (job_id, attempt_no, max_tokens),
  UNIQUE (job_id, attempt_no, max_tokens, reserved_cents),
  FOREIGN KEY (price_ref, provider, model_id, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES llm_prices (price_ref, provider, model_id,
                           input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  FOREIGN KEY (packet_sha256, tokenizer_ref, input_tokens_counted)
    REFERENCES explanation_request_packets (packet_sha256, tokenizer_ref, token_count)
      ON DELETE RESTRICT,
  FOREIGN KEY (job_id, packet_sha256)
    REFERENCES explanation_job_evidence (job_id, packet_sha256) ON DELETE RESTRICT,
  CONSTRAINT explanation_attempts_reservation_is_the_bound CHECK (reserved_cents = round(
      ((input_tokens_counted + input_margin_tokens) * input_cents_per_mtok
     +  max_tokens                                  * output_cents_per_mtok) / 1000000, 4))
);
CREATE TRIGGER trg_attempts_append_only BEFORE UPDATE OR DELETE ON explanation_attempts
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_attempt_results (
  job_id       bigint NOT NULL,
  attempt_no   int    NOT NULL,
  finished_at  timestamptz NOT NULL,
  latency_ms   int CHECK (latency_ms >= 0),
  outcome      text NOT NULL CHECK (outcome IN
                 ('ok','invalid_output','schema_violation','citation_invalid',
                  'provider_error','timeout','budget_exhausted','over_bound')),
  response_sha256 bytea REFERENCES llm_response_artifacts(response_sha256) ON DELETE RESTRICT,
  is_ok        boolean GENERATED ALWAYS AS (outcome = 'ok') STORED,
  stop_reason  text,
  input_tokens     int CHECK (input_tokens     >= 0),
  output_tokens    int CHECK (output_tokens    >= 0),
  reasoning_tokens int CHECK (reasoning_tokens >= 0),
  price_ref    text NOT NULL,
  input_cents_per_mtok  numeric(12,4) NOT NULL,
  output_cents_per_mtok numeric(12,4) NOT NULL,
  max_tokens   int NOT NULL,
  reserved_cents numeric(12,4) NOT NULL,
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  exceeds_bound boolean GENERATED ALWAYS AS
    (coalesce(provider_reported_cents > reserved_cents, false)) STORED,
  PRIMARY KEY (job_id, attempt_no),
  UNIQUE (job_id, attempt_no, is_ok),
  UNIQUE (job_id, attempt_no, provider_reported_cents),
  FOREIGN KEY (job_id, attempt_no)
    REFERENCES explanation_attempts (job_id, attempt_no) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, price_ref)
    REFERENCES explanation_attempts (job_id, attempt_no, price_ref) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, input_cents_per_mtok, output_cents_per_mtok)
    REFERENCES explanation_attempts (job_id, attempt_no,
                                     input_cents_per_mtok, output_cents_per_mtok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, max_tokens, reserved_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, max_tokens, reserved_cents)
      ON DELETE RESTRICT,
  CONSTRAINT attempt_results_usage_paired CHECK ((input_tokens IS NULL) = (output_tokens IS NULL)),
  CONSTRAINT attempt_results_cost_iff_usage
    CHECK ((input_tokens IS NULL) = (provider_reported_cents IS NULL)),
  CONSTRAINT attempt_results_reasoning_subset CHECK (reasoning_tokens IS NULL
         OR output_tokens IS NULL OR reasoning_tokens <= output_tokens),
  CONSTRAINT attempt_results_over_bound_label CHECK (exceeds_bound = (outcome = 'over_bound')),
  CONSTRAINT attempt_results_cost_derived
    CHECK (provider_reported_cents IS NULL OR provider_reported_cents = round(
                (input_tokens  * input_cents_per_mtok
               + output_tokens * output_cents_per_mtok) / 1000000, 4)),
  CONSTRAINT attempt_results_ok_has_usage
    CHECK (outcome <> 'ok' OR (input_tokens IS NOT NULL AND output_tokens IS NOT NULL
                               AND provider_reported_cents IS NOT NULL)),
  CONSTRAINT attempt_results_body_retained CHECK (outcome NOT IN
         ('ok','invalid_output','schema_violation','citation_invalid','over_bound')
         OR response_sha256 IS NOT NULL),
  CONSTRAINT attempt_results_usage_has_body
    CHECK (input_tokens IS NULL OR response_sha256 IS NOT NULL),
  CONSTRAINT attempt_results_timeout_has_no_body
    CHECK (outcome <> 'timeout' OR response_sha256 IS NULL)
);
CREATE TRIGGER trg_attempt_results_append_only BEFORE UPDATE OR DELETE
  ON explanation_attempt_results FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE budget_reservations (
  id         bigserial PRIMARY KEY,
  job_id     bigint NOT NULL,
  attempt_no int    NOT NULL,
  system_budget_ref  text NOT NULL,
  account_budget_ref text NOT NULL,
  system_scope  text GENERATED ALWAYS AS ('system'::text)  STORED,
  account_scope text GENERATED ALWAYS AS ('account'::text) STORED,
  amount_cents numeric(12,4) NOT NULL CHECK (amount_cents > 0),
  reserved_at  timestamptz NOT NULL,
  expires_at   timestamptz NOT NULL,
  UNIQUE (job_id, attempt_no),
  UNIQUE (id, amount_cents),
  FOREIGN KEY (job_id, attempt_no, amount_cents)
    REFERENCES explanation_attempts (job_id, attempt_no, reserved_cents) ON DELETE RESTRICT,
  FOREIGN KEY (system_budget_ref,  system_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  FOREIGN KEY (account_budget_ref, account_scope)
    REFERENCES budget_ledger (budget_ref, scope) ON DELETE RESTRICT,
  CHECK (expires_at > reserved_at)
);
CREATE TRIGGER trg_reservations_append_only BEFORE UPDATE OR DELETE ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION no_reservation_under_fault() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE bad text;
BEGIN
  PERFORM 1 FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
   ORDER BY budget_ref FOR SHARE;
  SELECT budget_ref || '=' || fault_state INTO bad FROM budget_ledger
   WHERE budget_ref IN (NEW.system_budget_ref, NEW.account_budget_ref)
     AND fault_state <> 'none' ORDER BY budget_ref LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'budget ledger % has an unreconciled fault: no reservation may be made', bad
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_no_reservation_under_fault BEFORE INSERT ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION no_reservation_under_fault();

CREATE TABLE budget_reservation_settlements (
  reservation_id bigint PRIMARY KEY,
  amount_cents   numeric(12,4) NOT NULL,
  job_id         bigint NOT NULL,
  attempt_no     int    NOT NULL,
  disposition    text NOT NULL CHECK (disposition IN ('settled','reclaimed','capped')),
  provider_reported_cents numeric(12,4) CHECK (provider_reported_cents >= 0),
  ledger_charge_cents     numeric(12,4) NOT NULL CHECK (ledger_charge_cents >= 0),
  note       text,
  settled_at timestamptz NOT NULL,
  FOREIGN KEY (reservation_id, amount_cents)
    REFERENCES budget_reservations (id, amount_cents) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, provider_reported_cents)
    REFERENCES explanation_attempt_results (job_id, attempt_no, provider_reported_cents)
      ON DELETE RESTRICT,
  CONSTRAINT settlements_charge_within_reservation CHECK (ledger_charge_cents <= amount_cents),
  CONSTRAINT settlements_disposition_rule CHECK (CASE disposition
           WHEN 'settled'   THEN provider_reported_cents IS NOT NULL
                             AND ledger_charge_cents = provider_reported_cents
           WHEN 'reclaimed' THEN provider_reported_cents IS NULL
                             AND ledger_charge_cents = amount_cents
           WHEN 'capped'    THEN provider_reported_cents > amount_cents
                             AND ledger_charge_cents = amount_cents
                             AND note IS NOT NULL
         END)
);
CREATE TRIGGER trg_settlements_append_only BEFORE UPDATE OR DELETE
  ON budget_reservation_settlements FOR EACH ROW EXECUTE FUNCTION forbid_change();
```

### 17.9 The explanation and its citations

```sql
CREATE TABLE explanations (
  job_id               bigint PRIMARY KEY,
  is_done              boolean NOT NULL CHECK (is_done),
  attempt_no           int    NOT NULL,
  is_ok                boolean NOT NULL CHECK (is_ok),
  classification       text NOT NULL CHECK (classification IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved')),
  confidence           numeric(5,4) CHECK (confidence IS NULL
                                           OR (confidence >= 0 AND confidence <= 1)),
  narrative            text NOT NULL CHECK (btrim(narrative) <> ''),
  evidence_snapshot_id bigint NOT NULL,
  citation_count       int NOT NULL CHECK (citation_count >= 0),
  committed_at         timestamptz NOT NULL,
  FOREIGN KEY (job_id, is_done) REFERENCES explanation_jobs (id, is_done) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, attempt_no, is_ok)
    REFERENCES explanation_attempt_results (job_id, attempt_no, is_ok) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  UNIQUE (job_id, evidence_snapshot_id),
  CONSTRAINT explanations_unresolved_has_no_confidence
    CHECK ((classification = 'unresolved') = (confidence IS NULL)),
  CONSTRAINT explanations_supported_cites_evidence
    CHECK ((classification = 'unresolved') OR citation_count >= 1)
);
CREATE TRIGGER trg_explanations_append_only BEFORE UPDATE OR DELETE ON explanations
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE TABLE explanation_evidence (
  job_id               bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  evidence_item_id     bigint NOT NULL,
  available_at         timestamptz NOT NULL,
  cutoff_at            timestamptz NOT NULL,
  cited_ordinal        int NOT NULL CHECK (cited_ordinal >= 1),
  quoted_span          text,
  PRIMARY KEY (job_id, evidence_item_id),
  UNIQUE (job_id, cited_ordinal),
  FOREIGN KEY (job_id, evidence_snapshot_id)
    REFERENCES explanations (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, evidence_item_id)
    REFERENCES evidence_snapshot_items (snapshot_id, evidence_item_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_item_id, available_at)
    REFERENCES evidence_items (id, available_at) ON DELETE RESTRICT,
  FOREIGN KEY (job_id, cutoff_at)
    REFERENCES explanation_jobs (id, cutoff_at) ON DELETE RESTRICT,
  CONSTRAINT explanation_evidence_within_cutoff CHECK (available_at <= cutoff_at)
);
CREATE TRIGGER trg_explanation_evidence_append_only BEFORE UPDATE OR DELETE
  ON explanation_evidence FOR EACH ROW EXECUTE FUNCTION forbid_change();

CREATE FUNCTION reconcile_citations() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE jid bigint; declared int; n int; lo int; hi int;
BEGIN
  IF TG_OP = 'DELETE' THEN jid := OLD.job_id; ELSE jid := NEW.job_id; END IF;
  SELECT citation_count INTO declared FROM explanations WHERE job_id = jid;
  IF declared IS NULL THEN
    RAISE EXCEPTION 'citations exist for job % with no committed explanation', jid
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  SELECT count(*), coalesce(min(cited_ordinal),0), coalesce(max(cited_ordinal),0)
    INTO n, lo, hi FROM explanation_evidence WHERE job_id = jid;
  IF n <> declared THEN
    RAISE EXCEPTION 'explanation % declares % citations but % rows exist', jid, declared, n
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  -- CONTIGUITY. `cited_ordinal >= 1` with uniqueness permits {1, 3} at a count of 2, so the
  -- ordinals must be exactly 1..n, not merely distinct positive numbers.
  IF n > 0 AND (lo <> 1 OR hi <> n) THEN
    RAISE EXCEPTION 'explanation % citation ordinals are not 1..% (min %, max %)', jid, n, lo, hi
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_reconcile_on_explanation AFTER INSERT ON explanations
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();
CREATE CONSTRAINT TRIGGER trg_reconcile_on_citation
  AFTER INSERT OR UPDATE OR DELETE ON explanation_evidence
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconcile_citations();
```

### 17.10 The job lifecycle triggers

```sql
CREATE FUNCTION explanation_job_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $fn$
DECLARE has_ok boolean; is_retry boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state <> 'queued' OR NEW.retry_count <> 0 THEN
      RAISE EXCEPTION 'a job is created queued with retry_count 0 (got %, %)',
        NEW.state, NEW.retry_count USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal THEN
      RAISE EXCEPTION 'terminal job % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'job % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  is_retry := (OLD.state = 'running' AND NEW.state = 'queued');
  -- retry_count changes ONLY on running -> queued, and ONLY by exactly one: a worker must not
  -- reset it on running -> failed, or the bound would never bite.
  IF NEW.retry_count <> OLD.retry_count THEN
    IF NOT is_retry THEN
      RAISE EXCEPTION 'retry_count may change only on running -> queued (attempted % -> %)',
        OLD.state, NEW.state USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.retry_count <> OLD.retry_count + 1 THEN
      RAISE EXCEPTION 'retry_count must increase by exactly one'
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  ELSIF is_retry THEN
    RAISE EXCEPTION 'a retry must increment retry_count'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT EXISTS (SELECT 1 FROM explanation_job_transitions
                    WHERE from_state = OLD.state AND to_state = NEW.state) THEN
      RAISE EXCEPTION 'illegal job transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state = 'done' THEN
      SELECT EXISTS (SELECT 1 FROM explanation_attempt_results
                      WHERE job_id = NEW.id AND is_ok) INTO has_ok;
      IF NOT has_ok THEN
        RAISE EXCEPTION 'job % cannot be done without an ok attempt result', NEW.id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_explanation_job_lifecycle BEFORE INSERT OR UPDATE OR DELETE
  ON explanation_jobs FOR EACH ROW EXECUTE FUNCTION explanation_job_lifecycle();

CREATE FUNCTION done_job_has_explanation() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF NEW.state = 'done'
     AND NOT EXISTS (SELECT 1 FROM explanations WHERE job_id = NEW.id) THEN
    RAISE EXCEPTION 'job % is done with no committed explanation', NEW.id
      USING ERRCODE = 'integrity_constraint_violation';
  END IF;
  RETURN NULL;
END $fn$;
CREATE CONSTRAINT TRIGGER trg_done_has_explanation AFTER UPDATE ON explanation_jobs
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION done_job_has_explanation();
```

### 17.11 The procedures: the only writers of jobs, attempts, money and explanations

```sql
-- Every one is SECURITY DEFINER, owned by the migration role (the owner of the tables), with
-- search_path pinned to pg_catalog, public and EXECUTE revoked from PUBLIC before the grant.
-- MR-A lock order: explanation_jobs -> evidence_snapshots -> budget_reservations
--   -> budget_ledger (system, then account) -> budget_daily_usage.

-- Fail closed for replay work: run leases arrive with MR-C, so no capability can be proved yet
-- and every run-scoped job is refused. A live job is not run-fenced and needs no capability.
-- The capability is never formatted into a message.
CREATE FUNCTION assert_capability(p_job bigint, p_capability text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; present boolean;
BEGIN
  SELECT run_id, true INTO r, present FROM explanation_jobs WHERE id = p_job;
  IF present IS NULL THEN
    RAISE EXCEPTION 'no such job %', p_job USING ERRCODE = 'no_data_found';
  END IF;
  IF r IS NOT NULL THEN
    RAISE EXCEPTION 'job % is run-scoped: replay work is refused until run leases exist', p_job
      USING ERRCODE = 'insufficient_privilege';
  END IF;
END $fn$;

CREATE FUNCTION create_live_explanation_job(
  p_episode bigint, p_revision int, p_cutoff timestamptz,
  p_system_budget text, p_account_budget text,
  p_prompt_ref text, p_model_ref text, p_schema_ref text
) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE actor bigint; owner_of bigint; jid bigint;
BEGIN
  SELECT id INTO actor FROM analysts WHERE analyst_kind = 'system';
  IF actor IS NULL THEN RAISE EXCEPTION 'no system analyst'; END IF;
  SELECT account_id INTO owner_of FROM budget_ledger
   WHERE budget_ref = p_account_budget AND scope = 'account';
  IF owner_of IS DISTINCT FROM actor THEN
    RAISE EXCEPTION 'account ledger % does not belong to the requesting analyst', p_account_budget
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, state, cutoff_at,
    system_budget_ref, account_budget_ref, prompt_ref, model_ref, schema_ref, created_at)
  VALUES (p_episode, p_revision, actor, 'queued', p_cutoff, p_system_budget, p_account_budget,
    p_prompt_ref, p_model_ref, p_schema_ref, now())
  ON CONFLICT (episode_id, episode_revision) WHERE run_id IS NULL DO NOTHING
  RETURNING id INTO jid;
  IF jid IS NULL THEN
    SELECT id INTO jid FROM explanation_jobs
     WHERE episode_id = p_episode AND episode_revision = p_revision AND run_id IS NULL;
  END IF;
  RETURN jid;
END $fn$;

CREATE FUNCTION bind_job_evidence(p_job bigint, p_snapshot bigint, p_packet bytea)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE snap_cutoff timestamptz; j record; pk record;
BEGIN
  PERFORM assert_capability(p_job, NULL);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j IS NULL THEN RAISE EXCEPTION 'no such job %', p_job; END IF;
  IF j.state <> 'queued' THEN
    RAISE EXCEPTION 'job % is %, not queued: evidence binds before inference', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_job_evidence WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % is already bound', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_attempts WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % already has an attempt: nothing binds after inference', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = p_packet;
  IF pk IS NULL THEN RAISE EXCEPTION 'packet is not registered' USING ERRCODE = 'foreign_key_violation'; END IF;
  IF (pk.prompt_ref, pk.schema_ref, pk.model_ref) IS DISTINCT FROM (j.prompt_ref, j.schema_ref, j.model_ref) THEN
    RAISE EXCEPTION 'packet references differ from job % references', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT cutoff_at INTO snap_cutoff
    FROM evidence_snapshots WHERE id = p_snapshot FOR UPDATE;
  IF snap_cutoff IS NULL THEN RAISE EXCEPTION 'no such snapshot %', p_snapshot; END IF;
  IF j.cutoff_at <> snap_cutoff THEN
    RAISE EXCEPTION 'snapshot cutoff % <> job cutoff %', snap_cutoff, j.cutoff_at
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE evidence_snapshots SET bound_at = coalesce(bound_at, now()) WHERE id = p_snapshot;
  INSERT INTO explanation_job_evidence
    (job_id, evidence_snapshot_id, cutoff_at, bound_at, packet_sha256)
  VALUES (p_job, p_snapshot, j.cutoff_at, now(), p_packet);
END $fn$;

CREATE FUNCTION transition_explanation_job(p_job bigint, p_capability text, p_to text,
                                           p_defer_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  PERFORM 1 FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF p_to = 'done' THEN
    RAISE EXCEPTION 'done is reached only through commit_explanation'
      USING ERRCODE = 'object_not_in_prerequisite_state';
  ELSIF p_to = 'queued' THEN
    UPDATE explanation_jobs SET state = 'queued', retry_count = retry_count + 1 WHERE id = p_job;
  ELSIF p_to IN ('failed', 'deferred') THEN
    UPDATE explanation_jobs SET state = p_to, defer_reason = p_defer_reason, settled_at = now()
     WHERE id = p_job;
  ELSE
    UPDATE explanation_jobs SET state = p_to WHERE id = p_job;
  END IF;
END $fn$;

-- create-then-lock: the day row is created under the ledger's row lock, then incremented
CREATE FUNCTION reserve_on_ledger(p_ref text, p_amount numeric, p_day date)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  UPDATE budget_ledger SET reserved_cents = reserved_cents + p_amount, updated_at = now()
   WHERE budget_ref = p_ref;
  IF NOT FOUND THEN RAISE EXCEPTION 'no budget ledger %', p_ref USING ERRCODE = 'no_data_found'; END IF;
  INSERT INTO budget_daily_usage (budget_ref, utc_date, calls_cap, created_at)
    SELECT budget_ref, p_day, daily_calls_cap, now() FROM budget_ledger WHERE budget_ref = p_ref
  ON CONFLICT (budget_ref, utc_date) DO NOTHING;
  UPDATE budget_daily_usage SET calls_used = calls_used + 1
   WHERE budget_ref = p_ref AND utc_date = p_day;
END $fn$;

CREATE FUNCTION begin_attempt(p_job bigint, p_capability text, p_stage text,
                              p_deployment_id text, p_request_sha256 bytea, p_price_ref text,
                              p_max_tokens int, p_input_margin int, p_ttl interval)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j record; b record; pk record; pr record; n int; amount numeric(12,4);
        today date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j.state <> 'running' THEN
    RAISE EXCEPTION 'job % is %, not running: no attempt may begin', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence: nothing is sent before binding', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = b.packet_sha256;
  SELECT * INTO pr FROM llm_prices WHERE price_ref = p_price_ref;
  IF pr IS NULL THEN RAISE EXCEPTION 'no price %', p_price_ref USING ERRCODE = 'foreign_key_violation'; END IF;
  SELECT coalesce(max(attempt_no), 0) + 1 INTO n FROM explanation_attempts WHERE job_id = p_job;
  amount := round(((pk.token_count + p_input_margin) * pr.input_cents_per_mtok
                   + p_max_tokens * pr.output_cents_per_mtok) / 1000000, 4);
  INSERT INTO explanation_attempts (job_id, attempt_no, stage, started_at, provider, model_id,
    deployment_id, schema_ref, prompt_ref, request_sha256, price_ref, input_cents_per_mtok,
    output_cents_per_mtok, packet_sha256, tokenizer_ref, input_tokens_counted,
    input_margin_tokens, max_tokens, reserved_cents)
  VALUES (p_job, n, p_stage, now(), pr.provider, pr.model_id, p_deployment_id, j.schema_ref,
    j.prompt_ref, p_request_sha256, pr.price_ref, pr.input_cents_per_mtok,
    pr.output_cents_per_mtok, pk.packet_sha256, pk.tokenizer_ref, pk.token_count,
    p_input_margin, p_max_tokens, amount);
  PERFORM reserve_on_ledger(j.system_budget_ref, amount, today);    -- system first
  PERFORM reserve_on_ledger(j.account_budget_ref, amount, today);   -- then account
  INSERT INTO budget_reservations (job_id, attempt_no, system_budget_ref, account_budget_ref,
    amount_cents, reserved_at, expires_at)
  VALUES (p_job, n, j.system_budget_ref, j.account_budget_ref, amount, now(), now() + p_ttl);
  RETURN n;
END $fn$;

CREATE FUNCTION settle_attempt(p_job bigint, p_attempt int, p_capability text,
                               p_outcome text, p_response_sha256 bytea, p_latency_ms int,
                               p_stop_reason text, p_in int, p_out int, p_reason int)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r record; a record; disp text; charge numeric(12,4); nte text; cost numeric(12,4);
        outc text := p_outcome;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  PERFORM 1 FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  SELECT * INTO r FROM budget_reservations
    WHERE job_id = p_job AND attempt_no = p_attempt FOR UPDATE;
  IF r IS NULL THEN
    RAISE EXCEPTION 'no reservation for %/%', p_job, p_attempt USING ERRCODE = 'no_data_found';
  END IF;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.system_budget_ref  FOR UPDATE;
  PERFORM 1 FROM budget_ledger WHERE budget_ref = r.account_budget_ref FOR UPDATE;
  SELECT * INTO a FROM explanation_attempts WHERE job_id = p_job AND attempt_no = p_attempt;
  IF p_in IS NOT NULL AND p_out IS NOT NULL THEN
    cost := round((p_in * a.input_cents_per_mtok + p_out * a.output_cents_per_mtok) / 1000000, 4);
  END IF;
  -- the classification follows the figures, so a paid over-run is recorded, never refused
  IF cost IS NOT NULL AND cost > a.reserved_cents THEN outc := 'over_bound'; END IF;
  INSERT INTO explanation_attempt_results (job_id, attempt_no, finished_at, latency_ms, outcome,
    response_sha256, stop_reason, input_tokens, output_tokens, reasoning_tokens, price_ref,
    input_cents_per_mtok, output_cents_per_mtok, max_tokens, reserved_cents,
    provider_reported_cents)
  VALUES (p_job, p_attempt, now(), p_latency_ms, outc, p_response_sha256, p_stop_reason, p_in,
    p_out, p_reason, a.price_ref, a.input_cents_per_mtok, a.output_cents_per_mtok, a.max_tokens,
    a.reserved_cents, cost);
  IF    cost IS NULL           THEN disp := 'reclaimed'; charge := r.amount_cents;
  ELSIF cost > r.amount_cents  THEN disp := 'capped';    charge := r.amount_cents;
        nte := 'provider reported ' || cost || ' against ' || r.amount_cents;
  ELSE  disp := 'settled';     charge := cost;
  END IF;
  INSERT INTO budget_reservation_settlements (reservation_id, amount_cents, job_id, attempt_no,
    disposition, provider_reported_cents, ledger_charge_cents, note, settled_at)
  VALUES (r.id, r.amount_cents, p_job, p_attempt, disp, cost, charge, nte, now());
  UPDATE budget_ledger SET reserved_cents = reserved_cents - r.amount_cents,
                           spent_cents    = spent_cents    + charge, updated_at = now()
   WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  IF disp = 'capped' THEN
    UPDATE budget_ledger SET fault_state = 'capped_underrecorded'
     WHERE budget_ref IN (r.system_budget_ref, r.account_budget_ref);
  END IF;
  RETURN disp;
END $fn$;

-- An expired, unsettled reservation is a call that may have been billed: it is recorded as a
-- timeout with no body, charged at its full amount, and the job takes its bounded retry.
CREATE FUNCTION reclaim_expired_reservations(p_now timestamptz)
RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE v record; j record; n int := 0;
BEGIN
  FOR v IN SELECT r.id, r.job_id, r.attempt_no FROM budget_reservations r
            WHERE r.expires_at <= p_now
              AND NOT EXISTS (SELECT 1 FROM budget_reservation_settlements s
                               WHERE s.reservation_id = r.id)
            ORDER BY r.id
  LOOP
    SELECT * INTO j FROM explanation_jobs WHERE id = v.job_id FOR UPDATE;
    IF j.run_id IS NOT NULL THEN CONTINUE; END IF;          -- replay work is MR-C's
    PERFORM 1 FROM budget_reservations WHERE id = v.id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM budget_reservation_settlements WHERE reservation_id = v.id) THEN
      CONTINUE;                                              -- settled while we waited
    END IF;
    PERFORM settle_attempt(v.job_id, v.attempt_no, NULL, 'timeout', NULL, NULL,
                           'reservation_expired', NULL, NULL, NULL);
    IF j.state = 'running' THEN
      IF j.retry_count < 3 THEN
        UPDATE explanation_jobs SET state = 'queued', retry_count = retry_count + 1
         WHERE id = v.job_id;
      ELSE
        UPDATE explanation_jobs SET state = 'failed', settled_at = now() WHERE id = v.job_id;
      END IF;
    END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END $fn$;

CREATE FUNCTION commit_explanation(p_job bigint, p_capability text, p_attempt int,
                                   p_classification text, p_confidence numeric,
                                   p_narrative text, p_citations jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j record; b record;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF jsonb_typeof(p_citations) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'citations must be a JSON array' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  UPDATE explanation_jobs SET state = 'done', settled_at = now() WHERE id = p_job;
  INSERT INTO explanations (job_id, is_done, attempt_no, is_ok, classification, confidence,
    narrative, evidence_snapshot_id, citation_count, committed_at)
  VALUES (p_job, true, p_attempt, true, p_classification, p_confidence, p_narrative,
    b.evidence_snapshot_id, jsonb_array_length(p_citations), now());
  INSERT INTO explanation_evidence (job_id, evidence_snapshot_id, evidence_item_id,
    available_at, cutoff_at, cited_ordinal, quoted_span)
  SELECT p_job, b.evidence_snapshot_id, (c.value->>'evidence_item_id')::bigint, i.available_at,
         j.cutoff_at, c.ordinality::int, c.value->>'quoted_span'
    FROM jsonb_array_elements(p_citations) WITH ORDINALITY AS c(value, ordinality)
    LEFT JOIN evidence_items i ON i.id = (c.value->>'evidence_item_id')::bigint
   ORDER BY c.ordinality;
END $fn$;
```

### 17.12 Privileges

```sql
REVOKE ALL ON analysts, llm_prices, explanation_request_packets, llm_response_artifacts,
  budget_ledger, budget_daily_usage, evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_job_transitions, explanation_jobs, explanation_job_evidence, explanation_attempts,
  explanation_attempt_results, budget_reservations, budget_reservation_settlements, explanations,
  explanation_evidence FROM edgewise_app, edgewise_worker;
GRANT SELECT ON analysts, llm_prices, explanation_request_packets, llm_response_artifacts,
  budget_ledger, budget_daily_usage, evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_job_transitions, explanation_jobs, explanation_job_evidence, explanation_attempts,
  explanation_attempt_results, budget_reservations, budget_reservation_settlements, explanations,
  explanation_evidence TO edgewise_app, edgewise_worker;
GRANT INSERT ON evidence_items, evidence_snapshots, evidence_snapshot_items,
  explanation_request_packets, llm_response_artifacts TO edgewise_worker;
GRANT USAGE ON SEQUENCE evidence_items_id_seq, evidence_snapshots_id_seq TO edgewise_worker;
GRANT SELECT ON episodes, episode_revisions, discrepancies TO edgewise_worker;

REVOKE ALL ON FUNCTION evidence_items_of_unbound_snapshot() FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION reserve_on_ledger(text, numeric, date) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_live_explanation_job(bigint, int, timestamptz, text, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_job_evidence(bigint, bigint, bytea) FROM PUBLIC;
REVOKE ALL ON FUNCTION transition_explanation_job(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION begin_attempt(bigint, text, text, text, bytea, text, int, int, interval) FROM PUBLIC;
REVOKE ALL ON FUNCTION settle_attempt(bigint, int, text, text, bytea, int, text, int, int, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION reclaim_expired_reservations(timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION commit_explanation(bigint, text, int, text, numeric, text, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION create_live_explanation_job(bigint, int, timestamptz, text, text, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_job_evidence(bigint, bigint, bytea) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION transition_explanation_job(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION begin_attempt(bigint, text, text, text, bytea, text, int, int, interval) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION settle_attempt(bigint, int, text, text, bytea, int, text, int, int, int) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION reclaim_expired_reservations(timestamptz) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION commit_explanation(bigint, text, int, text, numeric, text, jsonb) TO edgewise_worker;
```

---

## 18 MR-C — the executable DDL

**Applied, not read**, as §17 is: the DDL-as-written gate applies every `sql` block below, in order, in
one transaction, to a database migrated to `0017_explanation_layer`, and compares the catalog with
`0018_evaluation_layer`'s. Probed against PostgreSQL 16 before this revision was committed: applied in
one transaction, adding nine tables, and leaving every application table and non-extension function
owned by `edgewise_owner`.

### 18.1 Roles, the capability source, and the derivation completeness key

```sql
DO $do$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'edgewise_owner') THEN
    CREATE ROLE edgewise_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
  END IF;
END $do$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, edgewise_app, edgewise_worker;
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

ALTER TABLE session_derivations
  ADD COLUMN is_complete boolean GENERATED ALWAYS AS (state = 'complete') STORED;
ALTER TABLE session_derivations
  ADD CONSTRAINT session_derivations_id_is_complete_key UNIQUE (id, is_complete);

-- The Wave 2 transition guard compares to_jsonb(NEW) with to_jsonb(OLD). A STORED generated
-- column is NULL in NEW inside a BEFORE trigger, so the new is_complete made the two differ on
-- EVERY completion and refused them all. The comparison now excludes it; nothing else changes.
CREATE OR REPLACE FUNCTION enforce_derivation_transition() RETURNS trigger LANGUAGE plpgsql AS $fn$
      DECLARE missing_response bigint; missing_enum bigint; missing_account bigint; missing_snapshot bigint;
        current_session_state text;
      BEGIN
        IF OLD.state <> 'building' OR NEW.state NOT IN ('complete','abandoned') THEN
          RAISE EXCEPTION 'derivation % is terminal and immutable or transition is invalid', OLD.id
            USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        IF (to_jsonb(NEW) - ARRAY['state','settled_at','abandon_reason','is_complete']) IS DISTINCT FROM
           (to_jsonb(OLD) - ARRAY['state','settled_at','abandon_reason','is_complete']) THEN
          RAISE EXCEPTION 'derivation identity and versions are immutable'
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.state = 'abandoned' THEN
          IF NEW.abandon_reason IS NULL OR btrim(NEW.abandon_reason) = '' OR NEW.settled_at IS NULL THEN
            RAISE EXCEPTION 'abandonment requires a reason and settled_at'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END IF;
        SELECT state INTO current_session_state FROM collection_sessions WHERE id = NEW.session_id FOR SHARE;
        IF current_session_state <> 'sealed' THEN
          RAISE EXCEPTION 'completion requires sealed session (currently %)', current_session_state
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT p.id INTO missing_response FROM poll_responses p
          WHERE p.session_id = NEW.session_id
            AND NOT EXISTS (SELECT 1 FROM response_derivations r
              WHERE r.derivation_id = NEW.id AND r.poll_response_id = p.id)
          LIMIT 1;
        IF missing_response IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 2: response % is unaccounted', missing_response
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT r.poll_response_id INTO missing_enum FROM response_derivations r
          WHERE r.derivation_id = NEW.id AND r.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM response_markets m
              WHERE m.derivation_id = r.derivation_id AND m.poll_response_id = r.poll_response_id)
          LIMIT 1;
        IF missing_enum IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 3: derived response % has no enumeration', missing_enum
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT m.poll_response_id INTO missing_account FROM response_markets m
          WHERE m.derivation_id = NEW.id AND NOT EXISTS (
            SELECT 1 FROM market_derivations md JOIN provider_markets pm
              ON pm.id = md.provider_market_id AND pm.mapping_version = NEW.mapping_version
             WHERE md.derivation_id = m.derivation_id AND md.poll_response_id = m.poll_response_id
               AND md.provider_market_key = m.provider_market_key)
          LIMIT 1;
        IF missing_account IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 4: enumerated market in response % lacks accounting', missing_account
            USING ERRCODE = 'check_violation';
        END IF;
        SELECT md.poll_response_id INTO missing_snapshot FROM market_derivations md
          WHERE md.derivation_id = NEW.id AND md.status = 'derived'
            AND NOT EXISTS (SELECT 1 FROM market_snapshots s
              WHERE s.derivation_id = md.derivation_id AND s.poll_response_id = md.poll_response_id
                AND s.provider_market_id = md.provider_market_id)
          LIMIT 1;
        IF missing_snapshot IS NOT NULL THEN
          RAISE EXCEPTION 'completion clause 5: derived market in response % has no snapshot', missing_snapshot
            USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.settled_at IS NULL OR NEW.settled_at < NEW.started_at THEN
          RAISE EXCEPTION 'completion requires valid settled_at' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
      END $fn$;
```

### 18.2 Evaluation datasets and their cases (B21: IN-04 fields; the discrepancy is the key)

```sql
CREATE TABLE eval_datasets (
  id              bigserial PRIMARY KEY,
  slug            text NOT NULL UNIQUE CHECK (btrim(slug) <> ''),
  state           text NOT NULL CHECK (state IN ('draft','frozen')),
  is_frozen       boolean GENERATED ALWAYS AS (state = 'frozen') STORED,
  created_by      bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  created_at      timestamptz NOT NULL,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  case_method     text NOT NULL CHECK (btrim(case_method) <> ''),
  UNIQUE (id, is_frozen),
  CONSTRAINT eval_datasets_frozen_fields
    CHECK ((state = 'frozen') = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

ALTER TABLE discrepancies ADD CONSTRAINT discrepancies_episode_provenance_key
  UNIQUE (id, episode_id, episode_revision);

CREATE TABLE eval_cases (
  dataset_id     bigint NOT NULL REFERENCES eval_datasets(id) ON DELETE RESTRICT,
  case_key       text   NOT NULL,
  discrepancy_id bigint NOT NULL REFERENCES discrepancies(id) ON DELETE RESTRICT,
  reference      text   NOT NULL CHECK (reference IN
                   ('information_driven','liquidity_driven','stale_pricing','unresolved','ambiguous')),
  rationale      text   NOT NULL CHECK (btrim(rationale) <> ''),
  evidence_ref   text   NOT NULL CHECK (btrim(evidence_ref) <> ''),
  labelled_at    timestamptz NOT NULL,
  labeller_id    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  case_version   text   NOT NULL CHECK (btrim(case_version) <> ''),
  episode_id     bigint NOT NULL,
  episode_revision int  NOT NULL,
  PRIMARY KEY (dataset_id, case_key),
  UNIQUE (dataset_id, discrepancy_id),
  CONSTRAINT eval_cases_key_is_the_discrepancy CHECK (case_key = discrepancy_id::text),
  -- the case's episode revision is its discrepancy's, never asserted by the caller
  CONSTRAINT eval_cases_episode_provenance FOREIGN KEY (discrepancy_id, episode_id, episode_revision)
    REFERENCES discrepancies (id, episode_id, episode_revision) ON DELETE RESTRICT,
  -- one case per episode revision: a run binds one job per revision (revision 2.12, row 18)
  CONSTRAINT eval_cases_one_case_per_episode_revision UNIQUE (dataset_id, episode_id, episode_revision)
);

-- draft -> frozen is one-way; a frozen dataset is immutable; only a draft may be deleted
CREATE FUNCTION eval_dataset_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.state = 'frozen' THEN
      RAISE EXCEPTION 'frozen dataset % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.state = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is frozen and may not be updated', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state AND NOT (OLD.state = 'draft' AND NEW.state = 'frozen') THEN
    RAISE EXCEPTION 'illegal dataset transition % -> %', OLD.state, NEW.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.id <> OLD.id OR NEW.slug <> OLD.slug OR NEW.created_by <> OLD.created_by
     OR NEW.created_at <> OLD.created_at OR NEW.case_method <> OLD.case_method THEN
    RAISE EXCEPTION 'dataset % identity is immutable', OLD.id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_eval_dataset_lifecycle BEFORE UPDATE OR DELETE ON eval_datasets
  FOR EACH ROW EXECUTE FUNCTION eval_dataset_lifecycle();

-- the cases of a frozen dataset reject INSERT, UPDATE and DELETE, under the dataset's lock
CREATE FUNCTION eval_cases_of_a_draft() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE did bigint; st text;
BEGIN
  IF TG_OP = 'DELETE' THEN did := OLD.dataset_id; ELSE did := NEW.dataset_id; END IF;
  SELECT state INTO st FROM eval_datasets WHERE id = did FOR SHARE;
  IF st = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is frozen: its cases may not change', did
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.dataset_id <> NEW.dataset_id THEN
      SELECT state INTO st FROM eval_datasets WHERE id = OLD.dataset_id FOR SHARE;
      IF st = 'frozen' THEN
        RAISE EXCEPTION 'dataset % is frozen: its cases may not change', OLD.dataset_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_eval_cases_of_a_draft BEFORE INSERT OR UPDATE OR DELETE ON eval_cases
  FOR EACH ROW EXECUTE FUNCTION eval_cases_of_a_draft();
```

### 18.3 Runs: pinned at creation, with a final manifest and frozen membership

```sql
CREATE TABLE backtest_runs (
  id              bigserial PRIMARY KEY,
  requested_by    bigint NOT NULL REFERENCES analysts(id) ON DELETE RESTRICT,
  dataset_id      bigint NOT NULL,
  dataset_frozen  boolean NOT NULL DEFAULT true CHECK (dataset_frozen),
  state           text NOT NULL CHECK (state IN
                    ('queued','running','completed','partial','failed','aborted')),
  is_completed    boolean GENERATED ALWAYS AS (state = 'completed') STORED,
  is_terminal     boolean GENERATED ALWAYS AS
                    (state IN ('completed','partial','failed','aborted')) STORED,
  disposable      boolean NOT NULL DEFAULT false,
  requested_at    timestamptz NOT NULL,
  -- run-level provenance only: the latest included case's detection time. Every case is
  -- explained at ITS OWN cutoff (run_case_inputs.cutoff_at), never at this one.
  cutoff_at       timestamptz NOT NULL,
  settled_at      timestamptz,
  detector_method text NOT NULL CHECK (btrim(detector_method) <> ''),
  threshold_ref   text NOT NULL CHECK (btrim(threshold_ref) <> ''),
  metric_method   text NOT NULL CHECK (btrim(metric_method) <> ''),
  note            text,
  failure_reason  text,
  UNIQUE (id, cutoff_at),
  UNIQUE (id, is_completed),
  UNIQUE (id, dataset_id),
  FOREIGN KEY (dataset_id, dataset_frozen)
    REFERENCES eval_datasets (id, is_frozen) ON DELETE RESTRICT,
  CONSTRAINT backtest_runs_settled_iff_terminal CHECK (is_terminal = (settled_at IS NOT NULL)),
  CONSTRAINT backtest_runs_failure_reason_only_when_failed
    CHECK (failure_reason IS NULL OR state IN ('failed','aborted'))
);

CREATE TABLE run_input_manifests (
  run_id          bigint PRIMARY KEY REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  is_final        boolean NOT NULL DEFAULT false,
  frozen_at       timestamptz,
  manifest_sha256 bytea CHECK (octet_length(manifest_sha256) = 32),
  UNIQUE (run_id, is_final),
  CONSTRAINT run_input_manifests_final_fields
    CHECK (is_final = (frozen_at IS NOT NULL AND manifest_sha256 IS NOT NULL))
);

CREATE TABLE run_input_sessions (
  run_id            bigint NOT NULL REFERENCES run_input_manifests(run_id) ON DELETE RESTRICT,
  session_id        bigint NOT NULL,
  derivation_id     bigint NOT NULL,
  -- the derivation's transform version, pinned into the manifest at creation
  transform_version int    NOT NULL,
  is_sealed         boolean NOT NULL CHECK (is_sealed),
  is_complete       boolean NOT NULL CHECK (is_complete),
  PRIMARY KEY (run_id, session_id, derivation_id),
  FOREIGN KEY (derivation_id, session_id)
    REFERENCES session_derivations (id, session_id) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, is_complete)
    REFERENCES session_derivations (id, is_complete) ON DELETE RESTRICT,
  FOREIGN KEY (derivation_id, transform_version)
    REFERENCES session_derivations (id, transform_version) ON DELETE RESTRICT,
  FOREIGN KEY (session_id, is_sealed)
    REFERENCES collection_sessions (id, is_sealed) ON DELETE RESTRICT
);

CREATE FUNCTION membership_frozen() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; f boolean;
BEGIN
  r := CASE WHEN TG_OP = 'DELETE' THEN OLD.run_id ELSE NEW.run_id END;
  SELECT is_final INTO f FROM run_input_manifests WHERE run_id = r FOR SHARE;
  IF f THEN
    RAISE EXCEPTION 'manifest % is final: membership may not change', r
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.run_id <> NEW.run_id THEN
      SELECT is_final INTO f FROM run_input_manifests WHERE run_id = OLD.run_id FOR SHARE;
      IF f THEN
        RAISE EXCEPTION 'manifest % is final', OLD.run_id
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $fn$;
CREATE TRIGGER trg_membership_frozen BEFORE INSERT OR UPDATE OR DELETE ON run_input_sessions
  FOR EACH ROW EXECUTE FUNCTION membership_frozen();

-- once final: the hash, the freeze time and the run identity are immutable; never unfinalized
CREATE FUNCTION manifest_frozen() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_final THEN
      RAISE EXCEPTION 'manifest % is final and may not be deleted', OLD.run_id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_final THEN
    RAISE EXCEPTION 'manifest % is final and may not be changed', OLD.run_id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_manifest_frozen BEFORE UPDATE OR DELETE ON run_input_manifests
  FOR EACH ROW EXECUTE FUNCTION manifest_frozen();
```

### 18.4 Leases: append-only, one current per run

```sql
CREATE TABLE run_leases (
  run_id        bigint NOT NULL REFERENCES backtest_runs(id) ON DELETE RESTRICT,
  epoch         bigint NOT NULL CHECK (epoch >= 1),
  owner_label   text   NOT NULL,
  capability_sha256 bytea NOT NULL CHECK (octet_length(capability_sha256) = 32),
  acquired_at   timestamptz NOT NULL,
  expires_at    timestamptz NOT NULL,
  superseded_at timestamptz,
  PRIMARY KEY (run_id, epoch),
  CHECK (expires_at > acquired_at),
  CHECK (superseded_at IS NULL OR superseded_at >= acquired_at)
);
CREATE UNIQUE INDEX uq_current_run_lease ON run_leases (run_id) WHERE superseded_at IS NULL;

CREATE FUNCTION run_lease_append_only() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'run_leases is append-only: DELETE is not permitted'
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF OLD.superseded_at IS NOT NULL THEN
    RAISE EXCEPTION 'lease %/% is already superseded', OLD.run_id, OLD.epoch
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF NEW.superseded_at IS NULL
     OR (NEW.run_id, NEW.epoch, NEW.owner_label, NEW.capability_sha256, NEW.acquired_at,
         NEW.expires_at)
        IS DISTINCT FROM
        (OLD.run_id, OLD.epoch, OLD.owner_label, OLD.capability_sha256, OLD.acquired_at,
         OLD.expires_at) THEN
    RAISE EXCEPTION 'a lease may only be superseded; its identity is immutable'
      USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_run_lease_append_only BEFORE UPDATE OR DELETE ON run_leases
  FOR EACH ROW EXECUTE FUNCTION run_lease_append_only();

CREATE FUNCTION run_lifecycle() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE final_ok boolean; held bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.is_terminal AND OLD.state <> 'aborted' THEN
      RAISE EXCEPTION 'terminal run % may not be deleted', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NOT OLD.disposable THEN
      RAISE EXCEPTION 'run % is not disposable', OLD.id
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.is_terminal THEN
    RAISE EXCEPTION 'run % is terminal (%) and may not be updated', OLD.id, OLD.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.state <> OLD.state THEN
    IF NOT ((OLD.state, NEW.state) IN (('queued','running'), ('queued','aborted'),
            ('running','completed'), ('running','partial'), ('running','failed'))) THEN
      RAISE EXCEPTION 'illegal run transition % -> %', OLD.state, NEW.state
        USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NEW.state IN ('running','completed','partial','failed') THEN
      SELECT is_final INTO final_ok FROM run_input_manifests WHERE run_id = NEW.id FOR SHARE;
      IF final_ok IS NOT TRUE THEN
        RAISE EXCEPTION 'run % cannot enter % without a final input manifest', NEW.id, NEW.state
          USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
    IF NEW.state IN ('completed','partial','failed','aborted') THEN
      SELECT epoch INTO held FROM run_leases
        WHERE run_id = NEW.id AND superseded_at IS NULL FOR UPDATE;
      IF held IS NOT NULL THEN
        RAISE EXCEPTION 'run % still holds lease epoch %: supersede it before terminalizing',
          NEW.id, held USING ERRCODE = 'object_not_in_prerequisite_state';
      END IF;
    END IF;
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_run_lifecycle BEFORE UPDATE OR DELETE ON backtest_runs
  FOR EACH ROW EXECUTE FUNCTION run_lifecycle();
```

### 18.5 Case inputs, case results and aggregate results

```sql
CREATE TABLE run_case_inputs (
  run_id               bigint NOT NULL,
  dataset_id           bigint NOT NULL,
  case_key             text   NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  -- THE CASE'S OWN cutoff: its discrepancy's detection time. Revision 2.12 replaces 2.10's
  -- key to the RUN's cutoff, which forced every case onto the latest case's cutoff.
  cutoff_at            timestamptz NOT NULL,
  run_cutoff_at        timestamptz NOT NULL,
  explanation_job_id   bigint NOT NULL,
  epoch                bigint NOT NULL,
  bound_at             timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  UNIQUE (run_id, case_key, explanation_job_id, evidence_snapshot_id),
  UNIQUE (run_id, explanation_job_id),
  FOREIGN KEY (run_id, dataset_id) REFERENCES backtest_runs (id, dataset_id) ON DELETE RESTRICT,
  FOREIGN KEY (dataset_id, case_key) REFERENCES eval_cases (dataset_id, case_key) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, run_cutoff_at) REFERENCES backtest_runs (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, run_id)
    REFERENCES explanation_jobs (id, run_id) ON DELETE RESTRICT,
  FOREIGN KEY (explanation_job_id, evidence_snapshot_id)
    REFERENCES explanation_job_evidence (job_id, evidence_snapshot_id) ON DELETE RESTRICT,
  FOREIGN KEY (evidence_snapshot_id, cutoff_at)
    REFERENCES evidence_snapshots (id, cutoff_at) ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  CONSTRAINT run_case_inputs_within_run_cutoff CHECK (cutoff_at <= run_cutoff_at)
);

CREATE TABLE run_case_results (
  run_id               bigint NOT NULL,
  case_key             text   NOT NULL,
  explanation_job_id   bigint NOT NULL,
  evidence_snapshot_id bigint NOT NULL,
  epoch                bigint NOT NULL,
  outcome_class        text   NOT NULL CHECK (outcome_class IN
                         ('information_driven','liquidity_driven','stale_pricing','unresolved',
                          'deferred','failed')),
  computed_at          timestamptz NOT NULL,
  PRIMARY KEY (run_id, case_key),
  FOREIGN KEY (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    REFERENCES run_case_inputs (run_id, case_key, explanation_job_id, evidence_snapshot_id)
    ON DELETE RESTRICT,
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT
);

CREATE TABLE backtest_results (
  run_id         bigint NOT NULL,
  metric         text   NOT NULL,
  epoch          bigint NOT NULL,
  numerator      numeric(18,6),
  denominator    numeric(18,6),
  value          numeric(18,6),
  method_version text NOT NULL CHECK (btrim(method_version) <> ''),
  computed_at    timestamptz NOT NULL,
  PRIMARY KEY (run_id, metric),
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT,
  CONSTRAINT backtest_results_unavailable_when_no_denominator
    CHECK ((coalesce(denominator, 0) = 0) = (value IS NULL))
);

CREATE TRIGGER trg_case_inputs_append_only BEFORE UPDATE OR DELETE ON run_case_inputs
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER trg_case_results_append_only BEFORE UPDATE OR DELETE ON run_case_results
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER trg_backtest_results_append_only BEFORE UPDATE OR DELETE ON backtest_results
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
```

### 18.6 The explanation layer joins the run layer: the two composite keys

```sql
ALTER TABLE explanation_jobs ADD CONSTRAINT explanation_jobs_run_cutoff_fkey
  FOREIGN KEY (run_id, run_cutoff_at) REFERENCES backtest_runs (id, cutoff_at) ON DELETE RESTRICT;
ALTER TABLE explanation_jobs ADD CONSTRAINT explanation_jobs_run_epoch_fkey
  FOREIGN KEY (run_id, epoch) REFERENCES run_leases (run_id, epoch) ON DELETE RESTRICT;
```

### 18.7 The fences: every run-worker write, under the lease's lock

```sql
CREATE FUNCTION fence_current_lease() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint;
BEGIN
  IF NEW.run_id IS NULL THEN RETURN NEW; END IF;      -- a live job is not run-fenced
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = NEW.run_id AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', NEW.run_id
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF NEW.epoch <> cur THEN
    RAISE EXCEPTION 'stale lease epoch % for run % (current %)', NEW.epoch, NEW.run_id, cur
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_fence_case_inputs BEFORE INSERT ON run_case_inputs
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_case_results BEFORE INSERT ON run_case_results
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_backtest_results BEFORE INSERT ON backtest_results
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();
CREATE TRIGGER trg_fence_run_jobs BEFORE INSERT ON explanation_jobs
  FOR EACH ROW EXECUTE FUNCTION fence_current_lease();

CREATE FUNCTION fence_through_job() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE j_run bigint; j_epoch bigint; cur bigint; jid bigint;
BEGIN
  IF TG_TABLE_NAME = 'budget_reservation_settlements' THEN
    SELECT v.job_id INTO jid FROM budget_reservations v WHERE v.id = NEW.reservation_id;
  ELSIF TG_TABLE_NAME = 'explanation_jobs' THEN
    jid := OLD.id;
  ELSE
    jid := NEW.job_id;
  END IF;
  SELECT run_id, epoch INTO j_run, j_epoch FROM explanation_jobs WHERE id = jid;
  IF j_run IS NULL THEN RETURN NEW; END IF;
  SELECT epoch INTO cur FROM run_leases
    WHERE run_id = j_run AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL OR j_epoch <> cur THEN
    RAISE EXCEPTION 'job % bound to run % epoch %, current lease % (%)',
      jid, j_run, j_epoch, cur, TG_TABLE_NAME USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  RETURN NEW;
END $fn$;
CREATE TRIGGER trg_fence_attempts BEFORE INSERT ON explanation_attempts
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_reservations BEFORE INSERT ON budget_reservations
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_attempt_results BEFORE INSERT ON explanation_attempt_results
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_settlements BEFORE INSERT ON budget_reservation_settlements
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
CREATE TRIGGER trg_fence_job_transition BEFORE UPDATE ON explanation_jobs
  FOR EACH ROW EXECUTE FUNCTION fence_through_job();
```

### 18.8 Capability authority: 256 random bits, stored only as a digest

```sql
CREATE FUNCTION assert_run_capability(p_run bigint, p_capability text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; h bytea;
BEGIN
  SELECT epoch, capability_sha256 INTO cur, h FROM run_leases
    WHERE run_id = p_run AND superseded_at IS NULL FOR SHARE;
  IF cur IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_capability IS NULL OR p_capability !~ '^[0-9a-f]{64}$'
     OR sha256(decode(p_capability, 'hex')) <> h THEN
    RAISE EXCEPTION 'capability does not match the current lease on run %', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN cur;
END $fn$;

-- replaces MR-A's fail-closed body: a run-scoped job now needs the current lease's capability
CREATE OR REPLACE FUNCTION assert_capability(p_job bigint, p_capability text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r bigint; e bigint; present boolean; cur bigint;
BEGIN
  SELECT run_id, epoch, true INTO r, e, present FROM explanation_jobs WHERE id = p_job;
  IF present IS NULL THEN
    RAISE EXCEPTION 'no such job %', p_job USING ERRCODE = 'no_data_found';
  END IF;
  IF r IS NULL THEN RETURN; END IF;                 -- a live job is not run-fenced
  cur := assert_run_capability(r, p_capability);
  IF e <> cur THEN
    RAISE EXCEPTION 'job % is bound to stale epoch % of run % (current %)', p_job, e, r, cur
      USING ERRCODE = 'insufficient_privilege';
  END IF;
END $fn$;

CREATE FUNCTION acquire_run_lease(p_run bigint, p_label text, p_ttl interval)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE tok bytea; nxt bigint; st text;
BEGIN
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;            -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running: no lease may be acquired', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE run_leases SET superseded_at = now()                                      -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL AND expires_at <= now();
  IF EXISTS (SELECT 1 FROM run_leases WHERE run_id = p_run AND superseded_at IS NULL) THEN
    RAISE EXCEPTION 'run % already has a live lease', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT coalesce(max(epoch), 0) + 1 INTO nxt FROM run_leases WHERE run_id = p_run;
  tok := gen_random_bytes(32);
  INSERT INTO run_leases (run_id, epoch, owner_label, capability_sha256, acquired_at, expires_at)
  VALUES (p_run, nxt, p_label, sha256(tok), now(), now() + p_ttl);
  RETURN encode(tok, 'hex');      -- the ONLY time the raw token leaves the database
END $fn$;

CREATE FUNCTION terminalize_run(p_run bigint, p_capability text, p_state text, p_reason text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur_epoch bigint; cur_hash bytea; final_ok boolean; unsettled int; st text;
BEGIN
  IF p_state NOT IN ('completed','partial','failed') THEN
    RAISE EXCEPTION 'terminalize_run handles completed/partial/failed, not %', p_state
      USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT state INTO st FROM backtest_runs WHERE id = p_run FOR UPDATE;              -- 1. run
  IF st IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  IF st <> 'running' THEN
    RAISE EXCEPTION 'run % is %, not running', p_run, st
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT is_final INTO final_ok                                                     -- 2. manifest
    FROM run_input_manifests WHERE run_id = p_run FOR SHARE;
  IF final_ok IS NOT TRUE THEN
    RAISE EXCEPTION 'run % has no final input manifest', p_run
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT epoch, capability_sha256 INTO cur_epoch, cur_hash FROM run_leases           -- 3. lease
    WHERE run_id = p_run AND superseded_at IS NULL FOR UPDATE;
  IF cur_epoch IS NULL THEN
    RAISE EXCEPTION 'run % holds no current lease', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_capability IS NULL OR p_capability !~ '^[0-9a-f]{64}$'
     OR sha256(decode(p_capability, 'hex')) <> cur_hash THEN
    RAISE EXCEPTION 'capability does not match the current lease on run %', p_run
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_state = 'completed' THEN                              -- PROC-02, scoped to THIS run
    SELECT count(*) INTO unsettled FROM run_case_inputs i
      WHERE i.run_id = p_run
        AND NOT EXISTS (SELECT 1 FROM run_case_results r
                         WHERE r.run_id = i.run_id AND r.case_key = i.case_key);
    IF unsettled > 0 THEN
      RAISE EXCEPTION 'run % has % unsettled case(s): it may be partial, not completed',
        p_run, unsettled USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
  END IF;
  UPDATE run_leases SET superseded_at = now() WHERE run_id = p_run AND epoch = cur_epoch;  -- 4.
  UPDATE backtest_runs SET state = p_state, settled_at = now(),                             -- 5.
    failure_reason = CASE WHEN p_state = 'failed' THEN coalesce(p_reason, 'failed') END
   WHERE id = p_run;
END $fn$;
```

### 18.9 Run, dataset and case procedures

```sql
-- PROC-06: validated and pinned at creation, before any cost-incurring work (decision 2.12/2)
CREATE FUNCTION create_backtest_run(p_requested_by bigint, p_dataset bigint, p_note text,
                                    p_detector_method text, p_threshold_ref text,
                                    p_metric_method text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE st text; n int; bad text; cutoff timestamptz; rid bigint;
BEGIN
  SELECT state INTO st FROM eval_datasets WHERE id = p_dataset FOR SHARE;
  IF st IS NULL THEN
    RAISE EXCEPTION 'no such dataset %', p_dataset USING ERRCODE = 'no_data_found';
  END IF;
  IF st <> 'frozen' THEN
    RAISE EXCEPTION 'dataset % is not frozen: a run needs a frozen dataset', p_dataset
      USING ERRCODE = 'check_violation';
  END IF;
  SELECT count(*) INTO n FROM eval_cases c WHERE c.dataset_id = p_dataset;
  IF n = 0 THEN
    RAISE EXCEPTION 'dataset % has no cases', p_dataset USING ERRCODE = 'check_violation';
  END IF;
  SELECT c.case_key INTO bad FROM eval_cases c
    JOIN discrepancies d ON d.id = c.discrepancy_id
    JOIN detector_scopes s ON s.id = d.scope_id
    JOIN session_derivations sd ON sd.id = s.derivation_id
    JOIN collection_sessions cs ON cs.id = sd.session_id
   WHERE c.dataset_id = p_dataset AND NOT (sd.state = 'complete' AND cs.is_sealed)
   ORDER BY c.case_key LIMIT 1;
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'case % has no sealed session with a complete derivation', bad
      USING ERRCODE = 'check_violation';
  END IF;
  SELECT max(d.detected_at) INTO cutoff FROM eval_cases c
    JOIN discrepancies d ON d.id = c.discrepancy_id WHERE c.dataset_id = p_dataset;
  INSERT INTO backtest_runs (requested_by, dataset_id, state, requested_at, cutoff_at,
    detector_method, threshold_ref, metric_method, note)
  VALUES (p_requested_by, p_dataset, 'queued', now(), cutoff, p_detector_method,
    p_threshold_ref, p_metric_method, p_note)
  RETURNING id INTO rid;
  INSERT INTO run_input_manifests (run_id) VALUES (rid);
  INSERT INTO run_input_sessions (run_id, session_id, derivation_id, transform_version,
    is_sealed, is_complete)
  SELECT DISTINCT rid, sd.session_id, sd.id, sd.transform_version, true, true
    FROM eval_cases c JOIN discrepancies d ON d.id = c.discrepancy_id
    JOIN detector_scopes s ON s.id = d.scope_id
    JOIN session_derivations sd ON sd.id = s.derivation_id
   WHERE c.dataset_id = p_dataset;
  UPDATE run_input_manifests m SET is_final = true, frozen_at = now(),
    manifest_sha256 = (SELECT sha256(convert_to(string_agg(
        s.session_id::text || ':' || s.derivation_id::text || ':' || s.transform_version::text,
        ',' ORDER BY s.session_id, s.derivation_id), 'UTF8'))
      FROM run_input_sessions s WHERE s.run_id = m.run_id)
  WHERE m.run_id = rid;
  RETURN rid;
END $fn$;

CREATE FUNCTION start_backtest_run(p_run bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
BEGIN
  UPDATE backtest_runs SET state = 'running' WHERE id = p_run;
  IF NOT FOUND THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
END $fn$;

CREATE FUNCTION create_eval_dataset(p_slug text, p_created_by bigint, p_case_method text,
                                    p_cases jsonb)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE did bigint;
BEGIN
  IF jsonb_typeof(p_cases) IS DISTINCT FROM 'array' OR jsonb_array_length(p_cases) = 0 THEN
    RAISE EXCEPTION 'a dataset is created with at least one case' USING ERRCODE = 'check_violation';
  END IF;
  INSERT INTO eval_datasets (slug, state, created_by, created_at, case_method)
  VALUES (p_slug, 'draft', p_created_by, now(), p_case_method) RETURNING id INTO did;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_cases) AS c
              LEFT JOIN discrepancies d ON d.id = (c->>'discrepancy_id')::bigint
             WHERE d.id IS NULL) THEN
    RAISE EXCEPTION 'a case names a discrepancy that does not exist'
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO eval_cases (dataset_id, case_key, discrepancy_id, reference, rationale,
    evidence_ref, labelled_at, labeller_id, case_version, episode_id, episode_revision)
  SELECT did, c->>'discrepancy_id', d.id, c->>'reference',
         c->>'rationale', c->>'evidence_ref', (c->>'labelled_at')::timestamptz, p_created_by,
         c->>'case_version', d.episode_id, d.episode_revision
    FROM jsonb_array_elements(p_cases) AS c
    JOIN discrepancies d ON d.id = (c->>'discrepancy_id')::bigint;
  RETURN did;
END $fn$;

-- freezing digests the deterministically ordered cases, under the dataset's lock
CREATE FUNCTION freeze_eval_dataset(p_dataset bigint, p_expected_cases int)
RETURNS bytea LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE st text; n int; digest bytea;
BEGIN
  SELECT state INTO st FROM eval_datasets WHERE id = p_dataset FOR UPDATE;
  IF st IS NULL THEN
    RAISE EXCEPTION 'no such dataset %', p_dataset USING ERRCODE = 'no_data_found';
  END IF;
  IF st = 'frozen' THEN
    RAISE EXCEPTION 'dataset % is already frozen', p_dataset USING ERRCODE = 'unique_violation';
  END IF;
  SELECT count(*) INTO n FROM eval_cases c WHERE c.dataset_id = p_dataset;
  IF n <> p_expected_cases THEN
    RAISE EXCEPTION 'dataset % has % cases, not the % that were shown', p_dataset, n,
      p_expected_cases USING ERRCODE = 'check_violation';
  END IF;
  SELECT sha256(convert_to(string_agg(
           c.case_key || ':' || c.reference || ':' || c.case_version || ':' || c.evidence_ref,
           ',' ORDER BY c.discrepancy_id), 'UTF8'))
    INTO digest FROM eval_cases c WHERE c.dataset_id = p_dataset;
  UPDATE eval_datasets SET state = 'frozen', frozen_at = now(), manifest_sha256 = digest
   WHERE id = p_dataset;
  RETURN digest;
END $fn$;

-- a run-scoped job for one case, at THE CASE'S cutoff, under the current lease
CREATE FUNCTION create_run_explanation_job(p_run bigint, p_capability text, p_case_key text,
  p_system_budget text, p_account_budget text, p_prompt_ref text, p_model_ref text,
  p_schema_ref text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE r record; c record; cur bigint; owner_of bigint; jid bigint;
BEGIN
  SELECT * INTO r FROM backtest_runs WHERE id = p_run;
  IF r IS NULL THEN RAISE EXCEPTION 'no such run %', p_run USING ERRCODE = 'no_data_found'; END IF;
  cur := assert_run_capability(p_run, p_capability);
  SELECT d.episode_id, d.episode_revision, d.detected_at INTO c FROM eval_cases e
    JOIN discrepancies d ON d.id = e.discrepancy_id
   WHERE e.dataset_id = r.dataset_id AND e.case_key = p_case_key;
  IF c IS NULL THEN
    RAISE EXCEPTION 'case % is not in run %''s dataset', p_case_key, p_run
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  SELECT account_id INTO owner_of FROM budget_ledger
   WHERE budget_ref = p_account_budget AND scope = 'account';
  IF owner_of IS DISTINCT FROM r.requested_by THEN
    RAISE EXCEPTION 'account ledger % does not belong to the requesting analyst', p_account_budget
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO explanation_jobs (episode_id, episode_revision, requested_by, run_id, run_cutoff_at,
    epoch, state, cutoff_at, system_budget_ref, account_budget_ref, prompt_ref, model_ref,
    schema_ref, created_at)
  VALUES (c.episode_id, c.episode_revision, r.requested_by, p_run, r.cutoff_at, cur, 'queued',
    c.detected_at, p_system_budget, p_account_budget, p_prompt_ref, p_model_ref, p_schema_ref, now())
  ON CONFLICT (episode_id, episode_revision, run_id) WHERE run_id IS NOT NULL DO NOTHING
  RETURNING id INTO jid;
  IF jid IS NULL THEN
    SELECT id INTO jid FROM explanation_jobs
     WHERE episode_id = c.episode_id AND episode_revision = c.episode_revision AND run_id = p_run;
  END IF;
  RETURN jid;
END $fn$;

-- the capability-bearing binding for a run-scoped job (MR-A's three-argument form stays for
-- live jobs, and still refuses a run-scoped one: it offers no capability)
CREATE FUNCTION bind_job_evidence(p_job bigint, p_snapshot bigint, p_packet bytea,
                                  p_capability text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE snap_cutoff timestamptz; j record; pk record;
BEGIN
  PERFORM assert_capability(p_job, p_capability);
  SELECT * INTO j FROM explanation_jobs WHERE id = p_job FOR UPDATE;
  IF j.state <> 'queued' THEN
    RAISE EXCEPTION 'job % is %, not queued: evidence binds before inference', p_job, j.state
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  IF EXISTS (SELECT 1 FROM explanation_job_evidence WHERE job_id = p_job) THEN
    RAISE EXCEPTION 'job % is already bound', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT * INTO pk FROM explanation_request_packets WHERE packet_sha256 = p_packet;
  IF pk IS NULL THEN
    RAISE EXCEPTION 'packet is not registered' USING ERRCODE = 'foreign_key_violation';
  END IF;
  IF (pk.prompt_ref, pk.schema_ref, pk.model_ref) IS DISTINCT FROM
     (j.prompt_ref, j.schema_ref, j.model_ref) THEN
    RAISE EXCEPTION 'packet references differ from job % references', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  SELECT cutoff_at INTO snap_cutoff FROM evidence_snapshots WHERE id = p_snapshot FOR UPDATE;
  IF snap_cutoff IS NULL THEN RAISE EXCEPTION 'no such snapshot %', p_snapshot; END IF;
  IF j.cutoff_at <> snap_cutoff THEN
    RAISE EXCEPTION 'snapshot cutoff % <> job cutoff %', snap_cutoff, j.cutoff_at
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  UPDATE evidence_snapshots SET bound_at = coalesce(bound_at, now()) WHERE id = p_snapshot;
  INSERT INTO explanation_job_evidence
    (job_id, evidence_snapshot_id, cutoff_at, bound_at, packet_sha256)
  VALUES (p_job, p_snapshot, j.cutoff_at, now(), p_packet);
END $fn$;

CREATE FUNCTION bind_case(p_run bigint, p_capability text, p_case_key text, p_job bigint)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; r record; b record;
BEGIN
  SELECT * INTO r FROM backtest_runs WHERE id = p_run;
  cur := assert_run_capability(p_run, p_capability);
  SELECT * INTO b FROM explanation_job_evidence WHERE job_id = p_job;
  IF b IS NULL THEN
    RAISE EXCEPTION 'job % has no bound evidence', p_job
      USING ERRCODE = 'object_not_in_prerequisite_state';
  END IF;
  INSERT INTO run_case_inputs (run_id, dataset_id, case_key, evidence_snapshot_id, cutoff_at,
    run_cutoff_at, explanation_job_id, epoch, bound_at)
  VALUES (p_run, r.dataset_id, p_case_key, b.evidence_snapshot_id, b.cutoff_at, r.cutoff_at,
    p_job, cur, now());
END $fn$;

CREATE FUNCTION record_case_result(p_run bigint, p_capability text, p_case_key text,
                                   p_outcome_class text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint; i record;
BEGIN
  cur := assert_run_capability(p_run, p_capability);
  SELECT * INTO i FROM run_case_inputs WHERE run_id = p_run AND case_key = p_case_key;
  IF i IS NULL THEN
    RAISE EXCEPTION 'case % was never bound in run %', p_case_key, p_run
      USING ERRCODE = 'foreign_key_violation';
  END IF;
  INSERT INTO run_case_results (run_id, case_key, explanation_job_id, evidence_snapshot_id, epoch,
    outcome_class, computed_at)
  VALUES (p_run, p_case_key, i.explanation_job_id, i.evidence_snapshot_id, cur, p_outcome_class,
    now());
END $fn$;

CREATE FUNCTION record_backtest_result(p_run bigint, p_capability text, p_metric text,
  p_numerator numeric, p_denominator numeric, p_value numeric, p_method text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $fn$
DECLARE cur bigint;
BEGIN
  cur := assert_run_capability(p_run, p_capability);
  INSERT INTO backtest_results (run_id, metric, epoch, numerator, denominator, value,
    method_version, computed_at)
  VALUES (p_run, p_metric, cur, p_numerator, p_denominator, p_value, p_method, now());
END $fn$;
```

### 18.10 Ownership and privileges: the three-role model (A-29)

```sql
-- Every application object moves to edgewise_owner (NOLOGIN), so no login role owns a table or a
-- definer function. Alembic's bookkeeping table stays with the migration role.
DO $do$
DECLARE o record;
BEGIN
  FOR o IN SELECT c.relname, c.relkind FROM pg_class c
            WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','v','S')
              AND c.relname <> 'alembic_version'
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'a'
                                AND c.relkind = 'S')
  LOOP
    EXECUTE format('ALTER %s public.%I OWNER TO edgewise_owner',
      CASE o.relkind WHEN 'r' THEN 'TABLE' WHEN 'v' THEN 'VIEW' ELSE 'SEQUENCE' END, o.relname);
  END LOOP;
  FOR o IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
            WHERE p.pronamespace = 'public'::regnamespace
              AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER FUNCTION %s OWNER TO edgewise_owner', o.sig);
  END LOOP;
END $do$;
ALTER FUNCTION evaluate_feed_health(bigint, timestamptz, int, int, int, text)
  SET search_path = pg_catalog, public;

REVOKE ALL ON eval_datasets, eval_cases, backtest_runs, run_input_manifests, run_input_sessions,
  run_leases, run_case_inputs, run_case_results, backtest_results FROM edgewise_app, edgewise_worker;
GRANT SELECT ON eval_datasets, eval_cases, backtest_runs, run_input_manifests, run_input_sessions,
  run_case_inputs, run_case_results, backtest_results TO edgewise_app, edgewise_worker;
-- the capability digest is unreadable; the rest of the lease is not
GRANT SELECT (run_id, epoch, owner_label, acquired_at, expires_at, superseded_at)
  ON run_leases TO edgewise_app, edgewise_worker;

REVOKE ALL ON FUNCTION eval_cases_of_a_draft() FROM PUBLIC;
REVOKE ALL ON FUNCTION membership_frozen() FROM PUBLIC;
REVOKE ALL ON FUNCTION run_lifecycle() FROM PUBLIC;
REVOKE ALL ON FUNCTION fence_current_lease() FROM PUBLIC;
REVOKE ALL ON FUNCTION fence_through_job() FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_run_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION assert_capability(bigint, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION acquire_run_lease(bigint, text, interval) FROM PUBLIC;
REVOKE ALL ON FUNCTION terminalize_run(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_backtest_run(bigint, bigint, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION start_backtest_run(bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_eval_dataset(text, bigint, text, jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION freeze_eval_dataset(bigint, int) FROM PUBLIC;
REVOKE ALL ON FUNCTION create_run_explanation_job(bigint, text, text, text, text, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_job_evidence(bigint, bigint, bytea, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION bind_case(bigint, text, text, bigint) FROM PUBLIC;
REVOKE ALL ON FUNCTION record_case_result(bigint, text, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION record_backtest_result(bigint, text, text, numeric, numeric, numeric, text) FROM PUBLIC;
-- the API creates datasets and runs; the worker runs them
GRANT EXECUTE ON FUNCTION create_backtest_run(bigint, bigint, text, text, text, text) TO edgewise_app;
GRANT EXECUTE ON FUNCTION create_eval_dataset(text, bigint, text, jsonb) TO edgewise_app;
GRANT EXECUTE ON FUNCTION freeze_eval_dataset(bigint, int) TO edgewise_app;
GRANT EXECUTE ON FUNCTION start_backtest_run(bigint) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION acquire_run_lease(bigint, text, interval) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION terminalize_run(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION create_run_explanation_job(bigint, text, text, text, text, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_job_evidence(bigint, bigint, bytea, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION bind_case(bigint, text, text, bigint) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION record_case_result(bigint, text, text, text) TO edgewise_worker;
GRANT EXECUTE ON FUNCTION record_backtest_result(bigint, text, text, numeric, numeric, numeric, text) TO edgewise_worker;
```
