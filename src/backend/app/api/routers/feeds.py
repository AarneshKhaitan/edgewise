"""GET /api/feeds/health (UC10). Read-only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import Dependencies, get_dependencies, get_provisioned
from app.api.meta import response_metadata
from app.api.pagination import parse_query

router = APIRouter(dependencies=[Depends(get_provisioned)])


@router.get("/api/feeds/health")
async def feeds_health(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    venues = await deps.feed_health.all_venues()
    return {"metadata": response_metadata(deps.clock), "venues": venues}
