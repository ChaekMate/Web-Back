"""
개인화 동의 상태 서비스
"""

from datetime import datetime
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user_personalization_consent import UserPersonalizationConsent

CONSENT_PENDING = "pending"
CONSENT_AGREED = "agreed"
CONSENT_DECLINED = "declined"
ALLOWED_CONSENT_STATUSES = {CONSENT_PENDING, CONSENT_AGREED, CONSENT_DECLINED}


class PersonalizationConsentService:
    @staticmethod
    def get_or_create(db: Session, user_id: int) -> UserPersonalizationConsent:
        row = (
            db.query(UserPersonalizationConsent)
            .filter(UserPersonalizationConsent.user_id == user_id)
            .first()
        )
        if row:
            return row

        row = UserPersonalizationConsent(
            user_id=user_id,
            consent_status=CONSENT_PENDING,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    @staticmethod
    def get(db: Session, user_id: int) -> Optional[UserPersonalizationConsent]:
        return (
            db.query(UserPersonalizationConsent)
            .filter(UserPersonalizationConsent.user_id == user_id)
            .first()
        )

    @classmethod
    def get_status(cls, db: Session, user_id: int) -> str:
        row = cls.get_or_create(db, user_id)
        status = (row.consent_status or CONSENT_PENDING).strip().lower()
        if status not in ALLOWED_CONSENT_STATUSES:
            return CONSENT_PENDING
        return status

    @classmethod
    def is_agreed(cls, db: Session, user_id: int) -> bool:
        return cls.get_status(db, user_id) == CONSENT_AGREED

    @classmethod
    def update_status(
        cls,
        db: Session,
        user_id: int,
        status: str,
    ) -> UserPersonalizationConsent:
        normalized = (status or "").strip().lower()
        if normalized not in {CONSENT_AGREED, CONSENT_DECLINED}:
            raise ValueError("status must be one of: agreed, declined")

        row = cls.get_or_create(db, user_id)
        row.consent_status = normalized
        now = datetime.utcnow()
        if normalized == CONSENT_AGREED:
            row.consented_at = now
            row.declined_at = None
        else:
            row.declined_at = now
            row.consented_at = None

        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    @classmethod
    def ensure_agreed(cls, db: Session, user_id: int) -> None:
        status = cls.get_status(db, user_id)
        if status == CONSENT_AGREED:
            return

        detail = "독서 성향 기반 기능은 동의 후 사용할 수 있습니다."
        if status == CONSENT_PENDING:
            detail = "독서 성향 및 프로파일 동의 후 사용할 수 있습니다."

        raise HTTPException(status_code=403, detail=detail)

