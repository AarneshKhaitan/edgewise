"""Pure provider-market mapping and decimal-odds de-vig calculation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Literal

from app.ingest.identity import canonical_decimal
from app.ingest.protocol import ParsedMarket

TRANSFORM_VERSION = 1
_SCALE = Decimal("0.000000000001")


@dataclass(frozen=True)
class NormalisedOutcome:
    provider_outcome_key: str
    canonical_outcome_id: int
    decimal_odds: Decimal
    raw_implied: Decimal
    implied_probability: Decimal


@dataclass(frozen=True)
class MarketNormalisation:
    state: Literal["derived", "excluded"]
    exclusion_reason: str | None
    mapping_version: int
    transform_version: int
    overround: Decimal | None
    outcomes: tuple[NormalisedOutcome, ...]


MappingCandidates = Mapping[str, int | Sequence[int] | None]


def _excluded(reason: str, mapping_version: int) -> MarketNormalisation:
    return MarketNormalisation("excluded", reason, mapping_version, TRANSFORM_VERSION, None, ())


def normalise_market(
    market: ParsedMarket,
    *,
    mapping_state: Literal["mapped", "unmapped", "ambiguous"],
    mapping_version: int,
    outcome_mapping: MappingCandidates,
    expected_canonical_outcomes: set[int],
) -> MarketNormalisation:
    """Map every provider outcome and de-vig only a complete mutually exclusive set."""
    if mapping_version <= 0:
        raise ValueError("mapping_version must be positive")
    if mapping_state == "unmapped":
        return _excluded("unmapped_market", mapping_version)
    if mapping_state == "ambiguous":
        return _excluded("ambiguous_mapping", mapping_version)
    if mapping_state != "mapped":
        raise ValueError(f"unknown mapping state {mapping_state!r}")
    if not expected_canonical_outcomes:
        return _excluded("incomplete_outcome_set", mapping_version)

    resolved: list[tuple[str, int, Decimal]] = []
    seen_provider_keys: set[str] = set()
    seen_canonical_ids: set[int] = set()
    for outcome in market.outcomes:
        if outcome.provider_outcome_key in seen_provider_keys:
            return _excluded("ambiguous_mapping", mapping_version)
        seen_provider_keys.add(outcome.provider_outcome_key)
        candidate = outcome_mapping.get(outcome.provider_outcome_key)
        if candidate is None:
            return _excluded("incomplete_outcome_set", mapping_version)
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            canonical_id = candidate
        else:
            choices = tuple(candidate)
            if len(choices) != 1:
                return _excluded("ambiguous_mapping", mapping_version)
            canonical_id = choices[0]
        if canonical_id <= 0 or canonical_id in seen_canonical_ids:
            return _excluded("ambiguous_mapping", mapping_version)
        seen_canonical_ids.add(canonical_id)
        try:
            odds = Decimal(canonical_decimal(outcome.price))
        except (InvalidOperation, ValueError):
            return _excluded("unsupported_price_format", mapping_version)
        if odds <= 1:
            return _excluded("unsupported_price_format", mapping_version)
        resolved.append((outcome.provider_outcome_key, canonical_id, odds))

    if seen_canonical_ids != expected_canonical_outcomes:
        return _excluded("incomplete_outcome_set", mapping_version)
    if len(resolved) != len(expected_canonical_outcomes):
        return _excluded("incomplete_outcome_set", mapping_version)

    with localcontext() as context:
        context.prec = 50
        raw = [(key, canonical_id, odds, Decimal(1) / odds) for key, canonical_id, odds in resolved]
        overround = sum((item[3] for item in raw), Decimal(0))
        if overround <= 0:
            return _excluded("unsupported_price_format", mapping_version)
        normalised = tuple(
            NormalisedOutcome(
                provider_outcome_key=key,
                canonical_outcome_id=canonical_id,
                decimal_odds=odds,
                raw_implied=raw_probability.quantize(_SCALE, rounding=ROUND_HALF_EVEN),
                implied_probability=(raw_probability / overround).quantize(
                    _SCALE, rounding=ROUND_HALF_EVEN
                ),
            )
            for key, canonical_id, odds, raw_probability in sorted(raw, key=lambda row: row[1])
        )
        return MarketNormalisation(
            "derived",
            None,
            mapping_version,
            TRANSFORM_VERSION,
            overround.quantize(_SCALE, rounding=ROUND_HALF_EVEN),
            normalised,
        )
