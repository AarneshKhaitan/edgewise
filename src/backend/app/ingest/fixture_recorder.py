"""Serialize a request/response exchange for repeatable parsing.

Only request metadata is redacted. Response bytes are base64 encoded without decoding or
rewriting, preserving the exact retained artefact and its digest.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from app.core.logging import REDACTED, redact
from app.ingest.capture import digest_request, redact_url
from app.ingest.protocol import RawResponse, RequestSpec

_CREDENTIAL_PATTERNS = (
    re.compile(
        r"(?i)(?:api[_-]?key|access[_-]?token|authorization|password|secret)\s*[:=]\s*[^\s,]+"
    ),
    re.compile(r"(?i)bearer\s+[a-z0-9._~+/-]+=*"),
)


def fixture_document(request: RequestSpec, response: RawResponse) -> dict[str, Any]:
    request_metadata = {
        "id": request.request_id,
        "kind": request.kind,
        "method": request.method.upper(),
        "url": redact_url(request.url),
        "headers": redact(dict(request.headers)),
        "params": redact(dict(request.params)),
    }
    digest = digest_request(
        request.method,
        request.url,
        headers=request.headers,
        params=request.params,
    )
    return {
        "request": request_metadata,
        "request_sha256": digest.hex(),
        "response": {
            "status": response.status,
            "received_at": response.received_at.isoformat(),
            "url": redact_url(response.response_url),
            "headers": dict(response.headers),
            "content_encoding": response.content_encoding,
            "body_sha256": hashlib.sha256(response.body).hexdigest(),
            "body_base64": base64.b64encode(response.body).decode("ascii"),
        },
    }


def write_fixture(path: str | Path, request: RequestSpec, response: RawResponse) -> None:
    document = fixture_document(request, response)
    rendered = json.dumps(document, sort_keys=True, indent=2) + "\n"
    request_metadata = document["request"]
    values = [
        str(value)
        for section in (request_metadata["headers"], request_metadata["params"])
        for value in section.values()
        if value != REDACTED
    ]
    values.extend(
        value
        for key, value in parse_qsl(urlsplit(request_metadata["url"]).query, keep_blank_values=True)
        if value != REDACTED
    )
    findings = [
        pattern.pattern
        for pattern in _CREDENTIAL_PATTERNS
        if any(pattern.search(value) for value in values)
    ]
    if findings:
        raise ValueError("fixture metadata contains credential-like material")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rendered, encoding="utf-8", newline="\n")


def read_fixture(path: str | Path) -> tuple[RequestSpec, RawResponse]:
    """Load a previously recorded fixture; the body is restored byte-for-byte."""
    from datetime import datetime

    document = json.loads(Path(path).read_text(encoding="utf-8"))
    request_data = document["request"]
    response_data = document["response"]
    request = RequestSpec(
        request_id=request_data["id"],
        kind=request_data["kind"],
        method=request_data["method"],
        url=request_data["url"],
        headers=request_data["headers"],
        params=request_data["params"],
    )
    request_digest = digest_request(
        request.method,
        request.url,
        headers=request.headers,
        params=request.params,
    ).hex()
    if request_digest != document["request_sha256"]:
        raise ValueError("fixture request metadata does not match its recorded SHA-256")
    response = RawResponse(
        status=int(response_data["status"]),
        received_at=datetime.fromisoformat(response_data["received_at"]),
        response_url=response_data["url"],
        headers=response_data["headers"],
        body=base64.b64decode(response_data["body_base64"], validate=True),
        content_encoding=response_data["content_encoding"],
    )
    if hashlib.sha256(response.body).hexdigest() != response_data["body_sha256"]:
        raise ValueError("fixture response body does not match its recorded SHA-256")
    return request, response
