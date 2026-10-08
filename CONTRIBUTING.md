# Contributing to EDGEWISE

The submitted **UCM v1.8**, **SRS v1.8**, **Quality Plan v0.10** and the baselined **Build Plan** (`docs/design/EDGEWISE_Build_Plan.md`) govern implementation. A proposed change to any of them is not approved until it is recorded in `docs/quality/DECISIONS.md` and baselined.

**The branch, commit, review and approval sequence is graded.** Keep it visible. New here? Read `docs/design/DEVELOPING.md` for how the code is laid out and how to extend it.

## The cycle

1. **Branch** from the latest `origin/main`, short-lived, named `<type>/<scope>` — `feat/`, `fix/`, `chore/`, `ci/`, `docs/`. Never commit or push to `main`. If your work depends on an unmerged branch, say so in the merge request.
2. **Commit** coherent, reviewable steps with descriptive messages. Stage specific paths — `git add <path>`, never `git add -A` or `git add .`. Run the checks before pushing; the `pre-push` hook runs the fast level for you.

| Level | Command | When |
| --- | --- | --- |
| **Fast** | `scripts/check --changed` | Every push. The hook. Only the blocks your branch touches |
| **Full** | `scripts/check --with-services --with-linux-shutdown` | Before requesting review, and after any backend or Compose change |

Only the full invocation may be described as all checks having run; anything else says
**PASSED WITH CHECKS NOT RUN** and lists what it skipped. `git push --no-verify` skips
the hook: acceptable in a documented emergency, and then run the fast level by hand
before opening the merge request.
3. **Open a merge request** targeting `main`. See the checklist below. Use draft status while it is unfinished.
4. **Get a substantive peer review**, and the release manager's approval. Keep comments, revisions, follow-up commits and check results in the merge request; resolve blocking threads and rerun affected checks. **Do not self-approve**, and do not merge around a failing check — the review trail is the evidence, so an unreviewed merge costs marks even when the code is right.
5. **Merge** only after the required reviews, the release manager's approval and passing checks: the CI pipeline where a runner is available, otherwise `scripts/check` output attached to the merge request and identified as a local run on a named machine. **A local run is never described as a pipeline.** Do not force-push away reviewed history or squash unrelated work into one merge request. If GitLab cannot enforce an approval setting, record the manual approval in the merge request before merging.
6. **After merge**, update local `main` with `git pull --ff-only origin main` before branching again.

## Merge request checklist

- Linked backlog item.
- **Requirement and use-case IDs** the change evidences, and at what level — see the traceability section of `docs/design/DEVELOPING.md`.
- The approved gate or decision it sits under.
- Acceptance evidence: `scripts/check` output, labelled as a local run on a named machine, or the pipeline result.
- Migration and rollback impact, including whether a migration is reversible.
- For a stacked branch, a **commit → scope map** so the prerequisite order is auditable.

## What must never be committed

- `graphify-out/` or any Graphify-generated file. It holds full copies of submitted documents; it is in `.gitignore` and must never be force-added.
- Secrets: `.env` files, API keys, tokens, credentials. Only `.env.example`, with empty values, is committed.
- Provider data obtained under paid or restricted terms.
- Build and environment output: `.venv/`, `node_modules/`, `dist/`, `__pycache__/`, `src/backend/build/`.
- Phase plans (`docs/design/phases/`). They are working documents; the decisions they produce belong in `docs/quality/DECISIONS.md`.

## Commit messages

Subject in the imperative, no trailing period, under about 72 characters. Body explains **why**, and names the requirement or decision when there is one. Wrap at 80.

**Never mention or credit a coding assistant, AI tool or agent** in a subject, body or trailer, including `Co-authored-by`. Review the final commit text before pushing.

## Gate order

Changes land in the order the Build Plan sets out, and a gate is not claimed without its acceptance evidence:

**G3a** raw-capture foundation → **G1b-syn** synthetic fixtures → **G1b-real** (only after G1 access and terms, and baselined B11) → **G2** approval before mapping, normalisation and detection → **G4** vertical slice → **G5b** → **G6** → **PERF-06** acceptance.

**Live-provider and paid-model calls stay out of the checks**, always. `scripts/check` asserts no provider credential is set in your shell, and the test suite blocks non-loopback connections. Neither is a guarantee on its own; the real control is that no credential exists to spend with.
