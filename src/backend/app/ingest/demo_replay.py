"""The demo transport: venue bodies recorded in earlier live sessions, replayed without a network call.

A demo session (WAVE-04-ACCEPTANCE revision 2.14 row 6) runs the whole capture → derivation →
detector path, but each request is answered with a body EDGEWISE already retained for the same
request (same request digest) in a sealed **live** session, in recorded order and cycling. Only the
venues' own quote timestamps are moved to now, so the freshness policy judges the replay as it judged
the original. The session is planned with origin `demo`, and everything derived from it carries that
label to the API and the dashboard; it is never presented as a live capture.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime

import psycopg

from app.ingest.capture import digest_request
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import RawResponse, RequestSpec, TransportError


class NothingToReplay(Exception):
    """No sealed live session recorded a body for a request this session would make."""


def _digest(request: RequestSpec) -> bytes:
    return digest_request(
        request.method,
        request.url,
        headers=request.headers,
        params=request.params,
        body=request.body,
    )


def _refresh_timestamps(body: bytes, stamp: datetime) -> bytes:
    """Polymarket books carry their own millisecond `timestamp`; Kalshi books carry none."""
    try:
        parsed = json.loads(body)
    except ValueError:
        return body
    if not isinstance(parsed, list):
        return body
    millis = str(int(stamp.timestamp() * 1000))
    for book in parsed:
        if isinstance(book, dict) and "timestamp" in book:
            book["timestamp"] = millis
    return json.dumps(parsed).encode()


class DemoReplayTransport:
    def __init__(
        self,
        database_url: str,
        store: PayloadStore,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
        self._store = store
        self._now = now
        self._recorded: dict[bytes, list[tuple[str, str | None]]] = {}
        self._next: dict[bytes, int] = {}

    def _recordings(self, digest: bytes) -> list[tuple[str, str | None]]:
        if digest not in self._recorded:
            with psycopg.connect(self._url) as conn:
                self._recorded[digest] = [
                    (ref, encoding)
                    for ref, encoding in conn.execute(
                        "SELECT r.payload_ref, r.content_encoding FROM poll_responses r "
                        "JOIN poll_attempts a ON a.id = r.attempt_id "
                        "JOIN collection_sessions s ON s.id = r.session_id "
                        "WHERE s.origin = 'live' AND s.is_sealed AND a.request_digest = %s "
                        "ORDER BY r.id",
                        (digest,),
                    ).fetchall()
                ]
        return self._recorded[digest]

    def check(self, requests: Iterable[RequestSpec]) -> None:
        """Refuse before a session is planned if any request has nothing recorded to replay."""
        if any(not self._recordings(_digest(request)) for request in requests):
            raise NothingToReplay("no sealed live session recorded every request to replay")

    def send(self, request: RequestSpec) -> RawResponse:
        digest = _digest(request)
        recorded = self._recordings(digest)
        if not recorded:
            raise TransportError("endpoint_rejected")  # recorded as a failed attempt, never data
        index = self._next.get(digest, 0)
        self._next[digest] = index + 1
        ref, encoding = recorded[index % len(recorded)]
        stamp = self._now()
        body = _refresh_timestamps(self._store.read_decoded(ref, encoding), stamp)
        return RawResponse(200, stamp, request.url, {"content-type": "application/json"}, body)
