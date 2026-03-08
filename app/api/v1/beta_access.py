from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.beta_access_code import BetaAccessCode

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

    if row.max_uses is not None and int(row.used_count or 0) >= int(row.max_uses):
        raise HTTPException(status_code=400, detail="사용 횟수가 모두 소진된 베타 코드입니다.")

    row.used_count = int(row.used_count or 0) + 1
    row.last_used_at = datetime.utcnow()
    db.commit()

    return {
        "success": True,
        "message": "베타 코드가 확인되었습니다.",
        "label": row.label,
        "remaining_uses": None if row.max_uses is None else max(int(row.max_uses) - int(row.used_count), 0),
    }
