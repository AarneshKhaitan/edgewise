"""The provider boundary (record §3.1a, §4.5, criteria A-9, A-20, A-21).

`ExplanationClient` is what the pipeline calls. `GroqClient` is the only real implementation and it
refuses to exist unless the settings enable it — which they cannot do before D5 — and refuses to
exist under pytest at all, so no test can reach a paid provider by accident. The request body is the
canonical packet, sent unchanged; no tool definitions are ever added. The key is never logged,
formatted or returned.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings


@dataclass(frozen=True)
class ProviderResponse:
    """What came back. `body` is None only when no complete response exists (timeout, connect
    failure); `failure` then names the outcome."""

    http_status: int | None
    body: bytes | None
    latency_ms: int
    failure: str | None = None  # 'timeout' | 'provider_error' when no usable response arrived


class ExplanationClient(Protocol):
    def complete(self, request_body: bytes) -> ProviderResponse: ...


class ProviderDisabled(RuntimeError):
    """The real client was asked for while the model path is disabled or under test."""


class GroqClient:
    def __init__(self, settings: Settings, *, timeout_s: float = 60.0):
        if "PYTEST_CURRENT_TEST" in os.environ:
            raise ProviderDisabled("the real provider client is never constructed under test")
        if not settings.llm_enabled or settings.groq_api_key is None:
            raise ProviderDisabled("EDGEWISE_LLM_ENABLED is false or GROQ_API_KEY is absent (D5)")
        self._url = settings.llm_url.rstrip("/") + "/chat/completions"
        self._key = settings.groq_api_key
        self._timeout = timeout_s

    def __repr__(self) -> str:  # the key is never part of any representation
        return "GroqClient(<configured>)"

    def complete(self, request_body: bytes) -> ProviderResponse:
        started = time.monotonic()
        try:
            response = httpx.post(
                self._url,
                content=request_body,
                headers={
                    "Authorization": f"Bearer {self._key.get_secret_value()}",
                    "Content-Type": "application/json",
                },
                timeout=self._timeout,
            )
        except httpx.TimeoutException:
            return ProviderResponse(None, None, _since(started), "timeout")
        except httpx.HTTPError:
            return ProviderResponse(None, None, _since(started), "provider_error")
        failure = None if response.status_code == 200 else "provider_error"
        return ProviderResponse(response.status_code, response.content, _since(started), failure)


def _since(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
