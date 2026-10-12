"""GET /api/me (UC14): the resolved analyst, as the server sees it.

A principal that authenticates but is not provisioned is `pending`. It gets an answer here --
that is how a client learns it is pending -- and is denied everything else (PROC-04, SEC-08).
Provisioning itself is Phase 10; this is only the shape.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.auth import Principal
from app.api.deps import get_principal
from app.api.pagination import parse_query

router = APIRouter()


@router.get("/api/me")
async def me(request: Request, principal: Principal = Depends(get_principal)):
    parse_query(request.query_params, set())
    if not principal.provisioned:
        return {"state": "pending", "user_id": None, "display_name": None, "privileged": False}
    return {
        "state": "provisioned",
        "user_id": principal.user_id,
        "display_name": principal.display_name,
        "privileged": principal.privileged,  # the server's view; never client-asserted (SEC-02)
    }
