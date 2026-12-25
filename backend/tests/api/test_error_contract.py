"""RFC 7807 error contract tests (P2.11, design §4.8).

Every non-2xx response is ``application/problem+json`` with a user-safe
detail, a typed error ``type``, and a correlation ID that also appears in
the structured logs.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

import pytest
from app.ingestion.base import ProviderError
from app.main import create_app
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class SettingsStub:
    database_url: str = ""
    cors_origins: list[str] = ["http://localhost:5173"]
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    narrative_llm_enabled: bool = False
    finnhub_api_key: str = ""
    fred_api_key: str = ""
    log_level: str = "INFO"


@pytest.fixture
def client(db_session: AsyncSession) -> TestClient:
    """TestClient over a fresh app with a probe route raising each error.

    The ``get_db_session`` dependency is overridden (as in the shared
    tests/api/conftest.py fixture) so DB-backed routers like /ranking do
    not attempt real settings/engine construction inside these tests.
    """
    from app.api.deps import get_db_session

    async def override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app = create_app(SettingsStub())
    app.dependency_overrides[get_db_session] = override_session

    @app.get("/_probe/provider-error")
    async def probe_provider() -> dict[str, str]:
        raise ProviderError("edgar: HTTP 503 for /files/company_tickers.json")

    @app.get("/_probe/unhandled")
    async def probe_unhandled() -> dict[str, str]:
        raise RuntimeError("SELECT * FROM secret_table; stack trace here")

    return TestClient(app, raise_server_exceptions=False)


def test_errors_are_problem_json(client: TestClient) -> None:
    """404/422/500/503 all return the problem+json content type and shape."""
    cases = [
        (client.get("/api/v1/nonexistent"), 404),
        (client.get("/api/v1/ranking", params={"page": 0}), 422),
        (client.get("/_probe/unhandled"), 500),
        (client.get("/_probe/provider-error"), 503),
    ]
    for response, expected_status in cases:
        assert response.status_code == expected_status
        assert response.headers["content-type"].startswith("application/problem+json")
        payload = response.json()
        for field in ("type", "title", "detail", "status", "correlation_id"):
            assert field in payload, f"{expected_status}: missing {field}"
        assert payload["status"] == expected_status
        assert payload["type"].startswith("https://finanalyzer2.dev/errors/")


def test_detail_is_user_safe(client: TestClient) -> None:
    """No stack traces, SQL, or provider internals in any error response."""
    probes = [
        client.get("/_probe/unhandled"),
        client.get("/_probe/provider-error"),
        client.get("/api/v1/nonexistent"),
    ]
    forbidden = ["stack trace", "SELECT *", "secret_table", "RuntimeError", "Traceback"]
    for response in probes:
        body = response.text.lower()
        for needle in forbidden:
            assert needle.lower() not in body, f"leaked {needle!r} in {response.status_code}"


def test_error_type_maps_to_exception_class(client: TestClient) -> None:
    """A ProviderError maps to the documented provider-unavailable type."""
    response = client.get("/_probe/provider-error")
    payload: dict[str, Any] = response.json()
    assert payload["type"] == "https://finanalyzer2.dev/errors/provider-unavailable"
    assert payload["title"] == "Data source temporarily unavailable"
    assert response.status_code == 503


def test_correlation_id_set_on_every_response(client: TestClient) -> None:
    """Every response (2xx included) carries X-Correlation-ID."""
    for path in ("/healthz", "/api/v1/nonexistent", "/_probe/provider-error", "/_probe/unhandled"):
        response = client.get(path)
        correlation_id = response.headers.get("x-correlation-id")
        assert correlation_id, f"{path} missing X-Correlation-ID"
        assert 8 <= len(correlation_id) <= 64


def test_correlation_id_in_problem_body_matches_header(client: TestClient) -> None:
    """The correlation_id in the problem body matches the header."""
    response = client.get("/_probe/provider-error")
    assert response.json()["correlation_id"] == response.headers["x-correlation-id"]


def test_correlation_id_in_structured_logs(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """The correlation ID appears in the structured JSON log output."""
    from app.core.logging import configure_logging

    configure_logging("INFO")
    response = client.get("/_probe/provider-error")
    correlation_id = response.headers["x-correlation-id"]
    # structlog renders to stdout as JSON lines (configure_logging binds
    # basicConfig to sys.stdout); the ID must appear in the emitted JSON.
    captured = capsys.readouterr().out
    assert correlation_id in captured


def test_validation_errors_are_problem_json(client: TestClient) -> None:
    """FastAPI's RequestValidationError is converted to problem+json."""
    response = client.get("/api/v1/ranking", params={"page_size": 5000})
    assert response.status_code == 422
    payload = response.json()
    assert payload["type"] == "https://finanalyzer2.dev/errors/invalid-input"
    assert payload["status"] == 422


def test_unhandled_error_body_id_matches_header_and_log(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    """A 500 is the case support needs the ID for: body, header and log must agree."""
    from app.core.logging import configure_logging

    configure_logging("INFO")
    response = client.get("/_probe/unhandled")

    assert response.status_code == 500
    correlation_id = response.headers.get("x-correlation-id")
    assert correlation_id
    assert response.json()["correlation_id"] == correlation_id
    log = capsys.readouterr().out
    assert "unhandled_exception" in log
    assert correlation_id in log
    assert "secret_table" not in response.text


def test_validation_errors_list_the_offending_fields(client: TestClient) -> None:
    response = client.get("/api/v1/ranking", params={"page_size": 5000})

    fields = response.json()["fields"]
    assert [f["field"] for f in fields] == ["page_size"]
    assert "5000" not in response.text  # the input is never echoed
