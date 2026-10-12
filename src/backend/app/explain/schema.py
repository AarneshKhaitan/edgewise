"""The attribution output contract: strict JSON Schema (record §4.6, criterion A-19).

Every field required, every object closed, nullables explicit. The schema constrains shape, not
truth; app.explain.validator checks what it cannot know (the bound snapshot, the cutoff, the
evidence minimum). A change to this schema is a new SCHEMA_REF, never an edit (REP-03).
"""

from __future__ import annotations

from typing import Any

SCHEMA_REF = "attribution-schema-v1"
CLASSIFICATIONS = ("information_driven", "liquidity_driven", "stale_pricing", "unresolved")

ATTRIBUTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["classification", "confidence", "narrative", "citations"],
    "properties": {
        "classification": {"type": "string", "enum": list(CLASSIFICATIONS)},
        "confidence": {"type": ["number", "null"]},
        "narrative": {"type": "string"},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["evidence_id", "quoted_span"],
                "properties": {
                    "evidence_id": {"type": "integer"},
                    "quoted_span": {"type": ["string", "null"]},
                },
            },
        },
    },
}


def response_format() -> dict[str, Any]:
    """The OpenAI-compatible `response_format` with strict mode on."""
    return {
        "type": "json_schema",
        "json_schema": {"name": "attribution", "strict": True, "schema": ATTRIBUTION_SCHEMA},
    }
