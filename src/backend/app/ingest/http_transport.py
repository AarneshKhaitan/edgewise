"""Injected async HTTP transport with bounded timeouts and safe failures."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

import httpx

from app.ingest.capture import redact_url
from app.ingest.protocol import RawResponse, RequestSpec, TransportError


class AsyncSender(Protocol):
    async def request(self, method: str, url: str, **kwargs: object) -> httpx.Response: ...


@dataclass(frozen=True)
class TransportResult:
    response: RawResponse
    latency_ms: int


class AsyncHttpTransport:
    """No client is created implicitly: callers inject a client or a test mock transport."""

    def __init__(
        self, sender: AsyncSender, *, connect_timeout: float = 3.0, read_timeout: float = 5.0
    ):
        if connect_timeout <= 0 or read_timeout <= 0:
            raise ValueError("HTTP timeouts must be positive")
        self._sender = sender
        self._timeout = httpx.Timeout(
            read=read_timeout, connect=connect_timeout, write=read_timeout, pool=connect_timeout
        )

    async def send(
        self, request: RequestSpec, *, odds_api_key: str | None = None
    ) -> TransportResult:
        headers = {
            key: value for key, value in request.headers.items() if key.lower() != "accept-encoding"
        }
        headers["Accept-Encoding"] = "identity"
        params = dict(request.params)
        if request.request_id == "odds-current":
            if not odds_api_key:
                raise TransportError("provider credential is missing")
            params["apiKey"] = odds_api_key
        started = datetime.now(UTC)
        try:
            if callable(self._sender) and not hasattr(self._sender, "request"):
                response = await self._sender(
                    request.method,
                    request.url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                )
            else:
                response = await self._sender.request(
                    request.method,
                    request.url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                )
        except (httpx.TimeoutException, TimeoutError):
            raise TransportError("provider request timed out") from None
        except httpx.HTTPError:
            raise TransportError("provider transport failed") from None
        finished = datetime.now(UTC)
        safe_headers = {
            key.lower(): value
            for key, value in response.headers.items()
            if key.lower()
            in {
                "content-type",
                "content-encoding",
                "date",
                "retry-after",
                "x-requests-remaining",
                "x-requests-used",
                "x-requests-last",
                "x-ratelimit-limit",
                "x-ratelimit-remaining",
                "x-ratelimit-reset",
            }
        }
        raw = RawResponse(
            response.status_code,
            finished,
            redact_url(str(response.url)),
            safe_headers,
            response.content,
            response.headers.get("content-encoding"),
        )
        return TransportResult(raw, max(0, int((finished - started).total_seconds() * 1000)))
