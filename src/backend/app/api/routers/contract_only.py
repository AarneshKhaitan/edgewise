"""Operations the contract specifies but no wave has implemented yet.

They answer 501 not_implemented in the standard envelope rather than FastAPI's default 404, so a
client built against the contract sees the state the contract documents. They sit behind the same
authentication and privilege checks as the real routes: an unauthenticated caller learns nothing
about them, and a non-privileged one cannot tell privileged operations from absent ones (SEC-03).

Nothing here reads or writes anything. When a wave implements an operation it moves out of this
table; tests/api asserts the table plus the implemented routes equals the contract, so the two
cannot drift.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends

from app.api.auth import Principal
from app.api.deps import get_privileged, get_provisioned
from app.api.errors import not_implemented

router = APIRouter()

# (method, path, privileged, wave that implements it)
CONTRACT_ONLY: tuple[tuple[str, str, bool, str], ...] = (
    ("GET", "/api/backtests", False, "Wave 4"),
    ("POST", "/api/backtests", False, "Wave 4"),
    ("GET", "/api/backtests/{id}", False, "Wave 4"),
    ("GET", "/api/analytics", False, "Wave 4"),
    ("GET", "/api/exports/{run_id}.csv", False, "Wave 5"),
    ("GET", "/api/config", True, "Wave 5"),
    ("PUT", "/api/config", True, "Wave 5"),
    ("GET", "/api/prefs", False, "Wave 5"),
    ("PUT", "/api/prefs", False, "Wave 5"),
    ("GET", "/api/eval-datasets", True, "Wave 4"),
    ("POST", "/api/eval-datasets", True, "Wave 4"),
    ("GET", "/api/eval-datasets/{id}", True, "Wave 4"),
    ("POST", "/api/eval-datasets/{id}/freeze", True, "Wave 4"),
    ("GET", "/api/eval-datasets/{id}/packet", True, "Wave 4"),
)


def _stub(privileged: bool) -> Callable[..., Awaitable[None]]:
    guard = get_privileged if privileged else get_provisioned

    async def not_yet(_: Principal = Depends(guard)) -> None:
        raise not_implemented()

    return not_yet


for _method, _path, _privileged, _wave in CONTRACT_ONLY:
    router.add_api_route(
        _path, _stub(_privileged), methods=[_method], summary=f"Contract only ({_wave})"
    )
