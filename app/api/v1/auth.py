"""
인증 API 엔드포인트 (소셜 로그인 포함)
"""

from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from datetime import timedelta
import re
import httpx
import secrets
import urllib.parse

from app.core.database import get_db
from app.core.security import create_access_token, create_refresh_token
from app.core.config import settings
from app.schemas.auth import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    TokenResponse,
    UserResponse,
)
from app.services.auth_service import AuthService
from app.core.auth import get_current_user
from app.models.user import User

router = APIRouter()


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
async def kakao_callback(code: str, db: Session = Depends(get_db)):
    """
    Kakao OAuth 콜백 처리

    Kakao에서 인증 후 리다이렉트되는 엔드포인트
    """
    try:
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
        kakao_account = user_data.get("kakao_account", {})
        email = kakao_account.get("email")

        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email not provided by Kakao",
            )

        profile = kakao_account.get("profile", {})
        name = profile.get("nickname", email.split("@")[0])

        user = AuthService.get_or_create_oauth_user(
            db=db,
            email=email,
            name=name,
            oauth_provider="kakao",
            oauth_id=str(user_data["id"]),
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
    except Exception as e:
        print(f"❌ Kakao OAuth 처리 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during Kakao authentication",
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
    except Exception as e:
        print(f"❌ Naver OAuth 처리 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during Naver authentication",
        )
