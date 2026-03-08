"""
보안 관련 유틸리티
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import secrets
import uuid

import bcrypt
from fastapi import Request, Response
import jwt
from jwt import PyJWTError as JWTError

from app.core.config import settings


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def get_password_hash(password: str) -> str:
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_token(token: str | None) -> str:
    raw = (token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    return raw


def create_token(
    data: dict[str, Any],
    *,
    token_type: str,
    expires_delta: timedelta,
) -> str:
    issued_at = _now_utc()
    payload = data.copy()
    payload.setdefault("tenant_id", settings.DEFAULT_TENANT_ID)
    payload.update(
        {
            "exp": issued_at + expires_delta,
            "iat": int(issued_at.timestamp()),
            "jti": uuid.uuid4().hex,
            "token_type": token_type,
        }
    )
    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
        headers={"kid": settings.JWT_ACTIVE_KID},
    )


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    return create_token(
        data,
        token_type="access",
        expires_delta=expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def create_refresh_token(data: dict[str, Any]) -> str:
    return create_token(
        data,
        token_type="refresh",
        expires_delta=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


def decode_token(token: str, *, expected_token_type: str | None = None) -> dict[str, Any]:
    normalized = _normalize_token(token)
    if not normalized:
        raise JWTError("empty token")

    last_error: Exception | None = None
    for key in settings.all_jwt_keys:
        try:
            payload = jwt.decode(normalized, key, algorithms=[settings.ALGORITHM])
            token_type = str(payload.get("token_type") or payload.get("type") or "").strip().lower()
            if expected_token_type and token_type != expected_token_type:
                raise JWTError("invalid token type")
            return payload
        except JWTError as error:
            last_error = error
            continue

    if last_error:
        raise last_error
    raise JWTError("token decode failed")


def decode_access_token(token: str) -> Optional[dict[str, Any]]:
    try:
        return decode_token(token, expected_token_type="access")
    except JWTError:
        return None


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(settings.CSRF_TOKEN_BYTES)


def _build_cookie_kwargs(max_age: int | None = None, httponly: bool = True) -> dict[str, Any]:
    return {
        "httponly": httponly,
        "secure": settings.COOKIE_SECURE,
        "samesite": settings.COOKIE_SAMESITE,
        "domain": settings.COOKIE_DOMAIN,
        "path": "/",
        "max_age": max_age,
    }


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str | None = None,
) -> str:
    csrf = csrf_token or generate_csrf_token()
    response.set_cookie(
        settings.ACCESS_COOKIE_NAME,
        access_token,
        **_build_cookie_kwargs(max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60),
    )
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        refresh_token,
        **_build_cookie_kwargs(max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60),
    )
    response.set_cookie(
        settings.CSRF_COOKIE_NAME,
        csrf,
        **_build_cookie_kwargs(max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60, httponly=False),
    )
    return csrf


def clear_auth_cookies(response: Response) -> None:
    for name in (settings.ACCESS_COOKIE_NAME, settings.REFRESH_COOKIE_NAME, settings.CSRF_COOKIE_NAME):
        response.delete_cookie(
            name,
            domain=settings.COOKIE_DOMAIN,
            path="/",
            secure=settings.COOKIE_SECURE,
            samesite=settings.COOKIE_SAMESITE,
        )


def set_oauth_state_cookie(response: Response, provider: str, state: str) -> None:
    response.set_cookie(
        f"{settings.OAUTH_STATE_COOKIE_PREFIX}_{provider}",
        state,
        **_build_cookie_kwargs(max_age=600, httponly=True),
    )


def consume_oauth_state(request: Request, response: Response, provider: str, state: str | None) -> bool:
    cookie_name = f"{settings.OAUTH_STATE_COOKIE_PREFIX}_{provider}"
    expected_state = request.cookies.get(cookie_name)
    response.delete_cookie(
        cookie_name,
        domain=settings.COOKIE_DOMAIN,
        path="/",
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
    )
    return bool(expected_state and state and secrets.compare_digest(expected_state, state))


def get_request_access_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization")
    if authorization:
        token = _normalize_token(authorization)
        return token or None
    cookie_token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    return _normalize_token(cookie_token) or None


def get_request_refresh_token(request: Request, refresh_token_from_body: str | None = None) -> str | None:
    if refresh_token_from_body:
        token = _normalize_token(refresh_token_from_body)
        if token:
            return token
    cookie_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    return _normalize_token(cookie_token) or None
