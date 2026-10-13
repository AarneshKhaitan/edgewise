"""The live runbook in WAVE-04-DEMO-SCRIPT.md stays safe to follow (revision 2.13, owner's decisions).

PowerShell only, one command per line; no Unix inline environment syntax; no placeholders; no
hard-coded container; the fixed limits of the approved run (one worker, two calls, threshold 0.05,
personal network, labelled replay fallback) are all stated, and nothing lowers the threshold.
No services; this reads the tracked document.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.req("RES-01", level="foundation")

SCRIPT = Path(__file__).resolve().parents[4] / "docs" / "testing" / "WAVE-04-DEMO-SCRIPT.md"
FENCE = re.compile(r"```powershell\n(.*?)```", re.DOTALL)


def _text() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def _live(text: str) -> str:
    return text[text.index("## Live demonstration") : text.index("## Dry runs")]


def _commands(text: str) -> list[str]:
    return [line for block in FENCE.findall(text) for line in block.splitlines() if line.strip()]


def test_every_command_is_powershell_one_per_line():
    commands = _commands(_text())
    assert len(commands) >= 20
    inline_env = re.compile(r"^\s*[A-Z][A-Z0-9_]*=\S+\s+\S")  # NAME=value command
    assert [c for c in commands if inline_env.search(c)] == []
    assert [c for c in commands if re.search(r";|&&|\|\|", c)] == []  # no chaining
    assert [c for c in commands if "export " in c or c.lstrip().startswith("cd ")] == []
    for line in commands:
        if "env:" in line and not line.startswith("Remove-Item"):
            assert re.fullmatch(r'\$env:[A-Z_]+ = "[^"]*"', line), line


def test_no_placeholder_container_or_credential_in_the_runbook():
    text = _text()
    commands = "\n".join(_commands(text))
    assert not re.search(r"<[^>]+>", commands)  # no <demo database name>-style placeholder
    assert "edgewise-postgres-1" not in text and "docker exec" not in text
    assert "GROQ_API_KEY" not in commands and "postgresql://" not in commands


def test_the_approved_limits_are_set_and_cleared():
    live = _live(_text())
    commands = _commands(live)
    assert '$env:EDGEWISE_EXPLAIN_MAX_CALLS = "2"' in commands
    assert '$env:EDGEWISE_LLM_MAX_CONCURRENCY = "1"' in commands
    assert commands.count("& $py -m app.workers.explain") == 1  # exactly one worker
    for name in re.findall(r"\$env:([A-Z_]+) = ", "\n".join(commands)):
        assert f"Remove-Item Env:{name}" in commands, f"{name} is never cleared"
    assert "personal network" in live and "0.05" in live and "never lowered" in live
    assert "no automatic retry can make a third Groq request" in live
    assert "figures only" in live


def test_nothing_lowers_or_overrides_the_threshold():
    commands = "\n".join(_commands(_text()))
    assert "EDGEWISE_DETECT_THRESHOLD" not in commands
    assert "--policy ..\\..\\config\\wave2\\live-policy-v1.json" in commands


def test_the_preflight_runs_first_and_the_replay_fallback_is_labelled():
    live = _live(_text())
    commands = _commands(live)
    first_public = next(i for i, c in enumerate(commands) if "--execute" in c)
    assert any("app.explain.live_preflight" in c for c in commands[:first_public])
    assert "Stop on any FAIL" in live
    assert "replay/fixture data, not a live result" in live
    assert "Demonstration data" in live
