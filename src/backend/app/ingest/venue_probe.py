"""Venue reachability probes between sessions (WAVE-04-ACCEPTANCE revision 2.14 row 9).

One GET to each venue's public status endpoint, TLS verified, no key sent, no market data requested
and no response body kept: only whether it answered, its status code, the latency, and a fixed
failure kind. Run by the capture worker between sessions and only when the operator enabled live
capture, so a worker that may not call the venues never probes them either.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
import psycopg

STATUS_ENDPOINTS = {
    "polymarket": "https://clob.polymarket.com/",
    "kalshi": "https://external-api.kalshi.com/trade-api/v2/exchange/status",
}
TIMEOUT_SECONDS = 5.0
PROBE_EVERY_SECONDS = 30.0


@dataclass(frozen=True)
class ProbeResult:
    venue: str
    reachable: bool
    http_status: int | None
    failure: str | None
    latency_ms: int


def _failure(exc: Exception) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        text = str(exc).lower()
        return "tls_failure" if "certificate" in text or "ssl" in text else "connect_failure"
    return "transport_failure"


def probe(
    venue: str, client: httpx.Client, clock: Callable[[], float] = time.monotonic
) -> ProbeResult:
    started = clock()
    try:
        response = client.get(STATUS_ENDPOINTS[venue])
    except httpx.HTTPError as exc:
        elapsed = int((clock() - started) * 1000)
        return ProbeResult(venue, False, None, _failure(exc), elapsed)
    elapsed = int((clock() - started) * 1000)
    ok = 200 <= response.status_code < 300
    return ProbeResult(venue, ok, response.status_code, None if ok else "http_error", elapsed)


def record(conn: psycopg.Connection, result: ProbeResult) -> None:
    conn.execute(
        "SELECT record_venue_probe(%s, %s, %s, %s, %s)",
        (result.venue, result.reachable, result.http_status, result.failure, result.latency_ms),
    )


def probe_all(database_url: str, client: httpx.Client | None = None) -> list[ProbeResult]:
    url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False, verify=True)
    try:
        results = [probe(venue, client) for venue in STATUS_ENDPOINTS]
    finally:
        if own:
            client.close()
    with psycopg.connect(url, autocommit=True) as conn:
        for result in results:
            record(conn, result)
    return results
