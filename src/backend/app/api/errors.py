"""The one error envelope and the closed set of machine-readable codes (Record 2.3).

A client switching on prose is a client that breaks on a reworded message, so every error is
{"error": {"code", "message", "request_id"}} with `code` drawn from a closed set. Messages are
fixed text: they never carry a host, port, driver detail or the text of a caught exception.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import correlation_id, get_logger

log = get_logger("api.errors")

CODES = {
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "validation_failed": 422,
    "unknown_filter": 422,
    "invalid_cursor": 422,
    "limit_too_large": 422,
    "not_implemented": 501,
    "dependency_unavailable": 503,
}


class ApiError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.status = CODES[code]  # KeyError here is a programming error: the set is closed
        self.message = message


class ReaderUnavailable(Exception):
    """A reader could not reach a required dependency. The detail goes to the log, never the body."""


def unauthenticated(message: str = "Authentication required.") -> ApiError:
    return ApiError("unauthenticated", message)


def forbidden(message: str = "You do not have access.") -> ApiError:
    return ApiError("forbidden", message)


def not_found(message: str = "No such resource.") -> ApiError:
    return ApiError("not_found", message)


def conflict(message: str) -> ApiError:
    return ApiError("conflict", message)


def validation_failed(message: str = "The request is not valid.") -> ApiError:
    return ApiError("validation_failed", message)


def unknown_filter(name: str) -> ApiError:
    return ApiError("unknown_filter", f"Unknown filter: {name}.")


def invalid_cursor() -> ApiError:
    return ApiError("invalid_cursor", "The cursor is invalid or does not match this request.")


def limit_too_large(maximum: int) -> ApiError:
    return ApiError("limit_too_large", f"limit must be at most {maximum}.")


def not_implemented(
    message: str = "This operation is specified but not yet implemented.",
) -> ApiError:
    return ApiError("not_implemented", message)


def dependency_unavailable() -> ApiError:
    return ApiError("dependency_unavailable", "A required dependency is unavailable.")


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message, "request_id": correlation_id.get() or ""}}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message), status_code=exc.status)

    @app.exception_handler(ReaderUnavailable)
    async def _unavailable(_: Request, exc: ReaderUnavailable) -> JSONResponse:
        log.error("reader.unavailable", error_type=type(exc).__name__)  # detail stays in the log
        err = dependency_unavailable()
        return JSONResponse(error_body(err.code, err.message), status_code=err.status)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, __: RequestValidationError) -> JSONResponse:
        err = validation_failed()
        return JSONResponse(error_body(err.code, err.message), status_code=err.status)
