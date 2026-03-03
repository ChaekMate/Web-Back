"""
이메일 발송 서비스
"""

from email.message import EmailMessage
import logging
import smtplib

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailService:
    """SMTP 기반 이메일 발송"""

    @staticmethod
    def _build_sender() -> str:
        sender_email = settings.SMTP_FROM_EMAIL.strip()
        sender_name = settings.SMTP_FROM_NAME.strip() or "ChaekMate"
        if not sender_email:
            return sender_name
        return f"{sender_name} <{sender_email}>"

    @classmethod
    def send_password_reset_code(
        cls,
        to_email: str,
        code: str,
        expires_minutes: int,
    ) -> bool:
        """비밀번호 재설정 인증번호 메일 발송"""
        host = settings.SMTP_HOST.strip()
        from_email = settings.SMTP_FROM_EMAIL.strip()
        username = settings.SMTP_USERNAME.strip()
        password = settings.SMTP_PASSWORD

        if not host or not from_email:
            logger.warning(
                "SMTP 설정이 없어 메일 발송을 건너뜁니다. to=%s code=%s",
                to_email,
                code,
            )
            return bool(settings.DEBUG)

        message = EmailMessage()
        message["Subject"] = "[ChaekMate] 비밀번호 재설정 인증번호"
        message["From"] = cls._build_sender()
        message["To"] = to_email
        message.set_content(
            (
                "ChaekMate 비밀번호 재설정 요청이 접수되었습니다.\n\n"
                f"인증번호: {code}\n"
                f"유효시간: {expires_minutes}분\n\n"
                "본인이 요청하지 않았다면 이 메일을 무시해 주세요."
            ),
            subtype="plain",
            charset="utf-8",
        )

        try:
            if settings.SMTP_USE_SSL:
                with smtplib.SMTP_SSL(host, settings.SMTP_PORT, timeout=10) as server:
                    if username and password:
                        server.login(username, password)
                    server.send_message(message)
            else:
                with smtplib.SMTP(host, settings.SMTP_PORT, timeout=10) as server:
                    if settings.SMTP_USE_TLS:
                        server.starttls()
                    if username and password:
                        server.login(username, password)
                    server.send_message(message)
            return True
        except Exception:
            logger.exception("비밀번호 재설정 메일 발송 실패: to=%s", to_email)
            return False
