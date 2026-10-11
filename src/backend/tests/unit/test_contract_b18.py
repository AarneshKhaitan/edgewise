"""B18-1: the contract checker asserts every episode field and is seen to fail on each omission."""

import copy
import importlib.util
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.req("DET-02", "PROC-03", level="foundation")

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


def test_the_published_contract_carries_every_b18_field(checker, spec):
    errors: list[str] = []
    checker.check_wave3_episode_contract(spec, errors)
    assert errors == []


@pytest.mark.parametrize("schema", ["DiscrepancySummary", "DiscrepancyDetail"])
@pytest.mark.parametrize("field", ["episode_id", "episode_state", "mode", "revision_count"])
def test_an_unrequired_field_is_reported(checker, spec, schema, field):
    broken = copy.deepcopy(spec)
    broken["components"]["schemas"][schema]["required"].remove(field)
    errors: list[str] = []
    checker.check_wave3_episode_contract(broken, errors)
    assert errors == [f"B18 {schema} does not require {[field]}"]


def test_a_widened_mode_enum_is_reported(checker, spec):
    broken = copy.deepcopy(spec)
    broken["components"]["schemas"]["DiscrepancySummary"]["properties"]["mode"]["enum"] = ["live"]
    errors: list[str] = []
    checker.check_wave3_episode_contract(broken, errors)
    assert any("DiscrepancySummary.mode.enum" in e for e in errors)


ITEM = {
    "id": "d-1",
    "episode_id": "e-1",
    "episode_revision": 1,
    "episode_state": "open",
    "episode_close_reason": None,
    "episode_opened_at": "2026-10-08T14:20:28Z",
    "revision_count": 1,
    "mode": "live",
}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"episode_state": "closed"}, "close reason must be null exactly while open"),
        (
            {"episode_close_reason": "scope_finalized"},
            "close reason must be null exactly while open",
        ),
        ({"episode_revision": 2}, "beyond revision_count"),
        ({"mode": "replay"}, "live feed carries a replay record"),
    ],
)
def test_fixture_invariants_are_enforced(checker, change, message):
    errors: list[str] = []
    checker.check_episode_fixture("f.json", {**ITEM, **change}, errors, live_only=True)
    assert len(errors) == 1 and message in errors[0]
    clean: list[str] = []
    checker.check_episode_fixture("f.json", ITEM, clean, live_only=True)
    assert clean == []
