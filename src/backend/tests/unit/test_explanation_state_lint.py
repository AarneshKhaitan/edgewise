"""C-6, revised under B19 (WAVE-04-ACCEPTANCE §8): production code never fabricates an explanation.

Wave 2 forbade every state but `not_requested` because no job storage existed. B19 re-expands the
states, so the rule becomes what it always protected: a state is READ from `explanation_jobs`, never
written into a response as a literal, and only the migration's definer procedures write jobs.
"""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
MIGRATIONS = APP / "models" / "alembic" / "versions"


def _lines(pattern: re.Pattern[str], *, outside: Path | None = None) -> list[str]:
    found = []
    for path in APP.rglob("*.py"):
        if "__pycache__" in path.parts or (outside and outside in path.parents):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                found.append(f"{path.relative_to(APP)}:{number}: {line.strip()}")
    return found


def test_no_response_hard_codes_an_explanation_state_other_than_not_requested():
    literal = re.compile(
        r"""["']explanation_state["']\s*:\s*["'](?:queued|running|done|failed|deferred)["']"""
    )
    violations = _lines(literal)
    assert not violations, "a fabricated explanation state:\n" + "\n".join(violations)


def test_only_the_migration_writes_explanation_jobs():
    writes = re.compile(
        r"(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+explanation_jobs\b", re.IGNORECASE
    )
    violations = _lines(writes, outside=MIGRATIONS)
    assert not violations, "a job write outside the definer procedures:\n" + "\n".join(violations)
