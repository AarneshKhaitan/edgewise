from decimal import Decimal

import pytest

from app.ingest.normalise import normalise_market
from app.ingest.protocol import ParsedMarket, ParsedOutcome


def _market(second_price="2.30"):
    return ParsedMarket(
        provider_event_key="provider-event",
        provider_market_key="two-way",
        name="Winner",
        outcomes=(
            ParsedOutcome("H", "Home", "1.72"),
            ParsedOutcome("A", "Away", second_price),
        ),
    )


def test_two_way_decimal_odds_are_normalised_only_after_complete_mapping():
    result = normalise_market(
        _market(),
        mapping_state="mapped",
        mapping_version=7,
        outcome_mapping={"H": 101, "A": 102},
        expected_canonical_outcomes={101, 102},
    )
    assert result.state == "derived"
    assert result.exclusion_reason is None
    assert result.mapping_version == 7
    assert result.transform_version == 1
    assert result.overround == Decimal("1.016177957533")
    assert [quote.implied_probability for quote in result.outcomes] == [
        Decimal("0.572139303483"),
        Decimal("0.427860696517"),
    ]
    assert sum(quote.implied_probability for quote in result.outcomes) == Decimal("1.000000000000")


def test_a_changed_other_outcome_changes_derived_probability_not_raw_identity():
    first = normalise_market(
        _market("2.30"),
        mapping_state="mapped",
        mapping_version=1,
        outcome_mapping={"H": 1, "A": 2},
        expected_canonical_outcomes={1, 2},
    )
    second = normalise_market(
        _market("2.10"),
        mapping_state="mapped",
        mapping_version=1,
        outcome_mapping={"H": 1, "A": 2},
        expected_canonical_outcomes={1, 2},
    )
    assert first.outcomes[0].decimal_odds == second.outcomes[0].decimal_odds
    assert first.outcomes[0].raw_implied == second.outcomes[0].raw_implied
    assert first.outcomes[0].implied_probability == Decimal("0.572139303483")
    assert second.outcomes[0].implied_probability == Decimal("0.549738219895")


@pytest.mark.parametrize(
    ("state", "mapping", "expected", "reason"),
    [
        ("unmapped", {}, {1, 2}, "unmapped_market"),
        ("ambiguous", {"H": 1, "A": 2}, {1, 2}, "ambiguous_mapping"),
        ("mapped", {"H": 1, "A": 2}, {1, 2, 3}, "incomplete_outcome_set"),
        ("mapped", {"H": [1, 2], "A": 2}, {1, 2}, "ambiguous_mapping"),
        ("mapped", {"H": 1, "A": 1}, {1, 2}, "ambiguous_mapping"),
    ],
)
def test_ineligible_mapping_or_incomplete_outcome_set_is_excluded(state, mapping, expected, reason):
    result = normalise_market(
        _market(),
        mapping_state=state,
        mapping_version=1,
        outcome_mapping=mapping,
        expected_canonical_outcomes=expected,
    )
    assert result.state == "excluded"
    assert result.exclusion_reason == reason
    assert result.outcomes == ()
    assert result.overround is None


def test_unsupported_decimal_odds_are_never_de_vigged():
    result = normalise_market(
        ParsedMarket(
            "e",
            "m",
            "Market",
            (ParsedOutcome("H", "Home", "1"), ParsedOutcome("A", "Away", "2.0")),
        ),
        mapping_state="mapped",
        mapping_version=1,
        outcome_mapping={"H": 1, "A": 2},
        expected_canonical_outcomes={1, 2},
    )
    assert result.state == "excluded"
    assert result.exclusion_reason == "unsupported_price_format"
