"""Every 4xx and 5xx has the same body, so a client needs only one error parser:

{"error": {"code": "not_found", "message": "...", "request_id": "...", "fields": []}}
"""

from collections.abc import Mapping
from http import HTTPStatus

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

log = structlog.get_logger()


def _error_response(
    request: Request,
    status: int,
    message: str,
    fields: list[dict[str, str]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error = {
        "code": HTTPStatus(status).name.lower(),
        "message": message,
        "request_id": request.state.request_id,
        "fields": fields or [],
    }
    return JSONResponse({"error": error}, status_code=status, headers=headers)


async def _http_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    return _error_response(request, exc.status_code, str(exc.detail), headers=exc.headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # FastAPI's default body echoes the input back, which would include passwords.
    fields = [
        {"field": ".".join(str(part) for part in error["loc"][1:]), "message": error["msg"]}
        for error in exc.errors()
    ]
    return _error_response(request, 422, "Some fields are invalid.", fields)


async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    request_id = request.state.request_id
    log.error("unhandled_error", request_id=request_id, exc_info=exc)
    # Starlette sends this response from outside our middleware, so the header is set here.
    return _error_response(
        request, 500, "Something went wrong.", headers={"X-Request-ID": request_id}
    )


def add_error_handlers(app: FastAPI) -> None:
    # Starlette's HTTPException is the parent of FastAPI's, so unknown URLs are covered too.
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unexpected_error)
