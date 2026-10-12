"""C-6: production Wave 2 code never fabricates explanation-job states."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"


def test_production_code_only_exposes_not_requested_without_job_storage():
    sources = [path for path in APP.rglob("*.py") if "__pycache__" not in path.parts]
    forbidden = re.compile(
        r"explanation_state\s*[:=][^\n]*(?:queued|running|done|failed|deferred)"
        r"|(?:INSERT\s+INTO|CREATE\s+TABLE)\s+explanation_jobs",
        re.IGNORECASE,
    )
    violations = []
    for path in sources:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if forbidden.search(line):
                violations.append(f"{path.relative_to(APP)}:{number}: {line.strip()}")
    assert not violations, "fabricated explanation state/job path:\n" + "\n".join(violations)
