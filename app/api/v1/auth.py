"""인증 API 엔드포인트 (소셜 로그인 전용)"""

from __future__ import annotations

import secrets
import urllib.parse
from datetime import datetime, timedelta

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, EmailStr
from jwt import PyJWTError as JWTError
from sqlalchemy.orm import Session

from app.core.admin import apply_super_admin_flag
from app.core.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.http_client import SSRFProtectionError, validate_outbound_url
from app.core.security import (
    clear_auth_cookies,
    consume_oauth_state,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_request_refresh_token,
    set_auth_cookies,
    set_oauth_state_cookie,
)
from app.models.user import User
from app.schemas.auth import MessageResponse, RefreshTokenRequest, TokenResponse, UserResponse
from app.services.audit_service import record_security_event
from app.services.auth_service import AuthService

router = APIRouter()
SOCIAL_COMPLETE_TOKEN_EXPIRE_MINUTES = 10
OAUTH_TIMEOUT_SECONDS = 10.0
GOOGLE_ALLOWED_HOSTS = {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com"}
KAKAO_ALLOWED_HOSTS = {"kauth.kakao.com", "kapi.kakao.com"}
NAVER_ALLOWED_HOSTS = {"nid.naver.com", "openapi.naver.com"}
AUTH_CALLBACK_VERSION = "20260312"


class SocialCompleteRequest(BaseModel):
    pending_token: str
    email: EmailStr


def _encode_social_complete_token(oauth_provider: str, oauth_id: str, name: str) -> str:
    now = datetime.utcnow()
    payload = {
        "type": "social_complete",
        "provider": oauth_provider,
        "oauth_id": oauth_id,
        "name": name,
        "iat": int(now.timestamp()),
        "exp": now + timedelta(minutes=SOCIAL_COMPLETE_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def _decode_social_complete_token(token: str) -> dict:
    last_error: Exception | None = None
    for key in settings.all_jwt_keys:
        try:
            payload = jwt.decode(token, key, algorithms=[settings.ALGORITHM])
            if payload.get("type") != "social_complete":
                raise JWTError("invalid social completion token type")
            provider = payload.get("provider")
            oauth_id = payload.get("oauth_id")
            if not provider or not oauth_id:
                raise JWTError("invalid social completion token payload")
            return payload
        except JWTError as error:
            last_error = error
            continue

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="유효하지 않은 추가 인증 토큰입니다.",
    ) from last_error


def _auth_callback_url(*, fragment_params: dict[str, str] | None = None, **params: str) -> str:
    url = f"{settings.FRONTEND_URL}/auth-callback.html?{urllib.parse.urlencode({'v': AUTH_CALLBACK_VERSION, **params})}"
    if fragment_params:
        url = f"{url}#{urllib.parse.urlencode(fragment_params)}"
    return url


def _provider_error_redirect(error_code: str) -> RedirectResponse:
    return RedirectResponse(url=_auth_callback_url(error=error_code), status_code=status.HTTP_302_FOUND)


def _successful_callback_response(*, user: User, is_new_user: bool) -> RedirectResponse:
    access_token = create_access_token({"sub": user.email})
    refresh_token = create_refresh_token({"sub": user.email})
    callback_kwargs: dict[str, str] = {
        "login": "success",
        "is_new_user": "1" if is_new_user else "0",
    }
    fragment_params: dict[str, str] | None = None
    if settings.requires_frontend_token_bridge:
        callback_kwargs["token_mode"] = "direct"
        fragment_params = {
            "access_token": access_token,
            "refresh_token": refresh_token,
        }
    response = RedirectResponse(
        url=_auth_callback_url(fragment_params=fragment_params, **callback_kwargs),
        status_code=status.HTTP_302_FOUND,
    )
    if settings.requires_frontend_token_bridge:
        clear_auth_cookies(response)
    else:
        set_auth_cookies(response, access_token=access_token, refresh_token=refresh_token)
    return response


def _token_response_payload(
    *,
    access_token: str | None = None,
    refresh_token: str | None = None,
    is_new_user: bool = False,
) -> dict:
    payload = TokenResponse(
        success=True,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        is_new_user=is_new_user,
    )
    return payload.model_dump(exclude_none=True)


def _json_oauth_start_response(provider: str, auth_url: str, state: str) -> JSONResponse:
    response = JSONResponse({"success": True, "auth_url": auth_url})
    set_oauth_state_cookie(response, provider, state)
    return response


async def _exchange_code_for_token(token_url: str, *, data: dict | None = None, params: dict | None = None, headers: dict | None = None, allowed_hosts: set[str]) -> dict:
    validate_outbound_url(token_url, allowed_hosts=allowed_hosts)
    async with httpx.AsyncClient(timeout=OAUTH_TIMEOUT_SECONDS, follow_redirects=False) as client:
        response = await client.request(
            method="POST" if data is not None else "GET",
            url=token_url,
            data=data,
            params=params,
            headers=headers,
        )
    response.raise_for_status()
    return response.json()


async def _fetch_oauth_user_info(url: str, *, headers: dict, allowed_hosts: set[str]) -> dict:
    validate_outbound_url(url, allowed_hosts=allowed_hosts)
    async with httpx.AsyncClient(timeout=OAUTH_TIMEOUT_SECONDS, follow_redirects=False) as client:
        response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.json()


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(
    request: Request,
    payload: RefreshTokenRequest | None = None,
    db: Session = Depends(get_db),
):
    raw_refresh_token = get_request_refresh_token(request, payload.refresh_token if payload else None)
    if not raw_refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="리프레시 토큰이 필요합니다.")

    try:
        token_payload = decode_token(raw_refresh_token, expected_token_type="refresh")
    except JWTError as error:
        record_security_event(action="refresh_token_invalid", request=request, status_code=401, details=str(error))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="리프레시 토큰이 유효하지 않습니다.") from error

    email = token_payload.get("sub")
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="리프레시 토큰이 유효하지 않습니다.")

    user = AuthService.get_user_by_email(db, str(email))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="인증 정보를 확인할 수 없습니다.")

    access_token = create_access_token({"sub": user.email})
    refresh_token = create_refresh_token({"sub": user.email})
    response = JSONResponse(_token_response_payload(access_token=access_token, refresh_token=refresh_token))
    if payload and payload.refresh_token:
        clear_auth_cookies(response)
    else:
        set_auth_cookies(response, access_token=access_token, refresh_token=refresh_token)
    record_security_event(action="refresh_token_issued", request=request, user=user, status_code=200)
    return response


@router.post("/logout", response_model=MessageResponse)
def logout(request: Request):
    response = JSONResponse({"success": True, "message": "로그아웃되었습니다."})
    clear_auth_cookies(response)
    record_security_event(action="session_logout", request=request, status_code=200)
    return response


@router.get("/google")
async def google_login():
    state = secrets.token_urlsafe(24)
    google_auth_url = (
        f"https://accounts.google.com/o/oauth2/v2/auth?"
        f"client_id={settings.GOOGLE_CLIENT_ID}&"
        f"redirect_uri={urllib.parse.quote(settings.GOOGLE_REDIRECT_URI)}&"
        f"response_type=code&"
        f"scope=openid%20email%20profile&"
        f"access_type=offline&"
        f"state={urllib.parse.quote(state)}"
    )
    return _json_oauth_start_response("google", google_auth_url, state)


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    response = _provider_error_redirect("google_auth_failed")
    if error or not code:
        response.headers["location"] = _auth_callback_url(error="google_auth_failed")
        return response
    if not consume_oauth_state(request, response, "google", state):
        record_security_event(action="google_oauth_state_invalid", request=request, status_code=403)
        response.headers["location"] = _auth_callback_url(error="invalid_state")
        return response

    try:
        token_json = await _exchange_code_for_token(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            allowed_hosts=GOOGLE_ALLOWED_HOSTS,
        )
        user_data = await _fetch_oauth_user_info(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {token_json['access_token']}"},
            allowed_hosts=GOOGLE_ALLOWED_HOSTS,
        )

        user, is_new_user = AuthService.get_or_create_oauth_user(
            db=db,
            email=user_data["email"],
            name=user_data.get("name", user_data["email"].split("@")[0]),
            nickname=user_data.get("given_name") or user_data.get("name") or user_data["email"].split("@")[0],
            oauth_provider="google",
            oauth_id=user_data["id"],
        )
        response = _successful_callback_response(user=user, is_new_user=is_new_user)
        record_security_event(action="google_oauth_login_success", request=request, user=user, status_code=200)
        return response
    except (httpx.HTTPError, KeyError, SSRFProtectionError) as error:
        record_security_event(action="google_oauth_login_failed", request=request, status_code=400, details=str(error))
        return _provider_error_redirect("google_auth_failed")


@router.get("/kakao")
async def kakao_login():
    state = secrets.token_urlsafe(24)
    kakao_auth_url = (
        f"https://kauth.kakao.com/oauth/authorize?"
        f"client_id={settings.KAKAO_CLIENT_ID}&"
        f"redirect_uri={urllib.parse.quote(settings.KAKAO_REDIRECT_URI)}&"
        f"response_type=code&"
        f"state={urllib.parse.quote(state)}"
    )
    return _json_oauth_start_response("kakao", kakao_auth_url, state)


@router.get("/kakao/callback")
async def kakao_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    response = _provider_error_redirect("kakao_auth_failed")
    if error or not code:
        record_security_event(action="kakao_oauth_login_failed", request=request, status_code=400, details=error_description or error)
        return response
    if not consume_oauth_state(request, response, "kakao", state):
        record_security_event(action="kakao_oauth_state_invalid", request=request, status_code=403)
        response.headers["location"] = _auth_callback_url(error="invalid_state")
        return response

    try:
        token_json = await _exchange_code_for_token(
            "https://kauth.kakao.com/oauth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": settings.KAKAO_CLIENT_ID,
                "redirect_uri": settings.KAKAO_REDIRECT_URI,
                "code": code,
                "client_secret": settings.KAKAO_CLIENT_SECRET,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            allowed_hosts=KAKAO_ALLOWED_HOSTS,
        )
        user_data = await _fetch_oauth_user_info(
            "https://kapi.kakao.com/v2/user/me",
            headers={
                "Authorization": f"Bearer {token_json['access_token']}",
                "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
            },
            allowed_hosts=KAKAO_ALLOWED_HOSTS,
        )

        kakao_oauth_id = str(user_data.get("id") or "").strip()
        if not kakao_oauth_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Kakao user id not provided")

        kakao_account = user_data.get("kakao_account", {})
        email = kakao_account.get("email")
        if not email:
            existing_oauth_user = (
                db.query(User)
                .filter(User.oauth_provider == "kakao", User.oauth_id == kakao_oauth_id)
                .first()
            )
            if existing_oauth_user:
                success_response = _successful_callback_response(user=existing_oauth_user, is_new_user=False)
                record_security_event(action="kakao_oauth_login_success", request=request, user=existing_oauth_user, status_code=200)
                return success_response

            profile = kakao_account.get("profile", {})
            fallback_name = profile.get("nickname") or f"kakao_user_{kakao_oauth_id}"
            pending_token = _encode_social_complete_token("kakao", kakao_oauth_id, fallback_name)
            return RedirectResponse(
                url=(
                    f"{settings.FRONTEND_URL}/social-complete.html?"
                    f"provider=kakao&pending_token={urllib.parse.quote(pending_token)}"
                ),
                status_code=status.HTTP_302_FOUND,
            )

        profile = kakao_account.get("profile", {})
        nickname = profile.get("nickname", email.split("@")[0])
        name = kakao_account.get("name") or nickname
        user, is_new_user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            nickname=nickname,
            oauth_provider="kakao",
            oauth_id=kakao_oauth_id,
        )
        success_response = _successful_callback_response(user=user, is_new_user=is_new_user)
        record_security_event(action="kakao_oauth_login_success", request=request, user=user, status_code=200)
        return success_response
    except (httpx.HTTPError, KeyError, SSRFProtectionError, HTTPException) as error:
        record_security_event(action="kakao_oauth_login_failed", request=request, status_code=400, details=str(error))
        return _provider_error_redirect("kakao_auth_failed")


@router.post("/social/complete", response_model=TokenResponse)
def complete_social_signup(request: Request, body: SocialCompleteRequest, db: Session = Depends(get_db)):
    payload = _decode_social_complete_token(body.pending_token)
    oauth_provider = str(payload.get("provider"))
    oauth_id = str(payload.get("oauth_id"))
    name = str(payload.get("name") or f"{oauth_provider}_user")
    email = body.email.lower()

    existing_by_oauth = (
        db.query(User)
        .filter(User.oauth_provider == oauth_provider, User.oauth_id == oauth_id)
        .first()
    )
    if existing_by_oauth:
        access_token = create_access_token({"sub": existing_by_oauth.email})
        refresh_token = create_refresh_token({"sub": existing_by_oauth.email})
        response = JSONResponse(_token_response_payload(access_token=access_token, refresh_token=refresh_token))
        if settings.requires_frontend_token_bridge:
            clear_auth_cookies(response)
        else:
            set_auth_cookies(response, access_token=access_token, refresh_token=refresh_token)
        record_security_event(action="social_complete_existing_login", request=request, user=existing_by_oauth, status_code=200)
        return response

    existing_by_email = AuthService.get_user_by_email(db, email)
    if existing_by_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이미 사용 중인 이메일입니다. 다른 이메일을 입력해주세요.",
        )

    user, is_new_user = AuthService.get_or_create_oauth_user(
        db=db,
        email=email,
        name=name,
        nickname=name,
        oauth_provider=oauth_provider,
        oauth_id=oauth_id,
    )
    access_token = create_access_token({"sub": user.email})
    refresh_token = create_refresh_token({"sub": user.email})
    response = JSONResponse(
        _token_response_payload(access_token=access_token, refresh_token=refresh_token, is_new_user=is_new_user)
    )
    if settings.requires_frontend_token_bridge:
        clear_auth_cookies(response)
    else:
        set_auth_cookies(response, access_token=access_token, refresh_token=refresh_token)
    record_security_event(action="social_complete_signup_success", request=request, user=user, status_code=200)
    return response


@router.get("/naver")
async def naver_login():
    state = secrets.token_urlsafe(24)
    naver_auth_url = (
        f"https://nid.naver.com/oauth2.0/authorize?"
        f"client_id={settings.NAVER_LOGIN_CLIENT_ID}&"
        f"redirect_uri={urllib.parse.quote(settings.NAVER_LOGIN_REDIRECT_URI)}&"
        f"response_type=code&"
        f"state={urllib.parse.quote(state)}"
    )
    return _json_oauth_start_response("naver", naver_auth_url, state)


@router.get("/me", response_model=UserResponse)
def get_current_user_info(current_user: User = Depends(get_current_user)):
    return apply_super_admin_flag(current_user)


@router.get("/naver/callback")
async def naver_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    response = _provider_error_redirect("naver_auth_failed")
    if not code:
        return response
    if not consume_oauth_state(request, response, "naver", state):
        record_security_event(action="naver_oauth_state_invalid", request=request, status_code=403)
        response.headers["location"] = _auth_callback_url(error="invalid_state")
        return response

    try:
        token_json = await _exchange_code_for_token(
            "https://nid.naver.com/oauth2.0/token",
            params={
                "grant_type": "authorization_code",
                "client_id": settings.NAVER_LOGIN_CLIENT_ID,
                "client_secret": settings.NAVER_LOGIN_CLIENT_SECRET,
                "code": code,
                "state": state,
            },
            allowed_hosts=NAVER_ALLOWED_HOSTS,
        )
        user_data = await _fetch_oauth_user_info(
            "https://openapi.naver.com/v1/nid/me",
            headers={"Authorization": f"Bearer {token_json['access_token']}"},
            allowed_hosts=NAVER_ALLOWED_HOSTS,
        )
        response_payload = user_data.get("response", {})
        email = response_payload.get("email")
        if not email:
            naver_oauth_id = str(response_payload.get("id") or "").strip()
            if not naver_oauth_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Naver user id not provided")

            existing_oauth_user = (
                db.query(User)
                .filter(User.oauth_provider == "naver", User.oauth_id == naver_oauth_id)
                .first()
            )
            if existing_oauth_user:
                success_response = _successful_callback_response(user=existing_oauth_user, is_new_user=False)
                record_security_event(action="naver_oauth_login_success", request=request, user=existing_oauth_user, status_code=200)
                return success_response

            fallback_name = response_payload.get("name") or response_payload.get("nickname") or f"naver_user_{naver_oauth_id}"
            pending_token = _encode_social_complete_token("naver", naver_oauth_id, fallback_name)
            return RedirectResponse(
                url=(
                    f"{settings.FRONTEND_URL}/social-complete.html?"
                    f"provider=naver&pending_token={urllib.parse.quote(pending_token)}"
                ),
                status_code=status.HTTP_302_FOUND,
            )

        nickname = response_payload.get("nickname") or email.split("@")[0]
        name = response_payload.get("name") or nickname
        user, is_new_user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            nickname=nickname,
            oauth_provider="naver",
            oauth_id=response_payload["id"],
        )
        success_response = _successful_callback_response(user=user, is_new_user=is_new_user)
        record_security_event(action="naver_oauth_login_success", request=request, user=user, status_code=200)
        return success_response
    except (httpx.HTTPError, KeyError, SSRFProtectionError, HTTPException) as error:
        record_security_event(action="naver_oauth_login_failed", request=request, status_code=400, details=str(error))
        return _provider_error_redirect("naver_auth_failed")
