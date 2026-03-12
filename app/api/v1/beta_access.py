from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, get_current_user_optional
from app.core.database import get_db
from app.models.beta_access_code import BetaAccessCode
from app.models.user import User

router = APIRouter(prefix="/api/v1/beta-access", tags=["beta-access"])


@router.post("/verify")
def verify_beta_access_code(
    payload: dict[str, Any],
    db: Session = Depends(get_db),
):
    code = str(payload.get("code") or "").strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="베타 코드를 입력해주세요.")

    row = db.query(BetaAccessCode).filter(BetaAccessCode.code == code).first()
    if not row or not row.is_active:
        raise HTTPException(status_code=400, detail="유효하지 않은 베타 코드입니다.")

    if row.expires_at and row.expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="만료된 베타 코드입니다.")

    if row.assigned_user_id:
        raise HTTPException(status_code=409, detail="이미 사용이 완료된 베타 코드입니다.")

    if row.max_uses is not None and int(row.used_count or 0) >= int(row.max_uses):
        raise HTTPException(status_code=400, detail="사용 횟수가 모두 소진된 베타 코드입니다.")

    return {
        "success": True,
        "message": "베타 코드가 확인되었습니다.",
        "label": row.label,
        "remaining_uses": None if row.max_uses is None else max(int(row.max_uses) - int(row.used_count), 0),
    }


@router.get("/status")
def get_beta_access_status(
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    if not current_user:
        return {
            "authenticated": False,
            "has_beta_access": False,
        }

    row = (
        db.query(BetaAccessCode)
        .filter(
            BetaAccessCode.assigned_user_id == current_user.id,
            BetaAccessCode.is_active.is_(True),
        )
        .order_by(BetaAccessCode.assigned_at.desc().nullslast(), BetaAccessCode.id.desc())
        .first()
    )

    is_expired = bool(row and row.expires_at and row.expires_at < datetime.utcnow())
    has_beta_access = bool(row and not is_expired)

    return {
        "authenticated": True,
        "has_beta_access": has_beta_access,
        "code": row.code if has_beta_access else None,
        "label": row.label if has_beta_access else None,
        "assigned_at": row.assigned_at.isoformat() if has_beta_access and row.assigned_at else None,
    }


@router.post("/claim")
def claim_beta_access_code(
    payload: dict[str, Any],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    code = str(payload.get("code") or "").strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="베타 코드를 입력해주세요.")

    row = db.query(BetaAccessCode).filter(BetaAccessCode.code == code).first()
    if not row or not row.is_active:
        raise HTTPException(status_code=400, detail="유효하지 않은 베타 코드입니다.")
    if row.expires_at and row.expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="만료된 베타 코드입니다.")

    if row.assigned_user_id:
        if int(row.assigned_user_id) == int(current_user.id):
            return {
                "success": True,
                "message": "이미 현재 계정에 귀속된 베타 코드입니다.",
                "label": row.label,
                "already_claimed": True,
            }
        raise HTTPException(status_code=409, detail="이미 다른 계정에 귀속된 베타 코드입니다.")

    if row.max_uses is not None and int(row.used_count or 0) >= int(row.max_uses):
        raise HTTPException(status_code=400, detail="사용 횟수가 모두 소진된 베타 코드입니다.")

    row.assigned_user_id = int(current_user.id)
    row.assigned_at = datetime.utcnow()
    row.used_count = max(int(row.used_count or 0), 1)
    row.last_used_at = datetime.utcnow()
    db.commit()

    return {
        "success": True,
        "message": "현재 계정에 베타 권한이 등록되었습니다.",
        "label": row.label,
        "already_claimed": False,
    }
