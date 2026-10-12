"""One-shot, fixture-only raw capture and derivation pipeline for local process tests.

The plan contains database IDs for controlled synthetic provider/venue/mapping rows and base64
captured response bytes. It has no transport implementation and can never make network calls.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path

import psycopg

from app.ingest.derivation import (
    ParsedResponse,
    derive_enumerated_market,
    parse_retained_response,
    record_response_enumeration,
)
from app.ingest.payload_store import PayloadStore
from app.ingest.protocol import AdapterContext, RawResponse
from app.ingest.synthetic_adapters import SyntheticAlphaAdapter, SyntheticBetaAdapter
from app.ingest.synthetic_capture import capture_fixture_session

ADAPTERS = {"alpha": SyntheticAlphaAdapter, "beta": SyntheticBetaAdapter}


def run_synthetic_plan(database_url: str, blob_uri: str, plan_path: str) -> int:
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    session_id = int(plan["session_id"])
    derivation_version = int(plan.get("derivation_version", 1))
    mapping_version = int(plan["mapping_version"])
    transform_version = int(plan.get("transform_version", 1))
    parser_version = int(plan.get("parser_version", 1))
    store = PayloadStore.from_uri(blob_uri)
    captured_by_venue = []

    with psycopg.connect(database_url, autocommit=True) as conn:
        captures = plan["captures"]
        if not captures:
            raise ValueError("synthetic plan needs at least one venue capture")
        attempt_ceiling = sum(
            len(ADAPTERS[item["adapter"]]().request_plan(AdapterContext(**item["context"])))
            for item in captures
        )
        for index, item in enumerate(captures):
            adapter_type = ADAPTERS[item["adapter"]]
            adapter = adapter_type()
            context = AdapterContext(
                sport=item["context"]["sport"],
                competition=item["context"]["competition"],
                event_id=item["context"].get("event_id"),
                cursor=item["context"].get("cursor"),
            )
            requests = tuple(adapter.request_plan(context))
            raw_responses = {}
            for request in requests:
                value = item["responses"][request.request_id]
                received_at = datetime.fromisoformat(value["received_at"])
                if received_at.tzinfo is None or received_at.utcoffset() is None:
                    raise ValueError("synthetic fixture received_at must include a timezone")
                raw_responses[request.request_id] = RawResponse(
                    status=int(value["status"]),
                    received_at=received_at,
                    response_url=request.url,
                    headers={},
                    body=base64.b64decode(value["body_base64"], validate=True),
                    content_encoding=value.get("content_encoding"),
                )
            captured = capture_fixture_session(
                conn,
                store,
                session_id=session_id,
                provider_id=int(item["provider_id"]),
                venue_id=int(item["venue_id"]),
                adapter=adapter,
                context=context,
                responses=raw_responses,
                seal_session=index == len(captures) - 1,
                session_attempt_ceiling=attempt_ceiling,
            )
            captured_by_venue.append((adapter, captured))

        derivation_id = conn.execute(
            "INSERT INTO session_derivations "
            "(session_id,derivation_version,mode,mapping_version,transform_version,state,started_at) "
            "VALUES (%s,%s,'batch',%s,%s,'building',now()) RETURNING id",
            (session_id, derivation_version, mapping_version, transform_version),
        ).fetchone()[0]

        for adapter, captured_responses in captured_by_venue:
            for captured in captured_responses:
                response_row = conn.execute(
                    "SELECT received_at,payload_ref,content_encoding FROM poll_responses WHERE id=%s",
                    (captured.response_id,),
                ).fetchone()
                received_at, payload_ref, encoding = response_row
                response = RawResponse(
                    status=captured.status,
                    received_at=received_at,
                    response_url=captured.request.url,
                    headers={},
                    body=store.read(payload_ref),
                    content_encoding=encoding,
                )
                parsed = parse_retained_response(adapter, captured.request, response)
                status = parsed.status
                exclusion = parsed.exclusion_reason
                if status == "excluded" and exclusion == "malformed_payload":
                    # Malformed retained artefacts remain raw evidence and are excluded, never
                    # rewritten. Continue accounting other fixture responses in this session.
                    pass
                parsed_response = ParsedResponse(status, exclusion, parsed.markets)
                record_response_enumeration(
                    conn,
                    derivation_id=derivation_id,
                    session_id=session_id,
                    response_id=captured.response_id,
                    venue_id=int(
                        conn.execute(
                            "SELECT venue_id FROM poll_responses WHERE id=%s",
                            (captured.response_id,),
                        ).fetchone()[0]
                    ),
                    parser_version=parser_version,
                    parsed=parsed_response,
                    processed_at=datetime.now(received_at.tzinfo),
                )
                for market in parsed.markets:
                    derive_enumerated_market(
                        conn,
                        derivation_id=derivation_id,
                        session_id=session_id,
                        response_id=captured.response_id,
                        venue_id=int(
                            conn.execute(
                                "SELECT venue_id FROM poll_responses WHERE id=%s",
                                (captured.response_id,),
                            ).fetchone()[0]
                        ),
                        market=market,
                        mapping_version=mapping_version,
                        transform_version=transform_version,
                        received_at=received_at,
                        processed_at=datetime.now(received_at.tzinfo),
                    )
        conn.execute(
            "UPDATE session_derivations SET state='complete',settled_at=now() WHERE id=%s",
            (derivation_id,),
        )
    return derivation_id
