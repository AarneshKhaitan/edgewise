"""Deterministic validation of a model response (record §4.6, criteria A-5, A-19).

A schema guarantees shape; this module checks truth against the job's own state: every cited
evidence id is in the bound snapshot, every cited item was available at or before the cutoff, the
classification carries the evidence the configuration requires, and an unresolved answer carries
no confidence. `information_driven` needs news evidence: a snapshot holding only first-party market
data cannot support it (revision 2.13, decision 4). A failure names the attempt outcome it settles as.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import jsonschema

from app.explain.schema import ATTRIBUTION_SCHEMA


class Rejected(Exception):
    """The response cannot be committed; `outcome` is how its attempt settles."""

    def __init__(self, outcome: str, reason: str):
        super().__init__(f"{outcome}: {reason}")
        self.outcome = outcome
        self.reason = reason


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int  # total billable completion tokens, reasoning included (B20)
    reasoning_tokens: int | None


@dataclass(frozen=True)
class Attribution:
    classification: str
    confidence: Decimal | None
    narrative: str
    citations: tuple[tuple[int, str | None], ...]  # (evidence_id, quoted_span), in model order


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def parse_envelope(body: bytes) -> tuple[Any, Usage | None]:
    """The chat-completion envelope: (the model's content as JSON text, its usage or None)."""
    try:
        envelope = json.loads(body)
        content = envelope["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise Rejected(
            "invalid_output", f"not a chat completion: {exc.__class__.__name__}"
        ) from exc
    usage = None
    raw = envelope.get("usage") if isinstance(envelope, dict) else None
    if isinstance(raw, dict):
        tin, tout = _int(raw.get("prompt_tokens")), _int(raw.get("completion_tokens"))
        details = raw.get("completion_tokens_details")
        reasoning = _int(details.get("reasoning_tokens")) if isinstance(details, dict) else None
        if tin is not None and tout is not None:
            usage = Usage(tin, tout, reasoning)
    return content, usage


def validate(
    content: Any,
    *,
    snapshot: dict[int, datetime],
    cutoff: datetime,
    min_citations: int = 1,
    first_party_only: bool = False,
) -> Attribution:
    """`snapshot` maps each evidence id bound to the job to its available_at;
    `first_party_only` is true when every bound item is first-party market data."""
    try:
        payload = json.loads(content) if isinstance(content, str) else None
    except ValueError as exc:
        raise Rejected("invalid_output", "content is not JSON") from exc
    if payload is None:
        raise Rejected("invalid_output", "content is not a JSON string")
    try:
        jsonschema.validate(payload, ATTRIBUTION_SCHEMA)
    except jsonschema.ValidationError as exc:
        raise Rejected("schema_violation", exc.message) from exc

    classification = payload["classification"]
    raw_confidence = payload["confidence"]
    if not payload["narrative"].strip():
        raise Rejected("schema_violation", "empty narrative")
    citations = tuple((c["evidence_id"], c["quoted_span"]) for c in payload["citations"])
    ids = [c[0] for c in citations]
    if len(set(ids)) != len(ids):
        raise Rejected("citation_invalid", "an evidence item is cited twice")
    for evidence_id in ids:
        if evidence_id not in snapshot:
            raise Rejected(
                "citation_invalid", f"evidence {evidence_id} is not in the bound snapshot"
            )
        if snapshot[evidence_id] > cutoff:
            raise Rejected("citation_invalid", f"evidence {evidence_id} post-dates the cutoff")

    if classification == "information_driven" and first_party_only:
        raise Rejected(
            "citation_invalid",
            "information_driven needs news evidence; the snapshot holds only first-party market data",
        )
    if classification == "unresolved":
        if raw_confidence is not None:
            raise Rejected("schema_violation", "unresolved carries no confidence")
        return Attribution(classification, None, payload["narrative"], citations)
    try:
        confidence = Decimal(str(raw_confidence))
    except (InvalidOperation, ValueError) as exc:
        raise Rejected("schema_violation", "confidence is not a number") from exc
    if raw_confidence is None or not (0 <= confidence <= 1):
        raise Rejected("schema_violation", "a supported category needs a confidence in [0, 1]")
    if len(citations) < max(1, min_citations):  # VAL-05: a supported category cites evidence
        raise Rejected("citation_invalid", "a supported category lacks its minimum evidence")
    return Attribution(
        classification, confidence.quantize(Decimal("0.0001")), payload["narrative"], citations
    )
