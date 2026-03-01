"""
인증 API 엔드포인트 (소셜 로그인 포함)
"""

from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
import re
import httpx
import secrets
import urllib.parse
from jose import jwt, JWTError
from pydantic import BaseModel, EmailStr

from app.core.database import get_db
from app.core.security import create_access_token, create_refresh_token
from app.core.config import settings
from app.schemas.auth import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    RefreshTokenRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth_service import AuthService
from app.core.auth import get_current_user
from app.models.user import User

router = APIRouter()
SOCIAL_COMPLETE_TOKEN_EXPIRE_MINUTES = 10


class SocialCompleteRequest(BaseModel):
    pending_token: str
    email: EmailStr


def create_social_complete_token(oauth_provider: str, oauth_id: str, name: str) -> str:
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


def decode_social_complete_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired social completion token",
        )

    if payload.get("type") != "social_complete":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid social completion token type",
        )

    provider = payload.get("provider")
    oauth_id = payload.get("oauth_id")
    if not provider or not oauth_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid social completion token payload",
        )

    return payload


def _normalize_bearer_token(raw_token: str) -> str:
    token = (raw_token or "").strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


# ==================== 기존 엔드포인트 ====================


@router.post(
    "/register", response_model=SignupResponse, status_code=status.HTTP_201_CREATED
)
def register(request: SignupRequest, db: Session = Depends(get_db)):
    """
    회원가입

    - **email**: 이메일 주소
    - **password**: 비밀번호 (최소 8자)
    - **name**: 사용자 이름
    """
    # 이메일 중복 확인
    existing_user = AuthService.get_user_by_email(db, request.email)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered"
        )

    # 사용자 생성
    user = AuthService.create_user(
        db=db, email=request.email, password=request.password, name=request.name
    )

    # JWT 토큰 생성
    access_token = create_access_token(data={"sub": user.email})
    refresh_token = create_refresh_token(data={"sub": user.email})

    return SignupResponse(
        success=True,
        message="User created successfully",
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            is_admin=user.is_admin,
            created_at=user.created_at,
        ),
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.post("/login", response_model=TokenResponse)
def login(request: LoginRequest, db: Session = Depends(get_db)):
    """
    로그인

    - **email**: 이메일 주소
    - **password**: 비밀번호
    """
    # 사용자 인증
    user = AuthService.authenticate_user(db, request.email, request.password)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # JWT 토큰 생성
    access_token = create_access_token(data={"sub": user.email})
    refresh_token = create_refresh_token(data={"sub": user.email})

    return TokenResponse(
        success=True,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(request: RefreshTokenRequest, db: Session = Depends(get_db)):
    """
    리프레시 토큰으로 액세스 토큰 재발급
    """
    raw_refresh_token = _normalize_bearer_token(request.refresh_token)
    if not raw_refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is required",
        )

    try:
        payload = jwt.decode(raw_refresh_token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    token_type = str(payload.get("token_type") or payload.get("type") or "").strip().lower()
    if token_type and token_type not in {"refresh"}:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type for refresh",
        )

    email = payload.get("sub")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token payload",
        )

    user = AuthService.get_user_by_email(db, str(email))
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    access_token = create_access_token(data={"sub": user.email})
    refresh_token = create_refresh_token(data={"sub": user.email})

    return TokenResponse(
        success=True,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.get("/check-email")
def check_email(
    email: str = Query(..., description="확인할 이메일 주소"),
    db: Session = Depends(get_db),
):
    """
    이메일 중복 확인

    - **email**: 확인할 이메일 주소
    - **available**: true(사용 가능), false(이미 사용 중)
    """
    # 이메일 형식 검증
    email_pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    if not re.match(email_pattern, email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid email format"
        )

    # 이메일 중복 확인
    exists = AuthService.check_email_exists(db, email)

    if exists:
        return {
            "success": True,
            "available": False,
            "message": "이미 사용 중인 이메일입니다.",
        }
    else:
        return {
            "success": True,
            "available": True,
            "message": "사용 가능한 이메일입니다.",
        }


# ==================== 소셜 로그인 ====================


# Google OAuth
@router.get("/google")
async def google_login():
    """
    Google OAuth 로그인 시작

    Google 로그인 페이지로 리다이렉트할 URL을 반환합니다.
    """
    try:
        google_auth_url = (
            f"https://accounts.google.com/o/oauth2/v2/auth?"
            f"client_id={settings.GOOGLE_CLIENT_ID}&"
            f"redirect_uri={urllib.parse.quote(settings.GOOGLE_REDIRECT_URI)}&"
            f"response_type=code&"
            f"scope=openid%20email%20profile&"
            f"access_type=offline"
        )

        return {"success": True, "auth_url": google_auth_url}
    except Exception as e:
        print(f"❌ Google 로그인 URL 생성 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Google login URL",
        )


@router.get("/google/callback")
async def google_callback(code: str, db: Session = Depends(get_db)):

    # ========== 여기부터 추가 ==========
    import sys

    print("=" * 80, file=sys.stderr)
    print("🔍 GOOGLE OAUTH 시작", file=sys.stderr)
    print(f"📝 Code: {code[:30]}...", file=sys.stderr)
    print(f"📝 CLIENT_ID: {settings.GOOGLE_CLIENT_ID}", file=sys.stderr)
    print(f"📝 REDIRECT_URI: {settings.GOOGLE_REDIRECT_URI}", file=sys.stderr)
    print("=" * 80, file=sys.stderr)
    # ========== 여기까지 추가 ==========

    """
    Google OAuth 콜백 처리
    
    Google에서 인증 후 리다이렉트되는 엔드포인트
    """
    try:
        # 1. Authorization Code를 Access Token으로 교환
        token_url = "https://oauth2.googleapis.com/token"
        token_data = {
            "code": code,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code",
        }

        async with httpx.AsyncClient() as client:
            token_response = await client.post(token_url, data=token_data)

            if token_response.status_code != 200:
                print(f"❌ Google 토큰 요청 실패: {token_response.text}", file=sys.stderr)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Token request failed: {token_response.text}",
                )

            token_json = token_response.json()

        # 2. Access Token으로 사용자 정보 가져오기
        access_token = token_json["access_token"]
        user_info_url = "https://www.googleapis.com/oauth2/v2/userinfo"
        headers = {"Authorization": f"Bearer {access_token}"}

        async with httpx.AsyncClient() as client:
            user_response = await client.get(user_info_url, headers=headers)

            if user_response.status_code != 200:
                print(f"❌ Google 사용자 정보 요청 실패: {user_response.text}", file=sys.stderr)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"User info request failed: {user_response.text}",
                )

            user_data = user_response.json()

        print(f"✅ Google 사용자 정보: {user_data}")

        # 3. DB에서 사용자 확인 또는 생성
        email = user_data["email"]
        name = user_data.get("name", email.split("@")[0])

        user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            oauth_provider="google",
            oauth_id=user_data["id"],
        )

        # 4. JWT 토큰 생성
        jwt_access_token = create_access_token(data={"sub": user.email})
        jwt_refresh_token = create_refresh_token(data={"sub": user.email})

        # 5. 프론트엔드로 리다이렉트 (토큰 포함)
        redirect_url = (
            f"{settings.FRONTEND_URL}/auth-callback.html?"
            f"access_token={jwt_access_token}&"
            f"refresh_token={jwt_refresh_token}"
        )

        return RedirectResponse(url=redirect_url)

    except httpx.HTTPError as e:
        print(f"❌ Google OAuth HTTP 오류: {e}", file=sys.stderr)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google authentication failed",
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Google OAuth 처리 실패: {e}", file=sys.stderr)
        import traceback

        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during Google authentication",
        )


# Kakao OAuth
@router.get("/kakao")
async def kakao_login():
    """
    Kakao OAuth 로그인 시작

    Kakao 로그인 페이지로 리다이렉트할 URL을 반환합니다.
    """
    try:
        kakao_auth_url = (
            f"https://kauth.kakao.com/oauth/authorize?"
            f"client_id={settings.KAKAO_CLIENT_ID}&"
            f"redirect_uri={urllib.parse.quote(settings.KAKAO_REDIRECT_URI)}&"
            f"response_type=code"
        )

        return {"success": True, "auth_url": kakao_auth_url}
    except Exception as e:
        print(f"❌ Kakao 로그인 URL 생성 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Kakao login URL",
        )


@router.get("/kakao/callback")
async def kakao_callback(
    code: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """
    Kakao OAuth 콜백 처리

    Kakao에서 인증 후 리다이렉트되는 엔드포인트
    """
    try:
        if error:
            print(f"❌ Kakao OAuth 승인 실패: {error} ({error_description})")
            query = {"error": error}
            if error_description:
                query["error_description"] = error_description
            redirect_url = (
                f"{settings.FRONTEND_URL}/auth-callback.html?"
                f"{urllib.parse.urlencode(query)}"
            )
            return RedirectResponse(url=redirect_url)

        if not code:
            redirect_url = (
                f"{settings.FRONTEND_URL}/auth-callback.html?"
                f"{urllib.parse.urlencode({'error': 'missing_code'})}"
            )
            return RedirectResponse(url=redirect_url)

        # 1. Authorization Code를 Access Token으로 교환
        token_url = "https://kauth.kakao.com/oauth/token"
        token_data = {
            "grant_type": "authorization_code",
            "client_id": settings.KAKAO_CLIENT_ID,
            "redirect_uri": settings.KAKAO_REDIRECT_URI,
            "code": code,
            "client_secret": settings.KAKAO_CLIENT_SECRET,
        }

        async with httpx.AsyncClient() as client:
            token_response = await client.post(
                token_url,
                data=token_data,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            token_response.raise_for_status()
            token_json = token_response.json()

        # 2. Access Token으로 사용자 정보 가져오기
        access_token = token_json["access_token"]
        user_info_url = "https://kapi.kakao.com/v2/user/me"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
        }

        async with httpx.AsyncClient() as client:
            user_response = await client.get(user_info_url, headers=headers)
            user_response.raise_for_status()
            user_data = user_response.json()

        print(f"✅ Kakao 사용자 정보: {user_data}")

        # 3. DB에서 사용자 확인 또는 생성
        kakao_oauth_id = str(user_data.get("id") or "").strip()
        if not kakao_oauth_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Kakao user id not provided",
            )

        kakao_account = user_data.get("kakao_account", {})
        email = kakao_account.get("email")

        if not email:
            # 이메일이 없는 계정이어도 기존 OAuth 매핑 사용자는 추가 입력 없이 바로 로그인 처리
            existing_oauth_user = (
                db.query(User)
                .filter(
                    User.oauth_provider == "kakao",
                    User.oauth_id == kakao_oauth_id,
                )
                .first()
            )

            if existing_oauth_user:
                jwt_access_token = create_access_token(data={"sub": existing_oauth_user.email})
                jwt_refresh_token = create_refresh_token(data={"sub": existing_oauth_user.email})
                redirect_url = (
                    f"{settings.FRONTEND_URL}/auth-callback.html?"
                    f"access_token={jwt_access_token}&"
                    f"refresh_token={jwt_refresh_token}"
                )
                return RedirectResponse(url=redirect_url)

            profile = kakao_account.get("profile", {})
            fallback_name = profile.get("nickname") or f"kakao_user_{kakao_oauth_id}"
            pending_token = create_social_complete_token(
                oauth_provider="kakao",
                oauth_id=kakao_oauth_id,
                name=fallback_name,
            )
            # 카카오에서 이메일 동의를 받지 못한 경우 이메일 입력 추가 단계로 이동
            redirect_url = (
                f"{settings.FRONTEND_URL}/social-complete.html?"
                f"provider=kakao&pending_token={urllib.parse.quote(pending_token)}"
            )
            return RedirectResponse(
                url=redirect_url
            )

        profile = kakao_account.get("profile", {})
        name = profile.get("nickname", email.split("@")[0])

        user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            oauth_provider="kakao",
            oauth_id=kakao_oauth_id,
        )

        # 4. JWT 토큰 생성
        jwt_access_token = create_access_token(data={"sub": user.email})
        jwt_refresh_token = create_refresh_token(data={"sub": user.email})

        # 5. 프론트엔드로 리다이렉트 (토큰 포함)
        redirect_url = (
            f"{settings.FRONTEND_URL}/auth-callback.html?"
            f"access_token={jwt_access_token}&"
            f"refresh_token={jwt_refresh_token}"
        )

        return RedirectResponse(url=redirect_url)

    except httpx.HTTPError as e:
        print(f"❌ Kakao OAuth HTTP 오류: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kakao authentication failed",
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Kakao OAuth 처리 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during Kakao authentication",
        )


@router.post("/social/complete", response_model=TokenResponse)
def complete_social_signup(request: SocialCompleteRequest, db: Session = Depends(get_db)):
    """
    소셜 로그인 추가 단계(이메일 입력) 완료

    이메일 미제공 소셜 계정에 대해 이메일을 입력받아 계정을 생성합니다.
    """
    payload = decode_social_complete_token(request.pending_token)
    oauth_provider = str(payload.get("provider"))
    oauth_id = str(payload.get("oauth_id"))
    name = str(payload.get("name") or f"{oauth_provider}_user")
    email = request.email.lower()

    existing_by_oauth = (
        db.query(User)
        .filter(
            User.oauth_provider == oauth_provider,
            User.oauth_id == oauth_id,
        )
        .first()
    )
    if existing_by_oauth:
        access_token = create_access_token(data={"sub": existing_by_oauth.email})
        refresh_token = create_refresh_token(data={"sub": existing_by_oauth.email})
        return TokenResponse(
            success=True,
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="bearer",
        )

    # 이메일 인증을 추후 도입할 예정이므로, 현재는 기존 이메일과의 병합을 허용하지 않음
    # (검증되지 않은 이메일로 기존 계정을 탈취하는 위험 방지)
    existing_by_email = AuthService.get_user_by_email(db, email)
    if existing_by_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="이미 사용 중인 이메일입니다. 다른 이메일을 입력해주세요.",
        )

    user = AuthService.get_or_create_oauth_user(
        db=db,
        email=email,
        name=name,
        oauth_provider=oauth_provider,
        oauth_id=oauth_id,
    )

    access_token = create_access_token(data={"sub": user.email})
    refresh_token = create_refresh_token(data={"sub": user.email})
    return TokenResponse(
        success=True,
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


# Naver OAuth
@router.get("/naver")
async def naver_login():
    """
    Naver OAuth 로그인 시작

    Naver 로그인 페이지로 리다이렉트할 URL을 반환합니다.
    """
    try:
        # CSRF 방지용 state 생성
        state = secrets.token_urlsafe(16)

        naver_auth_url = (
            f"https://nid.naver.com/oauth2.0/authorize?"
            f"client_id={settings.NAVER_LOGIN_CLIENT_ID}&"
            f"redirect_uri={urllib.parse.quote(settings.NAVER_LOGIN_REDIRECT_URI)}&"
            f"response_type=code&"
            f"state={state}"
        )

        return {
            "success": True,
            "auth_url": naver_auth_url,
            "state": state,  # 클라이언트에서 검증용으로 저장
        }
    except Exception as e:
        print(f"❌ Naver 로그인 URL 생성 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate Naver login URL",
        )


@router.get("/me", response_model=UserResponse)
def get_current_user_info(current_user: User = Depends(get_current_user)):
    """현재 로그인한 사용자 정보 조회"""
    return current_user


@router.get("/naver/callback")
async def naver_callback(code: str, state: str, db: Session = Depends(get_db)):
    """
    Naver OAuth 콜백 처리

    Naver에서 인증 후 리다이렉트되는 엔드포인트
    """
    try:
        # 1. Authorization Code를 Access Token으로 교환
        token_url = "https://nid.naver.com/oauth2.0/token"
        token_params = {
            "grant_type": "authorization_code",
            "client_id": settings.NAVER_LOGIN_CLIENT_ID,
            "client_secret": settings.NAVER_LOGIN_CLIENT_SECRET,
            "code": code,
            "state": state,
        }

        async with httpx.AsyncClient() as client:
            token_response = await client.get(token_url, params=token_params)
            token_response.raise_for_status()
            token_json = token_response.json()

        # 2. Access Token으로 사용자 정보 가져오기
        access_token = token_json["access_token"]
        user_info_url = "https://openapi.naver.com/v1/nid/me"
        headers = {"Authorization": f"Bearer {access_token}"}

        async with httpx.AsyncClient() as client:
            user_response = await client.get(user_info_url, headers=headers)
            user_response.raise_for_status()
            user_data = user_response.json()

        print(f"✅ Naver 사용자 정보: {user_data}")

        # 3. DB에서 사용자 확인 또는 생성
        response = user_data.get("response", {})
        email = response.get("email")

        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email not provided by Naver",
            )

        name = response.get("name") or response.get("nickname", email.split("@")[0])

        user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            oauth_provider="naver",
            oauth_id=response["id"],
        )

        # 4. JWT 토큰 생성
        jwt_access_token = create_access_token(data={"sub": user.email})
        jwt_refresh_token = create_refresh_token(data={"sub": user.email})

        # 5. 프론트엔드로 리다이렉트 (토큰 포함)
        redirect_url = (
            f"{settings.FRONTEND_URL}/auth-callback.html?"
            f"access_token={jwt_access_token}&"
            f"refresh_token={jwt_refresh_token}"
        )

        return RedirectResponse(url=redirect_url)

    except httpx.HTTPError as e:
        print(f"❌ Naver OAuth HTTP 오류: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Naver authentication failed",
        )
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Naver OAuth 처리 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during Naver authentication",
        )
