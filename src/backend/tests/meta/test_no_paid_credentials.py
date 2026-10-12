import pytest

"""CI has no configured paid or provider credential.

A statement about configuration, not a proof that no test can spend money.
"""

import os
import re
from pathlib import Path

CREDENTIAL = re.compile(
    r"(ANTHROPIC|OPENAI|GROQ|LLM|EMAIL|SMTP|SENDGRID|RESEND|CLERK|ODDS|KALSHI|POLYMARKET|BETFAIR)"
    r".*(KEY|TOKEN|SECRET|PASSWORD)(_|$)",  # TOKEN, not the TOKENS of a size setting
    re.IGNORECASE,
)


pytestmark = pytest.mark.req("SEC-07", level="foundation")


def test_environment_defines_no_provider_credential():
    offenders = [k for k, v in os.environ.items() if CREDENTIAL.search(k) and v]
    assert not offenders, f"credential-like variables are set: {offenders}"


def test_env_example_credentials_are_named_but_empty():
    """The template documents every variable, including the credentials, but commits none.

    An earlier version asserted credential keys were absent altogether. That made the
    template look incomplete, and it policed the wrong thing: a named empty slot is
    documentation, whereas a committed value is the incident. Emptiness is the property
    worth enforcing, and it now covers the whole file rather than only the keys that
    happened to be listed.
    """
    example = Path(__file__).resolve().parents[2] / ".env.example"
    if not example.exists():
        return
    filled = []
    for ln in example.read_text().splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        key, _, value = ln.partition("=")
        if CREDENTIAL.search(key) and value.strip():
            filled.append(key)
    assert not filled, (
        f"committed credential value(s) in .env.example: {filled}. "
        "The template names credentials so the surface is complete; it never carries one."
    )
