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

**Decided.** The project has no registered GitLab runner. Rather than block, `scripts/check` is the gate and `scripts/hooks/pre-push` invokes it; `.gitlab-ci.yml` waits for a runner.

**Why, and what it is not.** Deployment automation was never in scope. What the project needs is the integrity suite running without someone remembering to run it — the meta-tests exist to fail when a relation is added unguarded, and a test nobody runs cannot do that.

**Consequence accepted.** A local run proves the author's machine passed, **not that a clean checkout does**: an uncommitted file or a stale virtualenv can hide a broken branch. `AGENTS.md` step 5 is amended to accept attached `scripts/check` output, labelled as a local run on a named machine and **never described as a pipeline**. Registering a project runner with the `docker` executor remains worth doing; it also needs to pull public images over the internal network.

**Open.** Carried in Kelvin's Lab 3 Risk Management Plan and the Lab 4 Configuration Management Plan.

---

## Dependency and configuration scope

### D-01 `PyJWT` removed; `httpx` is a dev dependency

**Decided.** The manifest inherited from `origin/backend` is **filtered**, not adopted. `PyJWT[crypto]` is removed; `httpx` moves to the dev extra.

**Why.** Authentication is a later phase and nothing in the bootstrap verifies a token, so `PyJWT` was present only because a stale branch carried it. Nothing makes an outbound call yet either, so `httpx` is there for Starlette's test client alone; it returns to runtime with the first provider adapter. A dependency's presence should say something true about what the code does.

### D-02 No credential slots in `.env.example`

**Decided.** `AUTH_MODE`, `CLERK_*`, `PRIVILEGED_USER_IDS`, `DEMO_FEEDS`, `FEED_CONFIG_PATH`, `POLL_SECONDS`, `LLM_*` and `EMAIL_*` are removed from the template, each returning with the phase that reads it. The eventual surface stays documented in Build Plan §06.

**Why.** Partly that an unused setting claims something reads it — but decisively, **an empty credential slot is an invitation to fill it**. No code path can reach a model or an email provider yet, **D5 has not settled spend caps** and `BUDGET_CENTS_TOTAL` does not exist, so a real key in a real `.env` across six machines would sit outside every control the project relies on. Gitignoring `.env` prevents a repository leak, not uncapped spend.

### D-03 Traceability records a level, not just a link

**Decided.** `@pytest.mark.req` requires `level="foundation"` or `level="covered"`, `tests/requirements.txt` declares the level each requirement is held to, and the generated matrix fails when a declared level is not evidenced.

**Why.** The bootstrap phase implements no use case; it builds foundations. A matrix that simply linked `PERF-08` ("session validation overhead per page load") to a timing-decorator test reported a requirement as satisfied when nothing validates a session. **QP M11 exists to make the matrix trustworthy**, so the distinction is enforced mechanically rather than explained in a comment. Every current entry is `foundation`.

---

## Toolchain notes

**`jsdom` pinned to 29.1.1.** 30.1.2 requires Node `^22.22.2`; the development Node is 22.14.0, which produced `EBADENGINE`. 29.1.1 accepts `^22.13.0`. Running a dependency outside its supported engine range is how unexplained failures start several phases later.

**Compose password defaults.** `POSTGRES_PASSWORD` uses `${POSTGRES_PASSWORD:-edgewise_local_dev}` rather than the `:?` form, which aborted `docker compose down` as well as `up`. The container binds to loopback and `.env` supplies a real value where one is wanted.

**Windows: use `127.0.0.1`, not `localhost`.** `localhost` resolves to IPv6 first and stalls before falling back. The README says so.
