"""D-1/B19: the contract checker asserts the re-expanded explanation contract and is seen to fail.

WAVE-04-ACCEPTANCE §8: ExplanationState re-expanded to six states, attribution typed as the
committed explanation or null, and the fixture rule that a result exists exactly when the job is
done. Each rule is exercised by a mutation that must trip it.
"""

import copy
import importlib.util
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.req("OUT-05", "FR-16", level="foundation")

ROOT = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def checker():
    spec = importlib.util.spec_from_file_location(
        "check_contract", ROOT / "scripts" / "check_contract.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def spec():
    return yaml.safe_load((ROOT / "docs" / "api" / "openapi.yaml").read_text(encoding="utf-8"))


def _errors(checker, spec) -> list[str]:
    errors: list[str] = []
    checker.check_wave2_discrepancy_contract(spec, errors)
    return errors


def test_the_published_contract_carries_b19(checker, spec):
    assert _errors(checker, spec) == []


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda s: s["ExplanationState"].update(enum=["not_requested"]), "ExplanationState"),
        (lambda s: s["Classification"]["enum"].remove("unresolved"), "Classification"),
        (
            lambda s: s["DiscrepancyDetail"]["properties"].update(attribution={"type": "null"}),
            "attribution",
        ),
        (
            lambda s: s["ExplanationAttribution"]["required"].remove("evidence"),
            "ExplanationAttribution",
        ),
        (lambda s: s["CitedEvidence"]["required"].remove("available_at"), "CitedEvidence"),
    ],
)
def test_each_contract_rule_fails_when_broken(checker, spec, mutate, message):
    broken = copy.deepcopy(spec)
    mutate(broken["components"]["schemas"])
    assert any(message in e for e in _errors(checker, broken))


DONE = {
    "explanation_state": "done",
    "attribution": {
        "classification": "stale_pricing",
        "confidence": 0.6,
        "narrative": "n",
        "evidence": [{"source_id": "s", "source_ref": "r", "available_at": "2026-10-09T00:00:00Z"}],
    },
}


@pytest.mark.parametrize(
    ("item", "message"),
    [
        ({**DONE, "attribution": None}, "present exactly when"),
        (
            {"explanation_state": "deferred", "attribution": DONE["attribution"]},
            "present exactly when",
        ),
        (
            {**DONE, "attribution": {**DONE["attribution"], "classification": "unresolved"}},
            "confidence is null exactly when unresolved",
        ),
        ({**DONE, "attribution": {**DONE["attribution"], "evidence": []}}, "cites evidence"),
    ],
)
def test_each_fixture_rule_fails_when_broken(checker, item, message):
    errors: list[str] = []
    checker.check_explanation_fixture("fixture.json", item, errors)
    assert any(message in e for e in errors)


def test_a_consistent_result_passes_the_fixture_rules(checker):
    errors: list[str] = []
    checker.check_explanation_fixture("fixture.json", DONE, errors)
    checker.check_explanation_fixture(
        "fixture.json", {"explanation_state": "queued", "attribution": None}, errors
    )
    assert errors == []
