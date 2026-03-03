"""
SMS 발송 서비스
"""

import logging

from app.core.config import settings

logger = logging.getLogger(__name__)


class SMSService:
    """SMS 발송 추상 서비스 (기본: mock)"""

    @classmethod
    def send_password_reset_code(
        cls,
        to_phone: str,
        code: str,
        expires_minutes: int,
    ) -> bool:
        provider = str(getattr(settings, "SMS_PROVIDER", "mock") or "mock").strip().lower()

        # 기본값은 mock: DEBUG에서만 성공 처리(코드 로그 출력)
        if provider == "mock":
            logger.warning(
                "SMS mock 모드: to=%s code=%s expires=%sm",
                to_phone,
                code,
                expires_minutes,
            )
            return bool(settings.DEBUG)

        # 실제 provider 연동 전 안전장치
        logger.error(
            "지원하지 않는 SMS_PROVIDER=%s (현재는 mock만 지원)",
            provider,
        )
        return False
