"""GET and POST /api/capture-requests (revision 2.14 row 5).

Any provisioned analyst may see the queue; only an administrator may request a session. A request
records intent only: the capture worker runs it, and a live request calls the venues only on a
worker the operator started with live capture enabled.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from app.api.auth import Principal
from app.api.deps import Dependencies, get_dependencies, get_privileged, get_provisioned
from app.api.pagination import parse_query
from app.api.routers.evaluation import _analyst, _body, _command_error, _Strict
from app.evaluation.commands import Refused, StoreUnavailable

router = APIRouter(dependencies=[Depends(get_provisioned)])


class CaptureRequestCreate(_Strict):
    origin: Literal["live", "demo"]
    minutes: int = Field(ge=1, le=5)


@router.get("/api/capture-requests")
async def list_capture_requests(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    try:
        items = await deps.capture.recent()
    except StoreUnavailable as exc:
        raise _command_error(exc) from None
    return {"items": items}


@router.post("/api/capture-requests", status_code=202)
async def request_capture_session(
    request: Request,
    deps: Dependencies = Depends(get_dependencies),
    principal: Principal = Depends(get_privileged),
):
    parse_query(request.query_params, set())
    body = await _body(request, CaptureRequestCreate)
    analyst = await _analyst(deps, principal)
    try:
        return await deps.capture.request(analyst, body.origin, body.minutes)
    except (Refused, StoreUnavailable) as exc:
        raise _command_error(exc) from None
