"""RFC 7807 problem+json error contract (P2.11, design §4.8).

Every non-2xx response is ``application/problem+json``:

    {
      "type": "https://finanalyzer2.dev/errors/provider-unavailable",
      "title": "Data source temporarily unavailable",
      "detail": "<user-safe message>",
      "status": 503,
      "correlation_id": "01JGQ9..."
    }

Rules (working agreement §2 + design §4.8):

- ``detail`` is always user-safe — stack traces, SQL, and provider
  internals go to the structured log only.
- The typed exception hierarchy maps to stable problem ``type``s.
- ``X-Correlation-ID`` is set on every response (2xx included) and bound
  into the structlog context so logs are greppable by the ID shown to the
  user.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger
from app.ingestion.base import NoDataError, ProviderError, RateLimitError

logger = get_logger(__name__)

_ERRORS_BASE = "https://finanalyzer2.dev/errors/"

# Exception class → (problem type slug, title, HTTP status).
_ERROR_MAP: list[tuple[type[Exception], str, str, int]] = [
    (
        RateLimitError,
        "rate-limited",
        "Too many requests to the data source",
        status.HTTP_429_TOO_MANY_REQUESTS,
    ),
    (
        NoDataError,
        "no-data",
        "No data available for this request",
        status.HTTP_404_NOT_FOUND,
    ),
    (
        ProviderError,
        "provider-unavailable",
        "Data source temporarily unavailable",
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ),
]


def correlation_id_from(request: Request) -> str:
    """The request's correlation ID (set by the middleware)."""
    return getattr(request.state, "correlation_id", "") or uuid.uuid4().hex[:16]


def problem_response(
    request: Request,
    *,
    type_slug: str,
    title: str,
    detail: str,
    status_code: int,
    headers: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    """Build a conforming problem+json response.

    The ``X-Correlation-ID`` header itself is injected by the middleware
    for every response; the ID also appears in the body for support.
    """
    correlation_id = correlation_id_from(request)
    body: dict[str, Any] = {
        "type": f"{_ERRORS_BASE}{type_slug}",
        "title": title,
        "detail": detail,
        "status": status_code,
        "correlation_id": correlation_id,
        **(extra or {}),
    }
    return JSONResponse(
        status_code=status_code,
        content=body,
        media_type="application/problem+json",
        headers=headers,
    )


def _user_safe_detail(exc: Exception, fallback: str) -> str:
    """A user-safe detail: never the raw exception text for unknown errors."""
    if isinstance(exc, (ProviderError, NoDataError, RateLimitError)):
        # Typed provider errors carry curated messages (no secrets), but
        # strip anything that looks like internals (paths, SQL keywords).
        text = str(exc)
        if any(needle in text.lower() for needle in ("select ", "insert ", "traceback")):
            return fallback
        return text
    return fallback


def install_error_handlers(app: FastAPI) -> None:
    """Register the RFC 7807 exception handlers on the app."""

    @app.exception_handler(ProviderError)
    async def handle_provider_error(request: Request, exc: ProviderError) -> JSONResponse:
        for exc_type, slug, title, status_code in _ERROR_MAP:
            if isinstance(exc, exc_type):
                logger.warning(
                    "problem_response",
                    type=slug,
                    status=status_code,
                    error=str(exc),
                )
                return problem_response(
                    request,
                    type_slug=slug,
                    title=title,
                    detail=_user_safe_detail(exc, title),
                    status_code=status_code,
                )
        # Unreachable: ProviderError is the last entry's base.
        return problem_response(  # pragma: no cover
            request,
            type_slug="provider-unavailable",
            title="Data source temporarily unavailable",
            detail="A data source is temporarily unavailable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """422 with field-level messages; the input is never echoed raw."""
        fields = [
            {
                "field": ".".join(str(part) for part in error.get("loc", [])[1:]),
                "issue": error.get("msg", "invalid value"),
            }
            for error in exc.errors()
        ]
        logger.info("problem_response", type="invalid-input", status=422, fields=fields)
        return problem_response(
            request,
            type_slug="invalid-input",
            title="Invalid request",
            detail="One or more request parameters are invalid.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            extra={"fields": fields},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """404/405 etc. as problem+json with a stable type per status."""
        slug_by_status = {
            status.HTTP_404_NOT_FOUND: "not-found",
            status.HTTP_405_METHOD_NOT_ALLOWED: "method-not-allowed",
        }
        slug = slug_by_status.get(exc.status_code, "http-error")
        title = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return problem_response(
            request,
            type_slug=slug,
            title=title,
            detail=title,
            status_code=exc.status_code,
        )

    # Unhandled exceptions are answered by CorrelationIdMiddleware: Starlette runs an
    # ``Exception`` handler outside every user middleware, where the request's
    # correlation ID and log context are already gone.


class CorrelationIdMiddleware:
    """Sets a per-request correlation ID on state, headers, and log context.

    Pure ASGI middleware (no BaseHTTPMiddleware task-spawning overhead):
    the ID is bound into structlog's contextvars so every log line for the
    request carries it, and echoed on the response header.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        correlation_id = uuid.uuid4().hex[:16]
        scope.setdefault("state", {})
        scope["state"]["correlation_id"] = correlation_id

        import structlog

        structlog.contextvars.bind_contextvars(correlation_id=correlation_id)

        async def send_with_header(message: Any) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-correlation-id", correlation_id.encode()))
                message = {**message, "headers": headers}
            await send(message)

        started = False

        async def send_tracking(message: Any) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send_with_header(message)

        try:
            await self.app(scope, receive, send_tracking)
        except Exception:
            # 500: generic user-safe body; the real error goes to the log with the same ID.
            logger.exception("unhandled_exception", path=scope.get("path", ""))
            if started:
                raise
            await _internal_error_response(correlation_id)(scope, receive, send_with_header)
        finally:
            structlog.contextvars.unbind_contextvars("correlation_id")


def _internal_error_response(correlation_id: str) -> JSONResponse:
    """The problem+json 500 body (never the exception text)."""
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "type": f"{_ERRORS_BASE}internal-error",
            "title": "Something went wrong",
            "detail": (
                "An unexpected error occurred. The correlation ID below helps "
                "support locate the issue."
            ),
            "status": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "correlation_id": correlation_id,
        },
        media_type="application/problem+json",
    )
