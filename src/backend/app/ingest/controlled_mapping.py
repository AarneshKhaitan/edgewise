"""Load the approved cross-venue mapping artefact and derive provider instruments from it.

The file is a controlled artefact (B1 + G2). This module validates its shape and never infers a
mapping: instruments come only from markets the artefact lists.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SUPPORTED_VENUES = ("kalshi", "polymarket")


class MappingArtefactError(ValueError):
    """The mapping artefact is missing, unapproved or structurally invalid."""


@dataclass(frozen=True)
class ControlledMapping:
    mapping_version: int
    sha256: str
    document: dict[str, Any]

    def instruments(self, venue: str) -> tuple[tuple[str, ...], ...]:
        """Polymarket (condition, yes_token, no_token) or Kalshi (ticker,) for each market."""
        result = []
        for market in self.document["provider_markets"]:
            if market["venue"] != venue:
                continue
            by_outcome = {
                row["canonical_outcome"]: row["provider_outcome_key"]
                for row in market["outcome_map"]
            }
            if venue == "polymarket":
                result.append((market["provider_market_key"], by_outcome["yes"], by_outcome["no"]))
            else:
                result.append((market["provider_market_key"],))
        return tuple(result)


def load_controlled_mapping(path: str | Path) -> ControlledMapping:
    raw = Path(path).read_bytes()
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MappingArtefactError("mapping artefact is not valid JSON") from exc
    if document.get("status") != "approved":
        raise MappingArtefactError("mapping artefact is not approved")
    version = document.get("mapping_version")
    if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
        raise MappingArtefactError("mapping_version must be a positive integer")
    events = {event.get("slug"): event for event in document.get("events") or []}
    if not events or None in events:
        raise MappingArtefactError("mapping artefact needs named events")
    for event in events.values():
        slugs = [outcome.get("slug") for outcome in event.get("canonical_outcomes") or []]
        if sorted(slugs) != ["no", "yes"]:
            raise MappingArtefactError("each mapped event must be a yes/no binary event")
    seen_keys: set[tuple[str, str]] = set()
    coverage: dict[str, set[str]] = {slug: set() for slug in events}
    for market in document.get("provider_markets") or []:
        venue, key = market.get("venue"), market.get("provider_market_key")
        if venue not in SUPPORTED_VENUES or not isinstance(key, str) or not key:
            raise MappingArtefactError("provider market venue/key is invalid")
        if (venue, key) in seen_keys:
            raise MappingArtefactError("provider market is listed twice")
        seen_keys.add((venue, key))
        if market.get("event_slug") not in events:
            raise MappingArtefactError("provider market references an unknown event")
        rows = market.get("outcome_map") or []
        outcomes = sorted(row.get("canonical_outcome") for row in rows)
        keys = [row.get("provider_outcome_key") for row in rows]
        if outcomes != ["no", "yes"] or len(set(keys)) != 2 or not all(keys):
            raise MappingArtefactError("each provider market must map distinct yes and no keys")
        if venue == "kalshi" and sorted(keys) != sorted([f"{key}:YES", f"{key}:NO"]):
            raise MappingArtefactError("Kalshi outcome keys must be the ticker's YES/NO keys")
        coverage[market["event_slug"]].add(venue)
    if any(venues != set(SUPPORTED_VENUES) for venues in coverage.values()):
        raise MappingArtefactError("every mapped event must be listed on both approved venues")
    return ControlledMapping(version, hashlib.sha256(raw).hexdigest(), document)
