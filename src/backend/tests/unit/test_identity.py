import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.ingest.identity import (
    canonical_decimal,
    canonical_timestamp,
    identity_preimage,
    observation_identity,
    quote_digest,
)

GOLDEN = Path(__file__).parents[1] / "fixtures" / "identity" / "golden_v1.json"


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
