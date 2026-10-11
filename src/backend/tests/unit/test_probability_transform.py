"""Transform v2: direct probability normalisation from each outcome's own book (G2/B2)."""

from decimal import Decimal

import pytest

from app.ingest.normalise import TRANSFORMS, normalise_market
from app.ingest.protocol import ParsedMarket, ParsedOutcome

MAP = {"Y": 11, "N": 12}


def _market(
    yes=("0.83", "0.84", "0.84", "120"), no=("0.16", "0.17", None, "40"), fmt="probability"
):
    outcomes = []
    for key, name, fields in (("Y", "Yes", yes), ("N", "No", no)):
        if fields is None:
            continue
        bid, ask, last, depth = fields
        outcomes.append(ParsedOutcome(key, name, bid or "", bid, ask, last, depth))
    return ParsedMarket("e", "m", "binary", tuple(outcomes), None, fmt)


def _normalise(market, version=2):
    return normalise_market(
        market,
        mapping_state="mapped",
        mapping_version=1,
        outcome_mapping=MAP,
        expected_canonical_outcomes={11, 12},
        transform_version=version,
    )


def test_probability_quotes_are_normalised_from_own_bids_with_fields_preserved():
    result = _normalise(_market())
    assert (result.state, result.transform_version) == ("derived", 2)
    assert result.overround == Decimal("0.990000000000")
    yes, no = result.outcomes
    assert yes.implied_probability == Decimal("0.838383838384")
    assert no.implied_probability == Decimal("0.161616161616")
    assert yes.implied_probability + no.implied_probability == Decimal("1.000000000000")
    assert (yes.price_format, yes.decimal_odds) == ("probability", None)
    assert (yes.bid, yes.ask, yes.last, yes.depth) == (
        Decimal("0.83"),
        Decimal("0.84"),
        Decimal("0.84"),
        Decimal(120),
    )
    assert (no.bid, no.ask, no.last, no.depth) == (
        Decimal("0.16"),
        Decimal("0.17"),
        None,
        Decimal(40),
    )
    assert yes.raw_implied == Decimal("0.830000000000")


def test_version_one_refuses_probability_quotes():
    assert _normalise(_market(), version=1).exclusion_reason == "unsupported_price_format"


def test_unknown_transform_version_is_an_error():
    with pytest.raises(ValueError):
        _normalise(_market(), version=3)


def test_missing_side_is_incomplete_not_synthesised():
    assert _normalise(_market(no=None)).exclusion_reason == "incomplete_outcome_set"


@pytest.mark.parametrize(
    "yes",
    [
        (None, "0.84", None, "1"),  # no own bid
        ("0", "0.84", None, "1"),  # bid at bound
        ("1", None, None, "1"),
        ("0.9", "0.8", None, "1"),  # crossed
        ("0.5", "1.2", None, "1"),  # ask out of range
        ("0.5", "0.6", "1.5", "1"),  # last out of range
        ("0.5", "0.6", None, "-1"),  # negative depth
        ("abc", "0.6", None, "1"),
    ],
)
def test_out_of_bounds_or_unusable_probability_quotes_are_refused(yes):
    assert _normalise(_market(yes=yes)).exclusion_reason == "unsupported_price_format"


def test_american_format_is_not_supported():
    assert _normalise(_market(fmt="american")).exclusion_reason == "unsupported_price_format"


def test_decimal_odds_devig_is_identical_under_v1_and_v2():
    market = ParsedMarket(
        "e", "m", "w", (ParsedOutcome("Y", "H", "1.72"), ParsedOutcome("N", "A", "2.30"))
    )
    one, two = _normalise(market, version=1), _normalise(market, version=2)
    assert one.outcomes == two.outcomes
    assert one.overround == two.overround == Decimal("1.016177957533")
    assert TRANSFORMS[2].startswith(TRANSFORMS[1])
