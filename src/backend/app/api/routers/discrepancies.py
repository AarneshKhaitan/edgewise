"""GET /api/discrepancies (UC1) and /api/discrepancies/{id} (UC2). Read-only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import Dependencies, get_dependencies, get_provisioned
from app.api.errors import not_found, validation_failed
from app.api.meta import response_metadata
from app.api.pagination import (
    decode_cursor,
    encode_cursor,
    normalise_timestamp,
    parse_limit,
    parse_query,
    scope_of,
)
from app.api.readers import FEED_ORDERING, FeedFilters

router = APIRouter(dependencies=[Depends(get_provisioned)])  # authenticate before validating

FEED_PARAMS = {"event", "market", "from", "to", "cursor", "limit"}


def _text(params: dict[str, str], name: str) -> str | None:
    value = params.get(name)
    if value is not None and not value.strip():
        raise validation_failed(f"{name} must not be empty.")
    return value


def _feed_filters(params: dict[str, str]) -> FeedFilters:
    lower, upper = params.get("from"), params.get("to")
    filters = FeedFilters(
        event=_text(params, "event"),
        market=_text(params, "market"),
        from_=normalise_timestamp(lower) if lower is not None else None,
        to=normalise_timestamp(upper) if upper is not None else None,
    )
    if filters.from_ and filters.to and filters.from_ > filters.to:
        raise validation_failed("from must not be after to.")
    return filters


@router.get("/api/discrepancies")
async def list_discrepancies(request: Request, deps: Dependencies = Depends(get_dependencies)):
    params = parse_query(request.query_params, FEED_PARAMS)
    limit = parse_limit(params.get("limit"))
    filters = _feed_filters(params)
    reader = deps.discrepancies
    scope = scope_of(FEED_ORDERING, filters.as_scope())
    after = decode_cursor(params["cursor"], scope, reader.epoch) if "cursor" in params else None

    page = await reader.page(filters=filters, after=after, limit=limit)
    return {
        "metadata": response_metadata(deps.clock),
        "items": page.items,
        "next_cursor": encode_cursor(scope, reader.epoch, page.next_key) if page.next_key else None,
    }


@router.get("/api/discrepancies/{id}")
async def get_discrepancy(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    detail = await deps.discrepancies.get(request.path_params["id"])
    if detail is None:
        raise not_found()
    return {"metadata": response_metadata(deps.clock), **detail}
