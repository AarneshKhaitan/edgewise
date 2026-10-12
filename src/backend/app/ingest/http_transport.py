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

    APPROVED_HOSTS = frozenset(
        {
            "gamma-api.polymarket.com",
            "clob.polymarket.com",
            "external-api.kalshi.com",
            "api.the-odds-api.com",
        }
    )

    # Public read-only batch queries that providers expose only as POST.
    READ_ONLY_POSTS = frozenset({("POST", "clob.polymarket.com", "/books")})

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
        from urllib.parse import urlsplit

        endpoint = urlsplit(request.url)
        if (
            endpoint.scheme != "https"
            or endpoint.hostname not in self.APPROVED_HOSTS
            or endpoint.port not in {None, 443}
        ):
            raise TransportError("endpoint_rejected")
        method = request.method.upper()
        if (
            method != "GET"
            and (method, endpoint.hostname, endpoint.path) not in self.READ_ONLY_POSTS
        ):
            raise TransportError("endpoint_rejected")
        if (request.body is not None) != (method == "POST"):
            raise TransportError("endpoint_rejected")
        headers = {
            key: value for key, value in request.headers.items() if key.lower() != "accept-encoding"
        }
        headers["Accept-Encoding"] = "identity"
        params = dict(request.params)
        if request.request_id == "odds-current":
            if not odds_api_key:
                raise TransportError("credential_missing")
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
                    follow_redirects=False,
                    **({"content": request.body} if request.body is not None else {}),
                )
            else:
                response = await self._sender.request(
                    request.method,
                    request.url,
                    params=params,
                    headers=headers,
                    timeout=self._timeout,
                    follow_redirects=False,
                    **({"content": request.body} if request.body is not None else {}),
                )
        except httpx.TimeoutException as exc:
            category = {
                httpx.ConnectTimeout: "connection_timeout",
                httpx.ReadTimeout: "read_timeout",
                httpx.WriteTimeout: "write_timeout",
                httpx.PoolTimeout: "pool_timeout",
            }.get(type(exc), "connection_timeout")
            raise TransportError(category) from None
        except TimeoutError:
            raise TransportError("connection_timeout") from None
        except httpx.HTTPError as exc:
            raise TransportError(_transport_category(exc)) from None
        finished = datetime.now(UTC)
        response_url = redact_url(str(response.url))
        response_endpoint = urlsplit(response_url)
        if (
            response_endpoint.scheme != "https"
            or response_endpoint.hostname not in self.APPROVED_HOSTS
            or response_endpoint.port not in {None, 443}
        ):
            raise TransportError("redirect_rejected")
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
            response_url,
            safe_headers,
            response.content,
            response.headers.get("content-encoding"),
        )
        return TransportResult(raw, max(0, int((finished - started).total_seconds() * 1000)))


def _transport_category(error: httpx.HTTPError) -> str:
    """Classify from exception types/errno only; never inspect the exception message."""
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and current not in chain:
        chain.append(current)
        current = current.__cause__ or current.__context__

    if isinstance(error, httpx.ProxyError) or any(
        type(item).__name__ in {"ProxyError", "ProxyConnectionError"} for item in chain
    ):
        return "proxy_failure"
    if any(isinstance(item, httpx.ConnectError) for item in chain):
        if any(
            type(item).__name__ in {"SSLCertVerificationError", "CertificateError"}
            for item in chain
        ):
            return "tls_certificate_failure"
        if any(type(item).__name__ == "gaierror" for item in chain):
            return "dns_failure"
        if any(getattr(item, "errno", None) in {61, 111, 10061} for item in chain):
            return "connection_refused"
        return "connect_failure"
    if any(
        type(item).__name__ in {"SSLCertVerificationError", "CertificateError"} for item in chain
    ):
        return "tls_certificate_failure"
    if any(type(item).__name__ == "gaierror" for item in chain):
        return "dns_failure"
    return "transport_failure"
