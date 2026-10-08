import pytest

"""CI has no configured paid or provider credential.

A statement about configuration, not a proof that no test can spend money.
"""

import os
import re
from pathlib import Path

CREDENTIAL = re.compile(
    r"(ANTHROPIC|OPENAI|LLM|EMAIL|SMTP|SENDGRID|RESEND|CLERK|ODDS|KALSHI|POLYMARKET|BETFAIR)"
    r".*(KEY|TOKEN|SECRET|PASSWORD)",
    re.IGNORECASE,
)


pytestmark = pytest.mark.req("SEC-07", level="foundation")


def test_environment_defines_no_provider_credential():
    offenders = [k for k, v in os.environ.items() if CREDENTIAL.search(k) and v]
    assert not offenders, f"credential-like variables are set: {offenders}"


def test_env_example_has_no_credential_slots():
    example = Path(__file__).resolve().parents[2] / ".env.example"
    if example.exists():
        lines = example.read_text().splitlines()
        keys = [
            ln.split("=", 1)[0] for ln in lines if "=" in ln and not ln.lstrip().startswith("#")
        ]
        assert not [k for k in keys if CREDENTIAL.search(k)]
