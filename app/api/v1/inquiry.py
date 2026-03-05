"""
고객센터 문의 API
- 사용자: 문의 작성 및 본인 문의 조회
- 관리자: 모든 문의 조회 및 답변 작성
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from typing import Optional

from app.core.database import get_db
from app.core.auth import get_current_user, require_admin
from app.models.user import User
from app.models.inquiry import Inquiry, InquiryStatus
from app.services.notification_service import (
    create_inquiry_received_notification,
    create_inquiry_reply_notification,
    create_inquiry_reply_updated_notification,
    create_inquiry_status_changed_notification,
    create_partnership_additional_info_requested_notification,
    create_partnership_inquiry_received_notification,
    maybe_notify_admin_inquiry_backlog,
)
from app.schemas.inquiry import (
    InquiryCreate,
    InquiryAnswer,
    InquiryStatusUpdate,
    InquiryResponse,
    InquiryListResponse,
    InquiryPreview
)
from datetime import datetime

router = APIRouter(prefix="/api/v1/inquiries", tags=["inquiries"])


def _is_partnership_inquiry(inquiry: Inquiry) -> bool:
    title = (inquiry.title or "").strip()
    return title.startswith("[제휴문의]")


def _status_label(value: InquiryStatus) -> str:
    return "답변완료" if value == InquiryStatus.completed else "답변대기"


def _save_admin_reply(
    inquiry: Inquiry,
    answer_data: InquiryAnswer,
    db: Session,
) -> Inquiry:
    previous_reply = (inquiry.admin_reply or "").strip()
    was_completed = inquiry.status == InquiryStatus.completed

    inquiry.admin_reply = answer_data.admin_reply
    inquiry.replied_at = datetime.utcnow()
    inquiry.status = InquiryStatus.completed

    if not was_completed:
        create_inquiry_reply_notification(db, user_id=inquiry.user_id, inquiry_id=inquiry.id, inquiry_title=inquiry.title)
    elif previous_reply != answer_data.admin_reply.strip():
        create_inquiry_reply_updated_notification(
            db,
            user_id=inquiry.user_id,
            inquiry_id=inquiry.id,
            inquiry_title=inquiry.title,
        )

    maybe_notify_admin_inquiry_backlog(db)

    db.commit()
    db.refresh(inquiry)
    return inquiry


# ==================== 사용자용 API ====================

@router.post("", response_model=InquiryResponse, status_code=status.HTTP_201_CREATED)
def create_inquiry(
    inquiry: InquiryCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    문의 작성 (로그인 필요)
    """
    new_inquiry = Inquiry(
        user_id=current_user.id,
        category=inquiry.category,
        title=inquiry.title,
        content=inquiry.content,
        status=InquiryStatus.pending
    )
    
    db.add(new_inquiry)
    db.commit()
    db.refresh(new_inquiry)

    if _is_partnership_inquiry(new_inquiry):
        create_partnership_inquiry_received_notification(
            db,
            user_id=current_user.id,
            inquiry_id=new_inquiry.id,
            inquiry_title=new_inquiry.title,
        )
    else:
        create_inquiry_received_notification(
            db,
            user_id=current_user.id,
            inquiry_id=new_inquiry.id,
            inquiry_title=new_inquiry.title,
        )

    maybe_notify_admin_inquiry_backlog(db)
    db.commit()
    
    return new_inquiry


@router.get("/my", response_model=InquiryListResponse)
def get_my_inquiries(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status_filter: Optional[InquiryStatus] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    내 문의 목록 조회 (로그인 필요)
    - status_filter: pending, completed
    """
    query = db.query(Inquiry).filter(Inquiry.user_id == current_user.id)
    
    if status_filter:
        query = query.filter(Inquiry.status == status_filter)
    
    total = query.count()
    inquiries = query.order_by(Inquiry.created_at.desc()).offset(skip).limit(limit).all()
    
    return InquiryListResponse(
        total=total,
        inquiries=inquiries
    )


@router.get("/my/{inquiry_id}", response_model=InquiryResponse)
def get_my_inquiry(
    inquiry_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    내 문의 상세 조회 (로그인 필요)
    """
    inquiry = db.query(Inquiry).filter(
        Inquiry.id == inquiry_id,
        Inquiry.user_id == current_user.id
    ).first()
    
    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    
    return inquiry


# ==================== 관리자용 API ====================

@router.get("/admin", response_model=InquiryListResponse)
def get_all_inquiries_admin(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status_filter: Optional[InquiryStatus] = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    모든 문의 조회 (관리자 전용)
    - 프론트엔드에서 /admin 경로로 호출
    """
    query = db.query(Inquiry)
    
    if status_filter:
        query = query.filter(Inquiry.status == status_filter)
    
    total = query.count()
    inquiries = query.order_by(Inquiry.created_at.desc()).offset(skip).limit(limit).all()
    
    # 사용자 이메일 추가
    for inquiry in inquiries:
        inquiry.user_email = inquiry.user.email if inquiry.user else None
    
    return InquiryListResponse(
        total=total,
        inquiries=inquiries
    )


@router.get("/admin/all", response_model=InquiryListResponse)
def get_all_inquiries_admin_legacy(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status_filter: Optional[InquiryStatus] = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    모든 문의 조회 (관리자 전용) - 레거시 엔드포인트
    """
    query = db.query(Inquiry)
    
    if status_filter:
        query = query.filter(Inquiry.status == status_filter)
    
    total = query.count()
    inquiries = query.order_by(Inquiry.created_at.desc()).offset(skip).limit(limit).all()
    
    # 사용자 이메일 추가
    for inquiry in inquiries:
        inquiry.user_email = inquiry.user.email if inquiry.user else None
    
    return InquiryListResponse(
        total=total,
        inquiries=inquiries
    )


@router.get("/admin/{inquiry_id}", response_model=InquiryResponse)
def get_inquiry_admin(
    inquiry_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    문의 상세 조회 (관리자 전용)
    """
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()
    
    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    
    # 사용자 이메일 추가
    inquiry.user_email = inquiry.user.email if inquiry.user else None
    
    return inquiry


@router.post("/admin/{inquiry_id}/reply", response_model=InquiryResponse)
def answer_inquiry(
    inquiry_id: int,
    answer_data: InquiryAnswer,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    문의 답변 작성 (관리자 전용)
    - 프론트엔드에서 /reply 경로로 호출
    """
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()
    
    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    
    return _save_admin_reply(inquiry, answer_data, db)


@router.post("/admin/{inquiry_id}/answer", response_model=InquiryResponse)
def answer_inquiry_legacy(
    inquiry_id: int,
    answer_data: InquiryAnswer,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    문의 답변 작성 (관리자 전용) - 레거시 엔드포인트
    """
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()
    
    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    
    return _save_admin_reply(inquiry, answer_data, db)


@router.post("/admin/{inquiry_id}/request-additional-info", response_model=InquiryResponse)
def request_partnership_additional_info(
    inquiry_id: int,
    answer_data: InquiryAnswer,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()

    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    if not _is_partnership_inquiry(inquiry):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="제휴 문의에만 사용할 수 있습니다."
        )

    inquiry.status = InquiryStatus.pending
    inquiry.admin_reply = f"[추가 자료 요청]\n{answer_data.admin_reply.strip()}"
    inquiry.replied_at = datetime.utcnow()

    create_partnership_additional_info_requested_notification(
        db,
        user_id=inquiry.user_id,
        inquiry_id=inquiry.id,
        request_message=answer_data.admin_reply,
    )

    maybe_notify_admin_inquiry_backlog(db)
    db.commit()
    db.refresh(inquiry)
    return inquiry


@router.put("/admin/{inquiry_id}/status", response_model=InquiryResponse)
def update_inquiry_status(
    inquiry_id: int,
    payload: InquiryStatusUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()

    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )

    previous_status = inquiry.status
    inquiry.status = payload.status
    if payload.admin_note:
        inquiry.admin_reply = (payload.admin_note or "").strip()
        inquiry.replied_at = datetime.utcnow()

    if previous_status != payload.status:
        create_inquiry_status_changed_notification(
            db,
            user_id=inquiry.user_id,
            inquiry_id=inquiry.id,
            old_status=_status_label(previous_status),
            new_status=_status_label(payload.status),
        )

    maybe_notify_admin_inquiry_backlog(db)
    db.commit()
    db.refresh(inquiry)
    return inquiry


@router.delete("/admin/{inquiry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inquiry_admin(
    inquiry_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    문의 삭제 (관리자 전용)
    """
    inquiry = db.query(Inquiry).filter(Inquiry.id == inquiry_id).first()
    
    if not inquiry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="문의를 찾을 수 없습니다."
        )
    
    db.delete(inquiry)
    db.commit()
    
    return None


# ==================== 통계 API (관리자) ====================

@router.get("/admin/stats/summary")
def get_inquiry_stats(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    문의 통계 (관리자 전용)
    """
    total = db.query(Inquiry).count()
    pending = db.query(Inquiry).filter(Inquiry.status == InquiryStatus.pending).count()
    completed = db.query(Inquiry).filter(Inquiry.status == InquiryStatus.completed).count()
    
    return {
        "total": total,
        "pending": pending,
        "completed": completed
    }
