"""GET /api/sessions and /api/sessions/{id}. Read-only: no route here can open, close or seal a
session; the state machine belongs to the storage layer (migration 0004)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import Dependencies, get_dependencies, get_provisioned
from app.api.errors import not_found
from app.api.meta import response_metadata
from app.api.pagination import decode_cursor, encode_cursor, parse_limit, parse_query, scope_of
from app.api.readers import SESSION_ORDERING

router = APIRouter(dependencies=[Depends(get_provisioned)])

SESSION_PARAMS = {"cursor", "limit"}


@router.get("/api/sessions")
async def list_sessions(request: Request, deps: Dependencies = Depends(get_dependencies)):
    params = parse_query(request.query_params, SESSION_PARAMS)
    limit = parse_limit(params.get("limit"))
    reader = deps.sessions
    scope = scope_of(SESSION_ORDERING, {})
    after = decode_cursor(params["cursor"], scope, reader.epoch) if "cursor" in params else None

    page = await reader.page(after=after, limit=limit)
    return {
        "metadata": response_metadata(deps.clock),
        "items": page.items,
        "next_cursor": encode_cursor(scope, reader.epoch, page.next_key) if page.next_key else None,
    }


@router.get("/api/sessions/{id}")
async def get_session(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    detail = await deps.sessions.get(request.path_params["id"])
    if detail is None:
        raise not_found()
    return {"metadata": response_metadata(deps.clock), **detail}
