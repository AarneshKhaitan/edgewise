"""Pure provider-market mapping, decimal-odds de-vig and direct probability normalisation.

Transform versions are controlled (G2). Version 1 de-vigs decimal odds only. Version 2 keeps
version 1's decimal behaviour byte-for-byte and adds direct normalisation of prediction-market
probability quotes: each outcome's raw probability is its own best bid, and the complete outcome
set is divided by its sum. No outcome is ever derived from another outcome's quote.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Literal

from app.ingest.identity import canonical_decimal
from app.ingest.protocol import ParsedMarket, ParsedOutcome

TRANSFORM_VERSION = 1  # the historical default; callers pass the derivation's version
PROBABILITY_TRANSFORM_VERSION = 2
TRANSFORMS = {
    1: "decimal-odds-devig-v1",
    2: "decimal-odds-devig-v1+probability-own-bid-normalised-v1",
}
_SCALE = Decimal("0.000000000001")


@dataclass(frozen=True)
class NormalisedOutcome:
    provider_outcome_key: str
    canonical_outcome_id: int
    decimal_odds: Decimal | None
    raw_implied: Decimal
    implied_probability: Decimal
    price_format: Literal["decimal", "probability"] = "decimal"
    bid: Decimal | None = None
    ask: Decimal | None = None
    last: Decimal | None = None
    depth: Decimal | None = None


@dataclass(frozen=True)
class MarketNormalisation:
    state: Literal["derived", "excluded"]
    exclusion_reason: str | None
    mapping_version: int
    transform_version: int
    overround: Decimal | None
    outcomes: tuple[NormalisedOutcome, ...]


MappingCandidates = Mapping[str, int | Sequence[int] | None]


def _excluded(
    reason: str, mapping_version: int, transform_version: int = TRANSFORM_VERSION
) -> MarketNormalisation:
    return MarketNormalisation("excluded", reason, mapping_version, transform_version, None, ())


def _optional(value: str | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(canonical_decimal(value))


def _probability_fields(
    outcome: ParsedOutcome,
) -> tuple[Decimal, Decimal | None, Decimal | None, Decimal | None] | None:
    """Validated (bid, ask, last, depth) for one probability outcome, or None if unusable."""
    try:
        bid, ask, last, depth = (
            _optional(outcome.bid),
            _optional(outcome.ask),
            _optional(outcome.last),
            _optional(outcome.depth),
        )
    except (InvalidOperation, ValueError, TypeError):
        return None
    if bid is None or not Decimal(0) < bid < Decimal(1):
        return None
    if ask is not None and (not Decimal(0) < ask <= Decimal(1) or bid > ask):
        return None
    if last is not None and not Decimal(0) <= last <= Decimal(1):
        return None
    if depth is not None and depth < 0:
        return None
    return bid, ask, last, depth


def normalise_market(
    market: ParsedMarket,
    *,
    mapping_state: Literal["mapped", "unmapped", "ambiguous"],
    mapping_version: int,
    outcome_mapping: MappingCandidates,
    expected_canonical_outcomes: set[int],
    transform_version: int = TRANSFORM_VERSION,
) -> MarketNormalisation:
    """Map every provider outcome and normalise only a complete mutually exclusive set."""
    if mapping_version <= 0:
        raise ValueError("mapping_version must be positive")
    if transform_version not in TRANSFORMS:
        raise ValueError(f"unsupported transform version {transform_version}")
    excluded = lambda reason: _excluded(reason, mapping_version, transform_version)
    if mapping_state == "unmapped":
        return excluded("unmapped_market")
    if mapping_state == "ambiguous":
        return excluded("ambiguous_mapping")
    if mapping_state != "mapped":
        raise ValueError(f"unknown mapping state {mapping_state!r}")
    if not expected_canonical_outcomes:
        return excluded("incomplete_outcome_set")
    probability = market.price_format == "probability"
    if probability and transform_version < PROBABILITY_TRANSFORM_VERSION:
        return excluded("unsupported_price_format")
    if market.price_format not in {"decimal", "probability"}:
        return excluded("unsupported_price_format")

    resolved: list[tuple[str, int, Decimal, tuple | None]] = []
    seen_provider_keys: set[str] = set()
    seen_canonical_ids: set[int] = set()
    for outcome in market.outcomes:
        if outcome.provider_outcome_key in seen_provider_keys:
            return excluded("ambiguous_mapping")
        seen_provider_keys.add(outcome.provider_outcome_key)
        candidate = outcome_mapping.get(outcome.provider_outcome_key)
        if candidate is None:
            return excluded("incomplete_outcome_set")
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            canonical_id = candidate
        else:
            choices = tuple(candidate)
            if len(choices) != 1:
                return excluded("ambiguous_mapping")
            canonical_id = choices[0]
        if canonical_id <= 0 or canonical_id in seen_canonical_ids:
            return excluded("ambiguous_mapping")
        seen_canonical_ids.add(canonical_id)
        if probability:
            fields = _probability_fields(outcome)
            if fields is None:
                return excluded("unsupported_price_format")
            resolved.append((outcome.provider_outcome_key, canonical_id, fields[0], fields))
            continue
        try:
            odds = Decimal(canonical_decimal(outcome.price))
        except (InvalidOperation, ValueError):
            return excluded("unsupported_price_format")
        if odds <= 1:
            return excluded("unsupported_price_format")
        resolved.append((outcome.provider_outcome_key, canonical_id, odds, None))

    if seen_canonical_ids != expected_canonical_outcomes:
        return excluded("incomplete_outcome_set")
    if len(resolved) != len(expected_canonical_outcomes):
        return excluded("incomplete_outcome_set")

    with localcontext() as context:
        context.prec = 50
        if probability:
            raw = [(key, cid, None, value, fields) for key, cid, value, fields in resolved]
        else:
            raw = [(key, cid, odds, Decimal(1) / odds, None) for key, cid, odds, _ in resolved]
        overround = sum((item[3] for item in raw), Decimal(0))
        if overround <= 0:
            return excluded("unsupported_price_format")
        outcomes = []
        for key, canonical_id, odds, raw_probability, fields in sorted(raw, key=lambda r: r[1]):
            implied = (raw_probability / overround).quantize(_SCALE, rounding=ROUND_HALF_EVEN)
            if probability and not Decimal(0) < implied < Decimal(1):
                return excluded("unsupported_price_format")
            outcomes.append(
                NormalisedOutcome(
                    provider_outcome_key=key,
                    canonical_outcome_id=canonical_id,
                    decimal_odds=odds,
                    raw_implied=raw_probability.quantize(_SCALE, rounding=ROUND_HALF_EVEN),
                    implied_probability=implied,
                    price_format="probability" if probability else "decimal",
                    bid=fields[0] if fields else None,
                    ask=fields[1] if fields else None,
                    last=fields[2] if fields else None,
                    depth=fields[3] if fields else None,
                )
            )
        return MarketNormalisation(
            "derived",
            None,
            mapping_version,
            transform_version,
            overround.quantize(_SCALE, rounding=ROUND_HALF_EVEN),
            tuple(outcomes),
        )
