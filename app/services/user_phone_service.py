"""
사용자 휴대폰 번호 서비스
"""

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.models.user import User
from app.models.user_phone_number import UserPhoneNumber


KOREA_MOBILE_PATTERN = re.compile(r"^01[0-9]\d{7,8}$")


class UserPhoneService:
    @staticmethod
    def normalize_phone(phone: str) -> str:
        digits = re.sub(r"\D", "", str(phone or ""))
        return digits

    @classmethod
    def validate_phone(cls, phone: str) -> str:
        normalized = cls.normalize_phone(phone)
        if not KOREA_MOBILE_PATTERN.match(normalized):
            raise ValueError("휴대폰 번호 형식이 올바르지 않습니다.")
        return normalized

    @classmethod
    def is_phone_taken(cls, db: Session, phone: str) -> bool:
        normalized = cls.validate_phone(phone)
        row = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.phone_number == normalized)
            .first()
        )
        return row is not None

    @classmethod
    def upsert_user_phone(cls, db: Session, user_id: int, phone: str) -> UserPhoneNumber:
        normalized = cls.validate_phone(phone)

        taken_row = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.phone_number == normalized)
            .first()
        )
        if taken_row and int(taken_row.user_id) != int(user_id):
            raise ValueError("이미 사용 중인 휴대폰 번호입니다.")

        row = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.user_id == user_id)
            .first()
        )
        if row is None:
            row = UserPhoneNumber(user_id=user_id, phone_number=normalized)
        else:
            row.phone_number = normalized

        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    @classmethod
    def get_user_by_phone(cls, db: Session, phone: str) -> Optional[User]:
        normalized = cls.normalize_phone(phone)
        if not normalized:
            return None

        row = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.phone_number == normalized)
            .first()
        )
        if not row:
            return None

        return db.query(User).filter(User.id == row.user_id).first()
