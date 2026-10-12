"""A fake provider for the explanation pipeline. No test ever builds the real client (A-21)."""

from __future__ import annotations

import json
from collections.abc import Callable

from app.explain.client import ProviderResponse


def completion(payload: object, *, usage: dict | None = None, finish: str = "stop") -> bytes:
    """A chat-completion envelope whose content is `payload` serialised as the model would."""
    body: dict = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": payload if isinstance(payload, str) else json.dumps(payload),
                },
                "finish_reason": finish,
            }
        ]
    }
    if usage is not False:
        body["usage"] = usage or {
            "prompt_tokens": 1800,
            "completion_tokens": 900,
            "completion_tokens_details": {"reasoning_tokens": 600},
        }
    return json.dumps(body).encode()


def attribution(evidence_ids, *, classification="information_driven", confidence=0.8) -> dict:
    return {
        "classification": classification,
        "confidence": confidence if classification != "unresolved" else None,
        "narrative": "Fixture narrative grounded in the cited items.",
        "citations": [{"evidence_id": i, "quoted_span": None} for i in evidence_ids],
    }


class FakeClient:
    """Returns queued responses in order and records every request body it was given."""

    def __init__(
        self,
        responses: list[ProviderResponse] | None = None,
        on_call: Callable[[bytes], None] | None = None,
    ):
        self.responses = list(responses or [])
        self.calls: list[bytes] = []
        self.on_call = on_call

    def complete(self, request_body: bytes) -> ProviderResponse:
        self.calls.append(request_body)
        if self.on_call:
            self.on_call(request_body)
        if not self.responses:
            raise AssertionError("the fake provider was called more often than the test expected")
        return self.responses.pop(0)


def ok(body: bytes) -> ProviderResponse:
    return ProviderResponse(200, body, 900)
