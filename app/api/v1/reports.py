"""
콘텐츠 신고 API
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, require_admin
from app.core.database import get_db
from app.models.content_report import ContentReport, ContentReportStatus
from app.models.user import User
from app.schemas.report import (
    ContentReportCreateRequest,
    ContentReportListResponse,
    ContentReportResponse,
    ContentReportStatusUpdateRequest,
)
from app.services.notification_service import create_admin_report_received_notification

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.post("", response_model=ContentReportResponse, status_code=status.HTTP_201_CREATED)
def create_report(
    payload: ContentReportCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = ContentReport(
        reporter_id=current_user.id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        reason=payload.reason.strip(),
        details=(payload.details or "").strip() or None,
        status=ContentReportStatus.open,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    create_admin_report_received_notification(
        db,
        report_id=row.id,
        target_type=row.target_type.value,
        target_id=row.target_id,
        reason=row.reason,
    )
    db.commit()

    return row


@router.get("/my", response_model=ContentReportListResponse)
def get_my_reports(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(ContentReport).filter(ContentReport.reporter_id == current_user.id)
    total = query.count()
    items = query.order_by(ContentReport.created_at.desc(), ContentReport.id.desc()).offset(skip).limit(limit).all()
    return {"total": total, "items": items}


@router.get("/admin", response_model=ContentReportListResponse)
def get_reports_admin(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status_filter: ContentReportStatus | None = None,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(ContentReport)
    if status_filter:
        query = query.filter(ContentReport.status == status_filter)
    total = query.count()
    items = query.order_by(ContentReport.created_at.desc(), ContentReport.id.desc()).offset(skip).limit(limit).all()
    return {"total": total, "items": items}


@router.put("/admin/{report_id}/status", response_model=ContentReportResponse)
def update_report_status(
    report_id: int,
    payload: ContentReportStatusUpdateRequest,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.query(ContentReport).filter(ContentReport.id == report_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")

    row.status = payload.status
    db.commit()
    db.refresh(row)
    return row

