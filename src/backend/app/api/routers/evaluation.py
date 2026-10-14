"""Wave 4's nine evaluation operations (record §8.1): runs (UC3), analytics (UC4), datasets (UC12).

Authentication runs first, as a router dependency, and only then is a body parsed, so an
unauthenticated caller learns nothing about what a valid request looks like. Datasets are
privileged (SEC-02, SEC-03). A write needs the principal to resolve to an active human analyst;
no row is 403 (revision 2.12, decision 3). Every write is one granted procedure behind
app/evaluation/commands.py; nothing here holds SQL.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.api.auth import Principal
from app.api.deps import Dependencies, get_dependencies, get_privileged, get_provisioned
from app.api.errors import (
    ApiError,
    dependency_unavailable,
    forbidden,
    not_found,
    validation_failed,
)
from app.api.meta import response_metadata
from app.api.pagination import decode_cursor, encode_cursor, parse_limit, parse_query, scope_of
from app.api.readers import CREATED_ORDERING
from app.evaluation.commands import Refused, StoreUnavailable

runs = APIRouter(dependencies=[Depends(get_provisioned)])
datasets = APIRouter(dependencies=[Depends(get_privileged)])

PAGE_PARAMS = {"cursor", "limit"}
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BacktestRequest(_Strict):
    dataset_id: Text
    note: str | None = None


class EvalCaseInput(_Strict):
    """B21: every IN-04 field. The labeller is the caller, never a client-asserted field."""

    discrepancy_id: Text
    reference: Literal[
        "information_driven", "liquidity_driven", "stale_pricing", "unresolved", "ambiguous"
    ]
    rationale: Text
    evidence_ref: Text
    labelled_at: datetime
    case_version: Text


class EvalDatasetCreate(_Strict):
    name: Text
    cases: list[EvalCaseInput] = Field(min_length=1)


class EvalDatasetFreeze(_Strict):
    confirm: Literal[True]
    expected_case_count: int = Field(ge=0)


async def _body(request: Request, model: type[_Strict]) -> _Strict:
    try:
        return model.model_validate_json(await request.body(), strict=False)
    except ValidationError:
        raise validation_failed() from None


async def _analyst(deps: Dependencies, principal: Principal) -> int:
    analyst = (
        await deps.evaluation.analyst(principal.user_id) if principal.user_id is not None else None
    )
    if analyst is None:
        raise forbidden()
    return analyst


def _command_error(exc: Exception) -> ApiError:
    if isinstance(exc, StoreUnavailable):
        return dependency_unavailable()
    assert isinstance(exc, Refused)
    code = {"validation": "validation_failed"}.get(exc.kind, exc.kind)
    return ApiError(code, exc.message)


async def _page(request: Request, deps: Dependencies, fetch) -> dict:
    params = parse_query(request.query_params, PAGE_PARAMS)
    limit = parse_limit(params.get("limit"))
    epoch = deps.evaluation.epoch
    scope = scope_of(CREATED_ORDERING, {"path": request.url.path})
    after = decode_cursor(params["cursor"], scope, epoch) if "cursor" in params else None
    page = await fetch(after=after, limit=limit)
    return {
        "metadata": response_metadata(deps.clock),
        "items": page.items,
        "next_cursor": encode_cursor(scope, epoch, page.next_key) if page.next_key else None,
    }


# --- runs (UC3) and analytics (UC4) ----------------------------------------------------------------------


@runs.get("/api/backtests")
async def list_backtests(request: Request, deps: Dependencies = Depends(get_dependencies)):
    return await _page(request, deps, deps.evaluation.backtests)


@runs.post("/api/backtests", status_code=202)
async def create_backtest(
    request: Request,
    deps: Dependencies = Depends(get_dependencies),
    principal: Principal = Depends(get_provisioned),
):
    parse_query(request.query_params, set())
    body = await _body(request, BacktestRequest)
    analyst = await _analyst(deps, principal)
    try:  # PROC-06 is checked by the procedure before anything is written or spent
        run_id = await deps.commands.create_backtest(analyst, body.dataset_id, body.note)
    except (Refused, StoreUnavailable) as exc:
        raise _command_error(exc) from None
    detail = await deps.evaluation.backtest(run_id)
    if detail is None:
        raise dependency_unavailable()
    return detail["backtest"]


@runs.get("/api/backtests/{id}")
async def get_backtest(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    detail = await deps.evaluation.backtest(request.path_params["id"])
    if detail is None:
        raise not_found()
    return {
        "metadata": response_metadata(
            deps.clock, run_id=detail["run_id"], manifest_ref=detail["manifest_ref"]
        ),
        "backtest": detail["backtest"],
        "failure_reason": detail["failure_reason"],
        "analytics": detail["analytics"],
        "cases": detail["cases"],
    }


@runs.get("/api/analytics")
async def get_analytics(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    result = await deps.evaluation.analytics()
    return {
        "metadata": response_metadata(
            deps.clock, run_id=result["run_id"], manifest_ref=result["manifest_ref"]
        ),
        "figures": result["figures"],
    }


# --- evaluation datasets (UC12), privileged --------------------------------------------------------------


# Revision 2.14, row 4: the LIST is open to any provisioned analyst so a backtest can be started by
# choosing a frozen dataset. It carries names, states, counts and digests only -- never a reference
# label. Detail, packet, create and freeze stay privileged.
@runs.get("/api/eval-datasets")
async def list_datasets(request: Request, deps: Dependencies = Depends(get_dependencies)):
    return await _page(request, deps, deps.evaluation.datasets)


@datasets.post("/api/eval-datasets")
async def create_dataset(
    request: Request,
    deps: Dependencies = Depends(get_dependencies),
    principal: Principal = Depends(get_privileged),
):
    parse_query(request.query_params, set())
    body = await _body(request, EvalDatasetCreate)
    analyst = await _analyst(deps, principal)
    cases = [c.model_dump(mode="json") for c in body.cases]
    try:
        dataset_id = await deps.commands.create_dataset(analyst, body.name, cases)
    except (Refused, StoreUnavailable) as exc:
        raise _command_error(exc) from None
    detail = await deps.evaluation.dataset(dataset_id)
    if detail is None:
        raise dependency_unavailable()
    return JSONResponse(detail["dataset"], status_code=201)


@datasets.get("/api/eval-datasets/{id}")
async def get_dataset(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    detail = await deps.evaluation.dataset(request.path_params["id"])
    if detail is None:
        raise not_found()
    return {"metadata": response_metadata(deps.clock), **detail}


@datasets.post("/api/eval-datasets/{id}/freeze")
async def freeze_dataset(
    request: Request,
    deps: Dependencies = Depends(get_dependencies),
    principal: Principal = Depends(get_privileged),
):
    parse_query(request.query_params, set())
    body = await _body(request, EvalDatasetFreeze)
    await _analyst(deps, principal)
    dataset_id = request.path_params["id"]
    try:
        await deps.commands.freeze_dataset(dataset_id, body.expected_case_count)
    except (Refused, StoreUnavailable) as exc:
        raise _command_error(exc) from None
    detail = await deps.evaluation.dataset(dataset_id)
    if detail is None:
        raise dependency_unavailable()
    return detail["dataset"]


@datasets.get("/api/eval-datasets/{id}/packet")
async def get_packet(request: Request, deps: Dependencies = Depends(get_dependencies)):
    parse_query(request.query_params, set())
    packet = await deps.evaluation.packet(request.path_params["id"])
    if packet is None:
        raise not_found()
    return {"metadata": response_metadata(deps.clock), **packet}
