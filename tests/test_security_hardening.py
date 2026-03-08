from __future__ import annotations

import uuid
from types import SimpleNamespace

import jwt
import pytest
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.http_client import SSRFProtectionError, validate_outbound_url
import app.core.middleware as security_middleware
from app.core.middleware import RateLimitMiddleware
from app.core.security import create_refresh_token, decode_token
from app.services.auth_service import AuthService
import main as main_module

app = main_module.app


TEST_WRITE_PATH = "/api/v1/security-test/write"
TEST_HTML_PATH = "/api/v1/security-test/page"
TEST_ERROR_PATH = "/api/v1/security-test/error"
TEST_PING_PATH = "/api/v1/security-test/ping"
ALLOWED_ORIGIN = settings.CORS_ORIGINS[0]


if not any(route.path == TEST_WRITE_PATH for route in app.routes):
    app.add_api_route(TEST_WRITE_PATH, lambda: {"ok": True}, methods=["POST"])
if not any(route.path == TEST_HTML_PATH for route in app.routes):
    app.add_api_route(TEST_HTML_PATH, lambda: HTMLResponse("<html><body>ok</body></html>"), methods=["GET"])
if not any(route.path == TEST_ERROR_PATH for route in app.routes):
    def _raise_error():
        raise RuntimeError("secret internal trace")
    app.add_api_route(TEST_ERROR_PATH, _raise_error, methods=["GET"])
if not any(route.path == TEST_PING_PATH for route in app.routes):
    app.add_api_route(TEST_PING_PATH, lambda: {"ok": True}, methods=["GET"])


@pytest.fixture(autouse=True)
def reset_rate_limiter():
    RateLimitMiddleware._store.clear()
    yield
    RateLimitMiddleware._store.clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main_module, "init_db", lambda: None)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def active_user():
    return SimpleNamespace(id=1, email=f"security-test-{uuid.uuid4().hex[:10]}@example.com", is_active=True)


def test_cors_preflight_allows_configured_origin(client: TestClient):
    response = client.options(
        "/api/v1/auth/me",
        headers={
            "Origin": ALLOWED_ORIGIN,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_security_headers_and_csp_on_html_route(client: TestClient):
    response = client.get(TEST_HTML_PATH)
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "Content-Security-Policy" in response.headers
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_csrf_blocks_cross_site_origin(client: TestClient):
    response = client.post(TEST_WRITE_PATH, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403


def test_csrf_requires_double_submit_for_cookie_session(client: TestClient):
    client.cookies.set(settings.ACCESS_COOKIE_NAME, "dummy-session-token")
    client.cookies.set(settings.CSRF_COOKIE_NAME, "csrf-token")

    blocked = client.post(TEST_WRITE_PATH, headers={"Origin": ALLOWED_ORIGIN})
    assert blocked.status_code == 403

    allowed = client.post(
        TEST_WRITE_PATH,
        headers={
            "Origin": ALLOWED_ORIGIN,
            settings.CSRF_HEADER_NAME: "csrf-token",
        },
    )
    assert allowed.status_code == 200


def test_rate_limit_returns_429(client: TestClient):
    original_limit = settings.RATE_LIMIT_REQUESTS
    original_window = settings.RATE_LIMIT_WINDOW_SECONDS
    settings.RATE_LIMIT_REQUESTS = 2
    settings.RATE_LIMIT_WINDOW_SECONDS = 60
    try:
        assert client.get(TEST_PING_PATH).status_code == 200
        assert client.get(TEST_PING_PATH).status_code == 200
        limited = client.get(TEST_PING_PATH)
        assert limited.status_code == 429
        assert limited.headers.get("retry-after")
    finally:
        settings.RATE_LIMIT_REQUESTS = original_limit
        settings.RATE_LIMIT_WINDOW_SECONDS = original_window


def test_refresh_sets_secure_cookie_flags(
    client: TestClient,
    active_user,
    monkeypatch: pytest.MonkeyPatch,
):
    original_secure = settings.COOKIE_SECURE
    settings.COOKIE_SECURE = True
    try:
        monkeypatch.setattr(AuthService, "get_user_by_email", lambda db, email: active_user)
        refresh_token = create_refresh_token({"sub": active_user.email})
        response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
            headers={"Origin": ALLOWED_ORIGIN},
        )
        assert response.status_code == 200
        set_cookie = response.headers.get("set-cookie", "")
        assert settings.ACCESS_COOKIE_NAME in set_cookie
        assert "HttpOnly" in set_cookie
        assert "Secure" in set_cookie
        assert f"SameSite={settings.COOKIE_SAMESITE}" in set_cookie
    finally:
        settings.COOKIE_SECURE = original_secure


def test_secret_rotation_accepts_fallback_key():
    original_secret = settings.SECRET_KEY
    original_fallbacks = list(settings.SECRET_KEY_FALLBACKS)
    fallback_key = "legacy-test-secret-key"
    settings.SECRET_KEY_FALLBACKS = [fallback_key]
    try:
        token = jwt.encode(
            {
                "sub": "fallback@example.com",
                "token_type": "access",
                "tenant_id": settings.DEFAULT_TENANT_ID,
            },
            fallback_key,
            algorithm=settings.ALGORITHM,
        )
        payload = decode_token(token, expected_token_type="access")
        assert payload["sub"] == "fallback@example.com"
    finally:
        settings.SECRET_KEY = original_secret
        settings.SECRET_KEY_FALLBACKS = original_fallbacks


def test_ssrf_protection_blocks_private_address_and_allows_google(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, port, type=None: [
            (None, None, None, None, ("127.0.0.1" if host == "127.0.0.1" else "8.8.8.8", port or 443))
        ],
    )

    with pytest.raises(SSRFProtectionError):
        validate_outbound_url("https://127.0.0.1/internal")

    allowed = validate_outbound_url("https://oauth2.googleapis.com/token", allowed_hosts={"oauth2.googleapis.com"})
    assert allowed == "https://oauth2.googleapis.com/token"


def test_audit_log_is_recorded(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    request_id = f"test-audit-{uuid.uuid4().hex}"
    captured: list[tuple[str, int]] = []

    def _capture(request, status_code):
        captured.append((request.headers.get(settings.REQUEST_ID_HEADER_NAME), status_code))

    monkeypatch.setattr(security_middleware, "record_request_audit_log", _capture)
    response = client.get(TEST_PING_PATH, headers={settings.REQUEST_ID_HEADER_NAME: request_id})
    assert response.status_code == 200
    assert captured == [(request_id, 200)]


def test_error_response_does_not_expose_internal_details(client: TestClient):
    response = client.get(TEST_ERROR_PATH)
    assert response.status_code == 500
    payload = response.json()
    assert payload["detail"] == "서버 오류가 발생했습니다. 잠시 후 다시 시도해주세요."
    assert "secret internal trace" not in response.text


def test_validation_error_is_generic(client: TestClient):
    response = client.post(
        "/api/v1/auth/social/complete",
        json={},
        headers={"Origin": ALLOWED_ORIGIN},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "유효하지 않은 요청입니다."
