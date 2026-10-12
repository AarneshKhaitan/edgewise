"""The explanation boundary without services: schema, validator, packet, settings, client, lints.

WAVE-04-ACCEPTANCE §3.1a, §4.5a, §4.6; criteria A-9, A-19, A-20, A-21, B10-2. No network, no
credential: the settings tests pass a fake key value as a constructor argument, never via the
environment, and the real client is shown to refuse construction here.
"""

from __future__ import annotations

import ast
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.config import Settings
from app.explain import canonical
from app.explain.client import GroqClient, ProviderDisabled
from app.explain.schema import ATTRIBUTION_SCHEMA, CLASSIFICATIONS, response_format
from app.explain.validator import Rejected, parse_envelope, validate
from tests.support.explain_fakes import attribution, completion

pytestmark = pytest.mark.req("VAL-03", "VAL-05", "FR-16", level="foundation")

BACKEND = Path(__file__).resolve().parents[2]
CUTOFF = datetime(2026, 10, 9, 12, tzinfo=UTC)
SNAPSHOT = {1: datetime(2026, 10, 9, 10, tzinfo=UTC), 2: datetime(2026, 10, 9, 11, tzinfo=UTC)}


def _content(payload) -> str:
    return json.dumps(payload)


# --- A-19: strict schema, and validation that does not trust it ----------------------------------------


def test_the_schema_is_strict_closed_and_fully_required():
    def walk(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for child in node["properties"].values():
                walk(child)
        if node.get("type") == "array":
            walk(node["items"])

    walk(ATTRIBUTION_SCHEMA)
    assert response_format()["json_schema"]["strict"] is True
    assert ATTRIBUTION_SCHEMA["properties"]["confidence"]["type"] == ["number", "null"]
    assert tuple(ATTRIBUTION_SCHEMA["properties"]["classification"]["enum"]) == CLASSIFICATIONS


def test_a_schema_valid_supported_answer_citing_the_snapshot_is_accepted():
    result = validate(_content(attribution([1, 2])), snapshot=SNAPSHOT, cutoff=CUTOFF)
    assert result.classification == "information_driven"
    assert result.confidence == Decimal("0.8000")
    assert [c[0] for c in result.citations] == [1, 2]


@pytest.mark.parametrize(
    ("payload", "outcome", "why"),
    [
        (attribution([3]), "citation_invalid", "not in the bound snapshot"),
        (attribution([1, 1]), "citation_invalid", "cited twice"),
        (attribution([]), "citation_invalid", "minimum evidence"),
        ({**attribution([1]), "classification": "vibes"}, "schema_violation", "vibes"),
        ({**attribution([1]), "extra": 1}, "schema_violation", "Additional properties"),
        (
            {**attribution([], classification="unresolved"), "confidence": 0.4},
            "schema_violation",
            "no confidence",
        ),
        ({**attribution([1]), "confidence": 1.5}, "schema_violation", "in \\[0, 1\\]"),
        ({**attribution([1]), "confidence": None}, "schema_violation", "confidence"),
    ],
)
def test_each_validator_check_refuses_a_schema_shaped_payload(payload, outcome, why):
    with pytest.raises(Rejected, match=why) as caught:
        validate(_content(payload), snapshot=SNAPSHOT, cutoff=CUTOFF)
    assert caught.value.outcome == outcome


def test_a_citation_available_after_the_cutoff_is_refused():
    late = {**SNAPSHOT, 2: datetime(2026, 10, 9, 13, tzinfo=UTC)}
    with pytest.raises(Rejected, match="post-dates the cutoff") as caught:
        validate(_content(attribution([2])), snapshot=late, cutoff=CUTOFF)
    assert caught.value.outcome == "citation_invalid"


def test_malformed_output_is_invalid_output_and_usage_is_read_as_billed():
    with pytest.raises(Rejected) as caught:
        parse_envelope(b"<html>bad gateway</html>")
    assert caught.value.outcome == "invalid_output"
    with pytest.raises(Rejected) as caught:
        validate("{not json", snapshot=SNAPSHOT, cutoff=CUTOFF)
    assert caught.value.outcome == "invalid_output"
    content, usage = parse_envelope(completion(attribution([1])))
    assert json.loads(content)["citations"][0]["evidence_id"] == 1
    assert (usage.input_tokens, usage.output_tokens, usage.reasoning_tokens) == (1800, 900, 600)
    assert parse_envelope(completion(attribution([1]), usage=False))[1] is None


# --- the canonical packet (A-20) ---------------------------------------------------------------------------


def _items(order):
    return [canonical.PromptItem(i, "src", f"ref-{i}", None, CUTOFF, f"text {i}") for i in order]


def test_the_packet_is_deterministic_and_requests_no_tools():
    a = canonical.build_request(
        model="m", max_tokens=4096, cutoff=CUTOFF, discrepancy={"e": 1}, items=_items([2, 1])
    )
    b = canonical.build_request(
        model="m", max_tokens=4096, cutoff=CUTOFF, discrepancy={"e": 1}, items=_items([1, 2])
    )
    assert a == b
    body = json.loads(a)
    assert set(body) == {
        "model",
        "messages",
        "response_format",
        "max_completion_tokens",
        "temperature",
    }
    assert body["response_format"]["json_schema"]["strict"] is True


def test_the_upper_bound_tokenizer_never_undercounts():
    packet = "évidence — ünïcode".encode()
    assert canonical.count_tokens(packet, canonical.UPPER_BOUND_TOKENIZER) == len(packet)
    assert canonical.count_tokens(packet, canonical.UPPER_BOUND_TOKENIZER) >= len(packet.decode())
    with pytest.raises(ValueError, match="unknown tokenizer"):
        canonical.count_tokens(packet, "mystery")


def test_a20_no_code_path_sends_tools_or_provider_hosted_agents():
    banned = re.compile(
        r"""["'](tools|tool_choice|compound|web_search|code_interpreter|browser)["']"""
    )
    offenders = [
        str(path.relative_to(BACKEND))
        for path in (BACKEND / "app").rglob("*.py")
        if banned.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


# --- A-9: disabled by default, and enabling needs every input -----------------------------------------


def test_a9_the_model_path_is_disabled_by_default():
    assert Settings(_env_file=None).llm_enabled is False


def test_a9_enabling_without_cap_price_tokenizer_and_key_is_refused():
    with pytest.raises(ValueError, match="missing: EDGEWISE_BUDGET_CENTS_TOTAL"):
        Settings(_env_file=None, llm_enabled=True)
    complete = Settings(
        _env_file=None,
        llm_enabled=True,
        budget_cents_total=1000,
        llm_price_ref="groq-p",
        llm_tokenizer_ref=canonical.UPPER_BOUND_TOKENIZER,
        GROQ_API_KEY="not-a-real-key",
    )
    assert complete.llm_enabled and "not-a-real-key" not in repr(complete)


# --- A-21: the real client cannot exist under test ---------------------------------------------------------


def test_a21_the_real_client_refuses_construction_under_test():
    enabled = Settings(
        _env_file=None,
        llm_enabled=True,
        budget_cents_total=1000,
        llm_price_ref="groq-p",
        llm_tokenizer_ref=canonical.UPPER_BOUND_TOKENIZER,
        GROQ_API_KEY="not-a-real-key",
    )
    with pytest.raises(ProviderDisabled, match="never constructed under test"):
        GroqClient(enabled)


def test_a21_no_test_reads_the_provider_key_or_builds_the_real_client():
    """A lint over the test tree: the key is never read from the environment, and GroqClient is
    constructed only by the refusal test above."""
    reads_env = re.compile(r"(environ|getenv|setenv|delenv)\W[^\n]*GROQ_API_KEY")
    offenders = []
    for path in (BACKEND / "tests").rglob("*.py"):
        if path.name == Path(__file__).name:
            continue  # this lint's own pattern, and the one sanctioned refusal test
        text = path.read_text(encoding="utf-8")
        if reads_env.search(text):
            offenders.append(f"{path.name}: reads GROQ_API_KEY from the environment")
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "GroqClient"
            ):
                offenders.append(f"{path.name}:{node.lineno}: constructs GroqClient")
    assert offenders == []


# --- B10-2: no multi-agent compliance claim -----------------------------------------------------------------


def test_b10_2_no_code_test_or_dashboard_string_claims_a_multi_agent_pipeline():
    claim = re.compile(r"multi[- ]?agent", re.IGNORECASE)
    roots = [BACKEND / "app", BACKEND.parents[1] / "src" / "frontend" / "src"]
    offenders = [
        str(path)
        for root in roots
        if root.exists()
        for path in root.rglob("*")
        if path.suffix in {".py", ".ts", ".tsx", ".json"}
        and claim.search(path.read_text(encoding="utf-8"))
    ]
    test_names = [
        path.name
        for path in (BACKEND / "tests").rglob("test_*.py")
        if any(
            claim.search(f.name)
            for f in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(f, ast.FunctionDef)
        )
    ]
    assert offenders == [] and test_names == []
