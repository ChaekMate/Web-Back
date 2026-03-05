"""
공지사항 API
- 일반 사용자: 공지사항 조회
- 관리자: 공지사항 생성, 수정, 삭제
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from typing import Optional

from app.core.database import get_db
from app.core.auth import get_current_user, require_admin
from app.models.user import User
from app.models.notice import Notice, NoticeType
from app.services.notification_service import (
    create_admin_delivery_failed_notification,
    create_notice_broadcast_notifications,
)
from app.schemas.notice import (
    NoticeCreate,
    NoticeUpdate,
    NoticeResponse,
    NoticeListResponse,
    NoticePreview
)

router = APIRouter(prefix="/api/v1/notices", tags=["notices"])


# ==================== 일반 사용자용 API ====================

@router.get("", response_model=NoticeListResponse)
def get_notices(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    type_filter: Optional[NoticeType] = None,
    db: Session = Depends(get_db)
):
    """
    공지사항 목록 조회 (공개된 공지사항만)
    - type_filter: important, notice, update, event, maintenance
    """
    query = db.query(Notice).filter(Notice.is_published == True)
    
    if type_filter:
        query = query.filter(Notice.type == type_filter)
    
    total = query.count()
    notices = query.order_by(Notice.created_at.desc()).offset(skip).limit(limit).all()
    
    return NoticeListResponse(
        total=total,
        notices=notices
    )


@router.get("/{notice_id}", response_model=NoticeResponse)
def get_notice(
    notice_id: int,
    db: Session = Depends(get_db)
):
    """
    공지사항 상세 조회
    조회 시 view_count 증가
    """
    notice = db.query(Notice).filter(
        Notice.id == notice_id,
        Notice.is_published == True
    ).first()
    
    if not notice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="공지사항을 찾을 수 없습니다."
        )
    
    # 조회수 증가
    notice.view_count += 1
    db.commit()
    db.refresh(notice)
    
    return notice


# ==================== 관리자용 API ====================

@router.post("/admin", response_model=NoticeResponse, status_code=status.HTTP_201_CREATED)
def create_notice(
    notice_data: NoticeCreate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    공지사항 작성 (관리자 전용)
    """
    new_notice = Notice(
        author_id=current_user.id,
        type=notice_data.type,
        title=notice_data.title,
        content=notice_data.content,
        is_published=notice_data.is_published
    )
    
    db.add(new_notice)
    db.commit()
    db.refresh(new_notice)

    if new_notice.is_published:
        _, failed_count = create_notice_broadcast_notifications(
            db,
            notice_id=new_notice.id,
            notice_type=new_notice.type.value if hasattr(new_notice.type, "value") else str(new_notice.type),
            title=new_notice.title,
            content=new_notice.content,
        )
        create_admin_delivery_failed_notification(db, failed_count=failed_count)
        db.commit()
    
    # 작성자 이메일 추가
    new_notice.author_email = current_user.email
    
    return new_notice


@router.get("/admin/all", response_model=NoticeListResponse)
def get_all_notices_admin(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    type_filter: Optional[NoticeType] = None,
    is_published: Optional[bool] = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    모든 공지사항 조회 (관리자 전용)
    미공개 공지사항도 포함
    """
    query = db.query(Notice)
    
    if type_filter:
        query = query.filter(Notice.type == type_filter)
    
    if is_published is not None:
        query = query.filter(Notice.is_published == is_published)
    
    total = query.count()
    notices = query.order_by(Notice.created_at.desc()).offset(skip).limit(limit).all()
    
    # 작성자 이메일 추가
    for notice in notices:
        notice.author_email = notice.author.email if notice.author else None
    
    return NoticeListResponse(
        total=total,
        notices=notices
    )


@router.get("/admin/{notice_id}", response_model=NoticeResponse)
def get_notice_admin(
    notice_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    공지사항 상세 조회 (관리자 전용)
    미공개 공지사항도 조회 가능
    """
    notice = db.query(Notice).filter(Notice.id == notice_id).first()
    
    if not notice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="공지사항을 찾을 수 없습니다."
        )
    
    # 작성자 이메일 추가
    notice.author_email = notice.author.email if notice.author else None
    
    return notice


@router.put("/admin/{notice_id}", response_model=NoticeResponse)
def update_notice(
    notice_id: int,
    notice_data: NoticeUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    공지사항 수정 (관리자 전용)
    """
    notice = db.query(Notice).filter(Notice.id == notice_id).first()
    
    if not notice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="공지사항을 찾을 수 없습니다."
        )

    was_published = bool(notice.is_published)
    previous_title = notice.title or ""
    previous_content = notice.content or ""
    previous_type = notice.type.value if hasattr(notice.type, "value") else str(notice.type)
    
    # 수정할 필드만 업데이트
    update_data = notice_data.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(notice, field, value)
    
    db.commit()
    db.refresh(notice)

    current_type = notice.type.value if hasattr(notice.type, "value") else str(notice.type)
    content_changed = (
        previous_title != notice.title
        or previous_content != notice.content
        or previous_type != current_type
    )
    should_broadcast = bool(notice.is_published) and (not was_published or content_changed)
    if should_broadcast:
        _, failed_count = create_notice_broadcast_notifications(
            db,
            notice_id=notice.id,
            notice_type=current_type,
            title=notice.title,
            content=notice.content,
        )
        create_admin_delivery_failed_notification(db, failed_count=failed_count)
        db.commit()
    
    # 작성자 이메일 추가
    notice.author_email = notice.author.email if notice.author else None
    
    return notice


@router.delete("/admin/{notice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_notice(
    notice_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    공지사항 삭제 (관리자 전용)
    """
    notice = db.query(Notice).filter(Notice.id == notice_id).first()
    
    if not notice:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="공지사항을 찾을 수 없습니다."
        )
    
    db.delete(notice)
    db.commit()
    
    return None


# ==================== 통계 API (관리자) ====================

@router.get("/admin/stats/summary")
def get_notice_stats(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    공지사항 통계 (관리자 전용)
    """
    total = db.query(Notice).count()
    published = db.query(Notice).filter(Notice.is_published == True).count()
    unpublished = db.query(Notice).filter(Notice.is_published == False).count()
    
    # 유형별 통계
    by_type = {}
    for notice_type in NoticeType:
        count = db.query(Notice).filter(Notice.type == notice_type).count()
        by_type[notice_type.value] = count
    
    return {
        "total": total,
        "published": published,
        "unpublished": unpublished,
        "by_type": by_type
    }
