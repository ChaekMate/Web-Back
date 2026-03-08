"""Application security middlewares."""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Deque
from urllib.parse import urlparse

from fastapi import Request, status
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.services.audit_service import record_request_audit_log


_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = (request.headers.get(settings.REQUEST_ID_HEADER_NAME) or uuid.uuid4().hex).strip() or uuid.uuid4().hex
        request.state.request_id = request_id
        request.state.tenant_id = getattr(request.state, "tenant_id", settings.DEFAULT_TENANT_ID)
        response = await call_next(request)
        response.headers[settings.REQUEST_ID_HEADER_NAME] = request_id
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > settings.MAX_REQUEST_BODY_SIZE:
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={"detail": "요청 본문이 너무 큽니다."},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "잘못된 요청입니다."},
                )
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")

        content_type = (response.headers.get("content-type") or "").lower()
        is_public_asset = request.url.path.startswith("/static/") or content_type.startswith(
            ("image/", "video/", "audio/", "font/")
        )
        response.headers.setdefault(
            "Cross-Origin-Resource-Policy",
            "cross-origin" if is_public_asset else "same-origin",
        )

        if "text/html" in content_type:
            response.headers.setdefault("Content-Security-Policy", settings.csp_policy)

        if settings.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")

        if request.url.path.startswith(f"{settings.API_V1_PREFIX}/auth"):
            response.headers.setdefault("Cache-Control", "no-store")

        return response


class CSRFMiddleware(BaseHTTPMiddleware):
    def _allowed_origin(self, raw_origin: str | None) -> bool:
        if not raw_origin:
            return False
        try:
            parsed = urlparse(raw_origin)
            origin = f"{parsed.scheme}://{parsed.netloc}"
        except Exception:
            return False
        allowed = set(settings.CORS_ORIGINS)
        allowed.add(settings.frontend_origin)
        return origin in allowed

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method in _SAFE_METHODS or not path.startswith(settings.API_V1_PREFIX):
            return await call_next(request)

        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin:
            if not self._allowed_origin(origin):
                return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "요청 출처를 확인할 수 없습니다."})
        elif referer:
            if not self._allowed_origin(referer):
                return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "요청 출처를 확인할 수 없습니다."})

        authorization = request.headers.get("authorization")
        has_session_cookie = bool(
            request.cookies.get(settings.ACCESS_COOKIE_NAME)
            or request.cookies.get(settings.REFRESH_COOKIE_NAME)
        )
        is_cookie_session_request = has_session_cookie and not authorization
        requires_double_submit = has_session_cookie and (
            path in {
                f"{settings.API_V1_PREFIX}/auth/refresh",
                f"{settings.API_V1_PREFIX}/auth/logout",
            }
            or is_cookie_session_request
        )

        if requires_double_submit:
            csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME)
            csrf_header = request.headers.get(settings.CSRF_HEADER_NAME)
            if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
                return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "CSRF 검증에 실패했습니다."})

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    _store: dict[str, Deque[float]] = defaultdict(deque)
    _lock = threading.Lock()

    def _limit_tuple(self, request: Request) -> tuple[int, int, str]:
        path = request.url.path
        if path.startswith(f"{settings.API_V1_PREFIX}/auth"):
            return settings.AUTH_BRUTE_FORCE_MAX_ATTEMPTS, settings.AUTH_BRUTE_FORCE_WINDOW_SECONDS, f"auth:{path}"
        return settings.RATE_LIMIT_REQUESTS, settings.RATE_LIMIT_WINDOW_SECONDS, f"global:{request.method}:{path}"

    def _client_key(self, request: Request, bucket: str) -> str:
        forwarded_for = request.headers.get("x-forwarded-for")
        ip = (forwarded_for.split(",")[0] if forwarded_for else None) or (request.client.host if request.client else "unknown")
        return f"{bucket}:{ip}"

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith(settings.API_V1_PREFIX):
            return await call_next(request)

        limit, window_seconds, bucket = self._limit_tuple(request)
        key = self._client_key(request, bucket)
        now = time.monotonic()

        with self._lock:
            queue = self._store[key]
            while queue and queue[0] <= now - window_seconds:
                queue.popleft()
            if len(queue) >= limit:
                retry_after = max(1, int(window_seconds - (now - queue[0])))
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={"detail": "요청이 너무 많습니다. 잠시 후 다시 시도해주세요."},
                    headers={"Retry-After": str(retry_after)},
                )
            queue.append(now)

        return await call_next(request)


class AuditLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        try:
            record_request_audit_log(request, response.status_code)
        except Exception:
            pass
        return response
