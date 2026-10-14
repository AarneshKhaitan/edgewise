# EDGEWISE

Multi-Agent Market Mispricing Detection & Analytics Engine — SC3040 Advanced Software Engineering, AY2026/27 Semester 1.

EDGEWISE ingests live odds/prices from multiple public markets, detects statistically significant cross-venue discrepancies, and uses a multi-agent pipeline to produce an evidence-backed explanation for each one. It is a research and analytics tool only: it does not place trades or give personalised betting recommendations.

## Team

| Name | Role |
| --- | --- |
| Aditi Vasudevan | Project Manager |
| Goh Jie Rong, Sean | QA Manager / QA Engineer |
| Khaitan Aarnesh | Lead Developer |
| Ang Jun Hoa | Back-end Developer |
| Bernard Iskandar | Front-end Developer |
| Kelvin Lek Teng Chee | Release Engineer / Manager |

## Where to start

- **Running it** — *Getting started*, below.
- **Changing it** — [`docs/design/DEVELOPING.md`](docs/design/DEVELOPING.md): how the code is laid out, where a change goes, how to add an endpoint, a migration, a worker, a test or a dependency, and the conventions that will otherwise bite you.
- **Submitting it** — [`CONTRIBUTING.md`](CONTRIBUTING.md): the branch, commit, review and approval cycle, which is graded.
- **Why it is built this way** — [`docs/design/EDGEWISE_Build_Plan.md`](docs/design/EDGEWISE_Build_Plan.md), and [`docs/quality/DECISIONS.md`](docs/quality/DECISIONS.md) for approved decisions.

## Repository structure

```
.
├── README.md
├── docs/
│   ├── lab1/        Lab 1 deliverables: proposal, use case model, minutes, backlog
│   ├── lab2/        Lab 2 deliverables: SRS, Quality Plan, minutes, backlog
│   ├── lab3/        Lab 3 deliverables: Project Plan, Risk Management Plan, minutes, backlog
│   ├── lab4/        Lab 4 deliverables: Configuration Management, Change Management and Release Plans, minutes, backlog
│   ├── lab5/        Lab 5 deliverables: Test Plan, test cases, coverage report, minutes, final backlog
│   ├── quality/     Review minutes, decision log, defect and risk records
│   ├── design/      Architecture and data design
│   ├── testing/     Traceability matrix, test and CI reports
│   └── releases/    Release notes, release manifests, deploy/rollback/restore runbook
├── src/
│   ├── backend/     Python: ingestion, detection, explanation pipeline, APIs
│   └── frontend/    React dashboard
└── tests/           Tests that span more than one component
```

### Where files go

- A document submitted for a lab goes in that lab's folder (`docs/labN/`). Each lab folder holds that lab's meeting minutes and backlog snapshot.
- Working records that are updated throughout the semester go in `docs/quality/`, `docs/design/`, `docs/testing/` or `docs/releases/`, as set out in section 4.2 of the Quality Plan.
- Code goes under `src/`. Nothing is committed to the repository root except `README.md` and repository configuration files.

### File naming

Documents are named `EDGEWISE_<Document>_v<version>.<ext>`, for example `EDGEWISE_SRS_v1.8.docx`. Per-lab records are named `EDGEWISE_Lab<N>_<Document>.<ext>`. File names do not include author names or spaces.

### What must never be committed

- `graphify-out/` and any other Graphify-generated file. It holds full copies of submitted documents and is ignored in `.gitignore`; do not force-add it.
- Secrets: `.env` files, API keys, tokens and credentials. Only `.env.example`, with empty credential values, is committed.
- Provider data obtained under paid or restricted terms.
- Build and environment output: `.venv/`, `node_modules/`, `dist/` and `__pycache__/`.

Stage specific paths with `git add <path>`; do not use `git add -A` or `git add .`.

## Local checks (interim, not CI)

The project has no registered CI runner yet, so the gate is a committed script whose output is attached to every merge request. Run it from the repository root in Git Bash (Windows) or any POSIX shell:

```
scripts/bootstrap          # once per clone (installs no push hook)
scripts/check --changed    # fast path, while working
scripts/check              # every block that needs no Docker
scripts/check --with-services --with-linux-shutdown   # full merge-request evidence
```

**Two levels, because the full gate is minutes and most pushes do not need it.**

`--changed` runs only the blocks the branch touches, and the frontend reinstalls
dependencies only when `package-lock.json` has moved. On this machine `npm ci` was
105 s of the gate and pure waste when the lock had not changed; a docs-only push now
runs in seconds. Use it while working.

**Nothing runs the checks automatically.** There is no CI runner, and no push hook:
running the gate on every push cost more time than it was worth. So the checks are run
**deliberately**, and the control that remains is the merge request — a reviewer should
refuse one that does not carry the full evidence. If you want the hook for your own
clone, `scripts/bootstrap --with-hook` installs it; it is local configuration and
affects nobody else.

The full invocation is what a merge request needs, and only it may be described as all
checks having run. Any other invocation prints **PASSED WITH CHECKS NOT RUN** and lists
what it skipped. Run the full one before requesting review, and after any backend or
Compose change.

`--with-linux-shutdown` needs the image pulled first (`docker pull python:3.11-slim`): Docker Desktop's credential helper is not on PATH under Git Bash, so the script uses `--pull=never`.

`scripts/check` installs only from `src/backend/requirements.lock` (it fails on a hash mismatch), asserts that no provider credential is set in your shell, and writes the generated requirements traceability matrix to `src/backend/build/traceability.md`. **Nothing runs it on push.** A pre-push hook is optional and installed only through `scripts/bootstrap --with-hook`, which configures `core.hooksPath` for your clone alone; plain `scripts/bootstrap` leaves it off and clears one an earlier run installed.

A local run proves that *your machine* passed. It is not a pipeline and must not be described as one. When a runner exists, CI will invoke the same script.

The Python toolchain is pinned in `.python-version`; `scripts/check` stops if your `python` differs.

## Getting started

Requires Python 3.11.0 (see `.python-version`), Docker with Compose, Git Bash on Windows (or any POSIX shell) and Node 22 for the frontend. GNU `make` is optional; every step below is an explicit command.

```
# 1. One-time setup (installs no push hook; run the checks deliberately)
scripts/bootstrap

# 2. Configure: copy the template and fill in the two service URLs and a Postgres password
cp src/backend/.env.example src/backend/.env
#    POSTGRES_PASSWORD=<any local password>
#    EDGEWISE_DATABASE_URL=postgresql://postgres:<that password>@127.0.0.1:5432/postgres
#    EDGEWISE_REDIS_URL=redis://127.0.0.1:6379/0
#    Use 127.0.0.1, not localhost: on Windows localhost tries IPv6 first and stalls.

# 3. Start Postgres 16 and Redis 7 (POSTGRES_PASSWORD must be in your shell or a root .env)
export POSTGRES_PASSWORD=<that password>
docker compose up -d --wait

# 4. Create the virtual environment from the committed lock
python -m pip install uv
cd src/backend
python -m uv venv .venv
python -m uv pip install --python .venv/bin/python --require-hashes -r requirements.lock   # Windows: .venv/Scripts/python.exe

# 5. Migrate (the baseline creates no application table) and run the API
python -m alembic upgrade head
python -m app.workers.api          # http://127.0.0.1:8000/health and /ready

# 6. Run every check, with the services, from the repository root
cd ../.. && scripts/check --with-services
```

### Running the frontend against the API

Two processes, in two shells. The dashboard needs the API running.

```
# shell 1 -- the API, from src/backend
python -m app.workers.api                      # http://127.0.0.1:8000

# shell 2 -- the dashboard, from src/frontend
npm install                                    # once per clone
npm run dev                                    # http://127.0.0.1:5173
```

**The dev server proxies `/api`, `/health` and `/ready` to `127.0.0.1:8000`** (`vite.config.ts`),
so the browser makes same-origin requests and **CORS is not involved**. That is deliberate: the
client used to call `http://127.0.0.1:8000` directly, which is a different origin from the dev
server, and `EDGEWISE_CORS_ORIGINS` is empty in `.env.example` — so a fresh clone could not call
the API at all, from any browser. Proxying removes the failure rather than documenting around it.

**Without the API: `npm run dev:fixtures`.** One process, no Python, no database. The dev server
answers `/api`, `/health` and `/ready` itself from `docs/api/fixtures` (`dev/fixtureApi.ts`), using the
same relative requests, and the page shows the demonstration-data banner. A **Fixture scenarios**
panel (bottom right, development only) switches what it answers, so every documented state can be put
on screen on purpose: each explanation state, `unresolved`, an empty feed, `401`/`403`/`501`/`503`,
a rejected cursor, a refresh that fails with data on screen, an unreachable API, a slow response.
It never runs in a build or in the tests, and it is not evidence that the real API works: the
two-process path above is.

Set `EDGEWISE_CORS_ORIGINS` only for a **split-origin deployment**, where the dashboard is served
from somewhere other than the API. `VITE_API_URL` overrides the client's base for that case.

The five other processes run as `python -m app.workers.<ingest|dispatch|detect|explain|notify>` from `src/backend`. Dispatch, explain, and notify remain idle. Ingest and detect default to disabled/idle; in development they also support a one-shot synthetic fixture path (`EDGEWISE_INGEST_MODE=synthetic` with a retained-response plan, then `EDGEWISE_DETECT_MODE=synthetic` with the derivation id emitted by ingest). This path makes no network calls and writes only synthetic payloads. `EDGEWISE_DETECT_MODE=live` is a separate explicit development-only entrypoint, requires a live derivation ID, detector scope, numeric threshold and a non-empty threshold reference marked provisional, and invokes the same transactional `consume_batch` implementation. The database derivation mode is checked before a detector scope can be created. Live detection remains disabled by default; this wiring does not approve G2/B2 or a threshold policy.

Live raw capture is an explicit development-only mode (`EDGEWISE_INGEST_MODE=live`) for one existing configured session. It requires `EDGEWISE_DATABASE_URL`, `EDGEWISE_BLOB_URI`, `EDGEWISE_FEED_CONFIG_PATH`, an explicit `live_enabled: true` feed file with session ID, nonblank G1/B1/B11/B13 references, positive per-provider cadence/backoff, and a session attempt ceiling. The configured session must already be `planned`; the worker never creates/restarts sessions. Provider loops run independently, retry within the configured cap, retain safe response metadata and exact HTTP bodies in the local content-addressed store, then drain and seal. Live raw capture does not derive or detect; those remain disabled pending G2/B2 policy and mapping approval. A reference string in local config is not itself gate approval.

For local setup, copy `src/backend/.env.example` to the ignored `src/backend/.env`, provide local database/blob settings, and set The Odds API key only as `EDGEWISE_ODDS_API_KEY`. Do not put a key on a command line or in feed configuration. The manual G1 measurement is isolated from workers and requires both explicit switches and a ceiling no greater than six. Choose a fresh UTC-timestamped report filename on each invocation; an existing destination is refused. Reports contain redacted endpoints and safe error categories only, never exception text or credentials. A three-attempt smoke ceiling reserves one read for each provider; larger ceilings may use remaining attempts for public order-book reads:

Before any G1 attempt, the Windows connectivity comparison can be run without loading provider credentials. It checks public Polymarket/Kalshi endpoints and a neutral HTTPS control with `curl.exe`, `Test-NetConnection`, and the project `httpx` transport using environment discovery on/off (the off comparison is skipped if environment, WinHTTP, or Windows Internet Settings indicate a proxy/PAC/auto-detection configuration, to avoid bypassing it). It writes only host, tool, timestamp, response status, exception class names, numeric OS error fields and TLS verification state:

```powershell
cd src/backend
.venv\Scripts\python.exe -m app.workers.connectivity_diagnostic --execute --report ..\..\docs\testing\connectivity-20261011T120000Z.json
```

Choose a fresh timestamped report name. The diagnostic command is manual-only and is never invoked by tests, CI, imports or worker startup. Do not run the G1 probe unless the public provider connectivity comparison succeeds.

```powershell
cd src/backend
.venv\Scripts\python.exe -m app.workers.ingest --g1-probe --execute --max-attempts 3 --sport soccer_epl --report ../../docs/testing/g1-probe-report-20261011T073140Z.json
```

With a ceiling of three, the command makes at most three GET requests: Polymarket public discovery, Kalshi public discovery, and one Odds API current-odds request for one sport, one `us` region and `h2h`. A larger ceiling may add public book reads. It writes a redacted metadata report only (no response body or key-bearing URL). Safe transport categories distinguish DNS/TLS/proxy/connect/read-timeout failures, HTTP status classes including 429, and malformed responses. `--g1-probe` without `--execute` refuses without contacting a provider. The report shows candidate strings, not comparable mappings or gate approval. Tests, CI, imports, API startup, health checks and ordinary worker startup do not invoke it.

For a separate targeted Polymarket/Kalshi candidate discovery after public connectivity is confirmed, use a fresh report path and a small candidate count. It makes at most two discovery reads plus one order-book read per selected candidate on each venue; it does not call The Odds API. The earlier one-request Odds API observation remains a separate candidate only and does not establish settlement comparability:

```powershell
cd src/backend
.venv\Scripts\python.exe -m app.workers.ingest --g1-discovery --execute --max-attempts 6 --candidates 2 --report ../../docs/testing/g1-candidate-overlap-20261011T120000Z.json
```

The report contains allow-listed identifiers and metadata, sampled book availability, and exact-title or lexical-overlap suggestions for human review. It never creates a mapping. A single discovery run does not establish update cadence or policy timing values.

For a named event on both venues (no searching or title matching), targeted discovery reads one Kalshi event with its nested markets, one Polymarket event, and at most five order books per venue (hard ceiling 12). Kalshi multivariate products are refused. Rate brackets are extracted by fixed wording rules and every cross-venue pair is reported as exact, possible or rejected for settlement review; no mapping is created:

```powershell
cd src/backend
.venv\Scripts\python.exe -m app.workers.ingest --g1-targeted --execute --kalshi-event KXFEDDECISION-26OCT --polymarket-event-id 606422 --max-attempts 12 --books 5 --report ../../docs/testing/g1-targeted-fomc-20261011T120000Z.json
```

The API is **fail-closed**: every `/api/*` route answers `501 not_implemented` until an authentication verifier is configured (Clerk, Phase 10). To work against the fixture-backed routes locally, set `EDGEWISE_AUTH_MODE=disabled` in your `.env`; startup refuses it unless `EDGEWISE_ENVIRONMENT=development`. `EDGEWISE_DEV_IDENTITY` (`analyst`, `privileged` or `pending`) chooses who the development session is, so the frontend can be exercised in each state.

`/ready` reports Postgres as required and Redis as optional: with Redis stopped it answers `degraded` (200); with Postgres stopped it answers `unavailable` (503). `/health` never touches a dependency.

Only `.env.example` is committed. It lists the variables the code reads from `.env`, prefilled for the local demo; settings for later phases are in the Build Plan, section 06, and join the template when the code that reads them lands. The worker switches (`EDGEWISE_EXPLAIN_MODE`, the call cap, live capture and the rest) are read from the PowerShell window only and are listed there as comments. The Groq and Odds API credentials are named but **stay empty** in the template; a test asserts the committed template carries no credential value.
