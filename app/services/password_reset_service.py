"""
비밀번호 재설정 서비스
"""

from datetime import datetime, timedelta
import hashlib
import hmac
import secrets
from typing import Any

from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import get_password_hash
from app.models.password_reset_code import PasswordResetCode
from app.models.user import User
from app.models.user_phone_number import UserPhoneNumber
from app.services.sms_service import SMSService
from app.services.user_phone_service import UserPhoneService


class PasswordResetService:
    """SMS 인증코드 기반 비밀번호 재설정"""

    @staticmethod
    def _normalize_code(code: str) -> str:
        return "".join(char for char in str(code or "") if char.isdigit())

    @staticmethod
    def _generate_code() -> str:
        return f"{secrets.randbelow(1_000_000):06d}"

    @staticmethod
    def _hash_code(identifier: str, code: str) -> str:
        raw = f"{identifier}:{code}".encode("utf-8")
        secret = settings.SECRET_KEY.encode("utf-8")
        return hmac.new(secret, raw, hashlib.sha256).hexdigest()

    @staticmethod
    def _password_version(password_hash: str) -> str:
        return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:16]

    @classmethod
    def _build_reset_token(cls, user_id: int, password_hash: str) -> str:
        now = datetime.utcnow()
        payload = {
            "type": "password_reset_sms",
            "sub": str(user_id),
            "pwdv": cls._password_version(password_hash),
            "jti": secrets.token_hex(8),
            "iat": int(now.timestamp()),
            "exp": now + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
        }
        return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

    @classmethod
    def request_code(cls, db: Session, phone: str) -> dict[str, Any]:
        now = datetime.utcnow()
        normalized_phone = UserPhoneService.validate_phone(phone)
        cooldown_seconds = max(0, int(settings.PASSWORD_RESET_RESEND_COOLDOWN_SECONDS))
        expires_minutes = max(1, int(settings.PASSWORD_RESET_CODE_EXPIRE_MINUTES))

        latest_row = (
            db.query(PasswordResetCode)
            .filter(PasswordResetCode.email == normalized_phone)
            .order_by(PasswordResetCode.created_at.desc())
            .first()
        )
        if (
            latest_row
            and latest_row.created_at
            and cooldown_seconds > 0
            and now < latest_row.created_at + timedelta(seconds=cooldown_seconds)
        ):
            retry_after = int(
                (latest_row.created_at + timedelta(seconds=cooldown_seconds) - now).total_seconds()
            )
            return {"retry_after_seconds": max(1, retry_after)}

        (
            db.query(PasswordResetCode)
            .filter(
                PasswordResetCode.email == normalized_phone,
                PasswordResetCode.is_used.is_(False),
            )
            .update(
                {
                    PasswordResetCode.is_used: True,
                    PasswordResetCode.used_at: now,
                },
                synchronize_session=False,
            )
        )

        code = cls._generate_code()
        row = PasswordResetCode(
            email=normalized_phone,
            code_hash=cls._hash_code(normalized_phone, code),
            expires_at=now + timedelta(minutes=expires_minutes),
            attempt_count=0,
            is_used=False,
        )

        debug_code = None
        user = UserPhoneService.get_user_by_phone(db, normalized_phone)
        if user:
            sent = SMSService.send_password_reset_code(
                to_phone=normalized_phone,
                code=code,
                expires_minutes=expires_minutes,
            )
            if not sent:
                raise RuntimeError("인증번호 문자 발송에 실패했습니다.")
            if settings.DEBUG and str(settings.SMS_PROVIDER).strip().lower() == "mock":
                debug_code = code

        db.add(row)
        db.commit()

        return {
            "retry_after_seconds": cooldown_seconds,
            "debug_code": debug_code,
        }

    @classmethod
    def verify_code(cls, db: Session, phone: str, code: str) -> str:
        now = datetime.utcnow()
        normalized_phone = UserPhoneService.validate_phone(phone)
        normalized_code = cls._normalize_code(code)
        max_attempts = max(1, int(settings.PASSWORD_RESET_MAX_ATTEMPTS))

        row = (
            db.query(PasswordResetCode)
            .filter(
                PasswordResetCode.email == normalized_phone,
                PasswordResetCode.is_used.is_(False),
            )
            .order_by(PasswordResetCode.created_at.desc())
            .first()
        )

        if not row or not row.expires_at or row.expires_at <= now:
            raise ValueError("인증번호가 올바르지 않거나 만료되었습니다.")

        if int(row.attempt_count or 0) >= max_attempts:
            raise PermissionError("인증 시도 횟수를 초과했습니다. 인증번호를 다시 요청해 주세요.")

        expected_hash = cls._hash_code(normalized_phone, normalized_code)
        if not hmac.compare_digest(expected_hash, row.code_hash):
            row.attempt_count = int(row.attempt_count or 0) + 1
            db.add(row)
            db.commit()
            if int(row.attempt_count or 0) >= max_attempts:
                raise PermissionError("인증 시도 횟수를 초과했습니다. 인증번호를 다시 요청해 주세요.")
            raise ValueError("인증번호가 올바르지 않거나 만료되었습니다.")

        user = UserPhoneService.get_user_by_phone(db, normalized_phone)
        if not user:
            raise ValueError("인증번호가 올바르지 않거나 만료되었습니다.")

        row.is_used = True
        row.used_at = now
        db.add(row)
        db.commit()

        return cls._build_reset_token(user.id, user.hashed_password)

    @classmethod
    def confirm_reset(cls, db: Session, reset_token: str, new_password: str) -> None:
        token = (reset_token or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()

        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        except JWTError:
            raise ValueError("재설정 토큰이 유효하지 않거나 만료되었습니다.")

        if str(payload.get("type") or "") != "password_reset_sms":
            raise ValueError("재설정 토큰이 유효하지 않습니다.")

        raw_user_id = str(payload.get("sub") or "").strip()
        token_pwdv = str(payload.get("pwdv") or "")
        if not raw_user_id.isdigit() or not token_pwdv:
            raise ValueError("재설정 토큰 정보가 올바르지 않습니다.")

        user = db.query(User).filter(User.id == int(raw_user_id)).first()
        if not user:
            raise ValueError("재설정 대상 사용자를 찾을 수 없습니다.")

        if token_pwdv != cls._password_version(user.hashed_password):
            raise ValueError("이미 사용된 토큰이거나 유효하지 않은 요청입니다.")

        user.hashed_password = get_password_hash(new_password)
        db.add(user)

        phone_row = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.user_id == user.id)
            .first()
        )
        if phone_row:
            (
                db.query(PasswordResetCode)
                .filter(
                    PasswordResetCode.email == phone_row.phone_number,
                    PasswordResetCode.is_used.is_(False),
                )
                .update(
                    {
                        PasswordResetCode.is_used: True,
                        PasswordResetCode.used_at: datetime.utcnow(),
                    },
                    synchronize_session=False,
                )
            )

        db.commit()
