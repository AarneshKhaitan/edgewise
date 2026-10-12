import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.ingest.identity import (
    canonical_decimal,
    canonical_timestamp,
    identity_preimage,
    identity_preimage_v2,
    observation_identity,
    observation_identity_v2,
    quote_digest,
    quote_digest_v2,
)

GOLDEN = Path(__file__).parents[1] / "fixtures" / "identity" / "golden_v1.json"
GOLDEN_V2 = Path(__file__).parents[1] / "fixtures" / "identity" / "golden_v2.json"


@pytest.mark.parametrize("vector", json.loads(GOLDEN.read_text(encoding="utf-8")))
def test_identity_v1_golden_vectors(vector):
    quote_fields = vector["quote_fields"]
    quote_hash = quote_digest(**quote_fields) if quote_fields is not None else None
    if "quote_sha256" in vector:
        assert quote_hash.hex() == vector["quote_sha256"]
    preimage = identity_preimage(
        venue_id=vector["venue_id"],
        provider_market_key=vector["provider_market_key"],
        canonical_outcome_id=vector["canonical_outcome_id"],
        provider_ts=vector["provider_ts"],
        quote_hash=quote_hash,
    )
    assert preimage.decode("utf-8") == vector["preimage"]
    assert hashlib.sha256(preimage).hexdigest() == vector["identity_sha256"]
    assert (
        observation_identity(
            venue_id=vector["venue_id"],
            provider_market_key=vector["provider_market_key"],
            canonical_outcome_id=vector["canonical_outcome_id"],
            provider_ts=vector["provider_ts"],
            quote_hash=quote_hash,
        )
        == hashlib.sha256(preimage).digest()
    )


@pytest.mark.parametrize("vector", json.loads(GOLDEN_V2.read_text(encoding="utf-8")))
def test_identity_v2_golden_vectors(vector):
    quote_hash = quote_digest_v2(**vector["quote_fields"])
    assert quote_hash.hex() == vector["quote_sha256"]
    preimage = identity_preimage_v2(
        venue_id=vector["venue_id"],
        provider_market_key=vector["provider_market_key"],
        canonical_outcome_id=vector["canonical_outcome_id"],
        provider_ts=vector["provider_ts"],
        quote_hash=quote_hash,
    )
    assert preimage.decode("utf-8") == vector["preimage"]
    if vector.get("assignable", True):
        identity = observation_identity_v2(
            venue_id=vector["venue_id"],
            provider_market_key=vector["provider_market_key"],
            canonical_outcome_id=vector["canonical_outcome_id"],
            provider_ts=vector["provider_ts"],
            **vector["quote_fields"],
        )
    else:
        with pytest.raises(ValueError, match="no usable price"):
            observation_identity_v2(
                venue_id=vector["venue_id"],
                provider_market_key=vector["provider_market_key"],
                canonical_outcome_id=vector["canonical_outcome_id"],
                provider_ts=vector["provider_ts"],
                **vector["quote_fields"],
            )
        identity = hashlib.sha256(preimage).digest()
    assert identity.hex() == vector["identity_sha256"]


def test_identity_v2_refuses_observation_without_price_components():
    with pytest.raises(ValueError, match="no usable price"):
        observation_identity_v2(
            venue_id=9,
            provider_market_key="match-winner",
            canonical_outcome_id=81,
            provider_ts=None,
            price_format="decimal",
            volume="100",
            depth="10",
        )


@pytest.mark.parametrize(
    ("price_format", "fields"),
    [
        ("decimal", {"last": "0.62"}),
        ("probability", {"decimal_odds": "0.62"}),
        ("american", {"last": "-110.5"}),
    ],
)
def test_identity_v2_refuses_price_components_unusable_for_declared_format(price_format, fields):
    with pytest.raises(ValueError, match="no usable price"):
        observation_identity_v2(
            venue_id=9,
            provider_market_key="match-winner",
            canonical_outcome_id=81,
            provider_ts=None,
            price_format=price_format,
            **fields,
        )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("0.6200", "0.62"),
        ("62.0", "62"),
        ("-0.5", "-0.5"),
        ("0", "0"),
        ("-0.000", "0"),
        (Decimal("1E-8"), "0.00000001"),
    ],
)
def test_canonical_decimal_has_one_nonempty_representation(source, expected):
    assert canonical_decimal(source) == expected
    assert canonical_decimal(source) != ""


@pytest.mark.parametrize("source", [float("nan"), float("inf"), float("0.1"), Decimal("NaN")])
def test_canonical_decimal_rejects_binary_floats_and_nonfinite_values(source):
    with pytest.raises((TypeError, ValueError)):
        canonical_decimal(source)


def test_timestamp_is_utc_exactly_six_fractional_digits_or_absent():
    assert canonical_timestamp(None) == ""
    assert canonical_timestamp("2026-10-10T14:34:56.123456+02:00") == (
        "2026-10-10T12:34:56.123456Z"
    )
    with pytest.raises(ValueError, match="sub-microsecond"):
        canonical_timestamp("2026-10-10T12:34:56.1234567Z")
    with pytest.raises(ValueError, match="timezone"):
        canonical_timestamp("2026-10-10T12:34:56.123456")
