# Developing EDGEWISE

How the code is laid out, where a change goes, and the conventions that will otherwise bite you. For getting it running see the README; for the branch and merge-request cycle see `CONTRIBUTING.md`; for the full design see `EDGEWISE_Build_Plan.md` in this folder.

The build plan is long because it is the reasoning. This page is the map.

---

## What exists today

Phase 1 is a **runnable skeleton**: the process topology, configuration, logging, health and readiness endpoints, the migration toolchain, a published API contract with fixtures, and a frontend that renders from those fixtures. It implements **no use case**. There is no provider adapter, no detection, no explanation pipeline and **no application schema** — the baseline migration deliberately creates nothing, and a test asserts it.

So most work from here is adding a layer rather than changing one.

## The six processes

Each is a separate entrypoint under `src/backend/app/workers/`, run as `python -m app.workers.<name>` from `src/backend`.

| Process | Responsibility |
| --- | --- |
| `api` | Request/response only. **No loops, no polling** |
| `ingest` | Per-provider poll loops; collection-session lifecycle; seal |
| `dispatch` | Outbox → Redis streams, leased so two dispatchers cannot double-publish |
| `detect` | Consumes accepted captures; owns a durable recorded processing order |
| `explain` | Consumes episode-open events; bounded concurrency; budget guard |
| `notify` | Consumes notification jobs; per-recipient retry |

**Ingestion must never run as a FastAPI background task.** It would die with the web process and duplicate with every replica, doubling provider quota consumption and double-counting captures. That is why six entrypoints exist from the first commit rather than being split out later.

In Phase 1 the five non-API workers log `worker.start`, idle, and exit 0 on shutdown.

## Where code goes

```
src/backend/app/
  core/       config, logging, shutdown, timing, privilege — no domain knowledge
  models/     SQLAlchemy models + alembic/versions/
  ingest/     payload_store, capture (bytes-before-commit) now; adapters, normalise, session lifecycle later
  detect/     rule (pure function over arrays), episodes, calibration
  explain/    graph, retrieve, evidence registry, validate, budget
  evaluate/   runner, manifest, metrics, clv
  notify/     fanout, dispatch, dedupe
  outbox/     publish, dispatcher, consume
  api/        routers/, deps (auth), authz
  workers/    one entrypoint per process
```

Two rules worth stating because violating them is easy and expensive:

**`core/` holds nothing domain-specific.** If it needs to know what a discrepancy is, it belongs elsewhere.

**Detection is one pure function over arrays**, applied to a single row live and to a frame in replay, with a shared-fixture test proving both paths agree. Resist writing a second implementation for the batch path — divergence there is unfalsifiable from the outside.

---

## How to extend

### Add an API endpoint

**Contract first.** `docs/api/openapi.yaml` is published so the frontend can be built independently, and it is change-controlled from the moment it lands.

1. Add the path and schemas to `docs/api/openapi.yaml`.
2. Add a fixture per response shape to `docs/api/fixtures/`, **including the unglamorous states** — empty, in-flight, failed, deferred, unresolved, venue unavailable, authorization failure. `scripts/check_contract.py` validates every fixture against its schema and fails if a required state has none.
3. Implement the router under `app/api/routers/`.
4. Tag the tests with the requirement IDs and level (below).

A changed contract is a merge request with a reason, not an edit — someone is building against it.

### Add a migration

```
cd src/backend
python -m alembic revision -m "<what it does>"     # then edit the generated file
python -m alembic upgrade head
python -m alembic downgrade -1                      # prove it reverses
```

Write `downgrade()` properly. `tests/integration/test_migration_baseline_creates_no_tables.py` asserts that **revision `0001_baseline` creates exactly one table, `alembic_version`** — it is pinned to that revision, not to `head`, so your new tables will not break it. When you add real schema, add assertions over **your** revisions in the same style.

**Migration tests never touch your development database.** `tests/support/db.py` creates an `edgewise_test_<suffix>` database per module and `run_alembic` refuses any target without that prefix, so a downgrade cannot reach real data. Use the `database_at("<revision>")` fixture and assert the schema **at your revision**, not at `head`.

**Every relation needs a disposition.** `app/models/integrity.py` lists, per operation (`INSERT`, `UPDATE`, `DELETE`), how each existing relation is guarded, and `tests/meta` fails the build when a table exists without an entry, when an entry's claim is not true of the live schema (a "trigger" with no trigger, a "lock" that does not take `FOR SHARE`, a "privilege" the application role actually holds), when a state is added without rules, or when a lock-guarded path has no race test. Add your relation's dispositions, its row in `APP_PRIVILEGES` (what the application role may do; a new table is unwritable until declared), and tests tagged `@pytest.mark.path("<id>", "rejection" | "race")`. Do not register relations that do not exist yet.

**The application role holds almost nothing.** `edgewise_app` (created `NOLOGIN` by `0005`) has no `TRUNCATE`, no `DELETE`, owns nothing, and cannot disable a trigger; `core/privilege.py` asserts that on the live connection at startup outside development. Giving it a login is a deployment decision, never a value in the repository.

The integrity layer the build plan specifies — trigger-acquired locks, composite foreign keys on generated columns, one-way state transitions, entry preconditions, privilege separation — belongs to G3a and after. Read §§07–11 before writing the first table; the design is load-bearing and was expensive to get right.

### Add a worker

Copy an existing entrypoint. Each one must:

1. Load `Settings`, failing fast on invalid configuration — before binding a port.
2. Configure the logger and emit `{event: "worker.start", component: "<name>"}`.
3. Install the shutdown handler from `core/shutdown.py` — **except `api`, which leaves signals to Uvicorn.** Competing handlers fight it.
4. Emit `worker.stop` and exit 0.

`core/shutdown.py` is platform-conditional on purpose: Windows `SIGTERM` sent via `subprocess` is forced termination, so no Python handler runs. The Linux `SIGTERM` path is the production path under Compose, and `scripts/check --with-linux-shutdown` is how it gets exercised from a Windows host.

### Add a test, and tag it

```python
pytestmark = pytest.mark.req("OPS-01", level="foundation")
```

**`level` is mandatory** and the run fails without it. Two values:

| Level | Means |
| --- | --- |
| `foundation` | The test exercises what the requirement will later be measured on. The requirement is **not** satisfied |
| `covered` | The test establishes the requirement itself |

Then list the requirement in `src/backend/tests/requirements.txt` with the level you are committing to. The generated matrix (`src/backend/build/traceability.md`) **fails the run** when a listed requirement has no test, or when its tests do not claim the declared level.

This exists because a matrix that merely links a requirement to any test is worthless as evidence — tagging a timing test with PERF-08 once made the matrix assert a session-validation requirement that nothing validated. QP M11 is the reason it is enforced mechanically rather than explained in a comment.

A filtered run (`pytest path/to/test.py`, `-k`, `-m`) marks the matrix **PARTIAL** and skips the completeness check, because a subset cannot evidence completeness. Only an unfiltered run is acceptance evidence.

Mark anything needing Postgres or Redis with `@pytest.mark.requires_services`; it is skipped automatically when the service URLs are absent.

### Add a dependency

Add it in the phase that uses it, not before — a dependency's presence should say something true about what the code does. `PyJWT` was removed and `httpx` demoted for exactly this reason (`docs/quality/DECISIONS.md`, D-01).

```
cd src/backend
# edit pyproject.toml, then regenerate the hashed lock
python -m uv pip compile pyproject.toml --generate-hashes --all-extras -o requirements.lock
```

Commit the lock in the same merge request. `scripts/check` installs with `--require-hashes` and fails on a mismatch.

### Add a configuration setting

Add the field to `core/config.py` **and** the key to `src/backend/.env.example`, in the phase that reads it. An unused setting is a claim that something reads it.

**`.env.example` lists every variable the project will require**, grouped by the phase that first reads it — `Settings` is `extra="ignore"`, so an unread key is harmless. Add your new key to the right phase block and to `core/config.py` together. **The credentials are named but must stay empty** until D5's provider-side cap exists; a test asserts no credential-like key in the template carries a value.

---

## Conventions that will bite you

**Use `127.0.0.1`, never `localhost`.** On Windows `localhost` resolves to IPv6 first and stalls before falling back — long enough to blow the `/ready` deadline.

**The gate has two levels, and only one of them is evidence.** `scripts/check --changed`
is the working path: it runs only the blocks your branch touches and skips `npm ci` when
`package-lock.json` has not moved. `scripts/check --with-services --with-linux-shutdown`
is the merge-request evidence. Anything else prints **PASSED WITH CHECKS NOT RUN** with a
list, so a partial run cannot be mistaken for a complete one. If you add a block, give it
a `touches` predicate — the helper returns true when no scope was computed, so a block
added without one errs toward running rather than toward silently skipping.

**The pinned interpreter is enforced.** `scripts/check` stops if `python -V` differs from `.python-version`. Ruff is set to `target-version = "py311"` explicitly, so 3.12-only syntax — PEP 695 generics, `itertools.batched`, `typing.override` — is rejected at lint rather than failing on someone else's machine.

**Import at module level, not inside a request handler.** A first-call import of `psycopg` and `redis` inside the `/ready` deadline made a cold request time out.

**Git Bash rewrites container paths.** `-v "$PWD:/w" -w /w` becomes `W:/`; prefix `MSYS_NO_PATHCONV=1`. Docker Desktop's credential helper is also absent from that shell, so pre-pull images and use `--pull=never`.

**Secrets never reach a log line or a response body.** Redaction lives in `core/logging.py` as a key-fragment deny-list, so call sites do not have to remember. `/ready` is unauthenticated and returns dependency state only — no host, port, connection string or error text.

**Tests cannot reach the network.** An autouse fixture blocks non-loopback `socket.connect`. It is defence in depth, not a proof: a subprocess or a C-level resolver would evade it. The control that matters is that no provider credential exists to spend with.

---

## What to read before which phase

| Working on | Read first |
| --- | --- |
| Schema, triggers, locks | Build Plan §§07–11, and §23 on the three meta-tests |
| A provider adapter | §12, plus §05 on the provider quota constraint (B13) |
| Detection | §13 — especially why the detector owns a recorded processing order |
| The explanation pipeline | §14, and §15 on how unfinished jobs count |
| Metrics or evaluation | §15 and QP M3/M4 — coverage and accuracy are computed independently |
| Anything touching an approved decision | `docs/quality/DECISIONS.md` |
