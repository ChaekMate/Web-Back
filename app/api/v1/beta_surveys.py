from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, require_admin
from app.core.database import get_db
from app.models.beta_survey import BetaSurvey, BetaSurveyUsageLevel
from app.models.user import User
from app.schemas.beta_survey import (
    BetaSurveyCreate,
    BetaSurveyListResponse,
    BetaSurveyResponse,
    BetaSurveyStatsResponse,
)

router = APIRouter(prefix="/api/v1/beta-surveys", tags=["beta-surveys"])


@router.post("", response_model=BetaSurveyResponse, status_code=status.HTTP_201_CREATED)
def create_beta_survey(
    payload: BetaSurveyCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.query(BetaSurvey.id).filter(BetaSurvey.user_id == current_user.id).first()
    if existing:
        raise HTTPException(status_code=409, detail="객관식 설문은 계정당 1회만 참여할 수 있습니다.")

    nickname = (payload.nickname or "").strip() or (current_user.name or "").strip() or "사용자"

    survey = BetaSurvey(
        user_id=current_user.id,
        nickname=nickname,
        usage_level=payload.usage_level,
        satisfaction=payload.satisfaction,
        opinion=payload.opinion.strip(),
    )

    db.add(survey)
    db.commit()
    db.refresh(survey)
    return survey


@router.get("/my", response_model=BetaSurveyListResponse)
def get_my_beta_surveys(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(BetaSurvey).filter(BetaSurvey.user_id == current_user.id)
    total = query.count()
    surveys = query.order_by(BetaSurvey.created_at.desc()).offset(skip).limit(limit).all()
    return BetaSurveyListResponse(total=total, surveys=surveys)


@router.get("/admin", response_model=BetaSurveyListResponse)
def get_all_beta_surveys_admin(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(BetaSurvey)
    total = query.count()
    surveys = query.order_by(BetaSurvey.created_at.desc()).offset(skip).limit(limit).all()

    for survey in surveys:
        profile = survey.user.mypage_profile if survey.user else None
        phone_row = survey.user.phone_number_row if survey.user else None
        survey.user_email = survey.user.email if survey.user else None
        survey.user_name = survey.user.name if survey.user else None
        survey.user_nickname = survey.user.nickname if survey.user else None
        survey.user_phone_number = phone_row.phone_number if phone_row else None
        survey.user_birth_date = profile.birth_date.isoformat() if profile and profile.birth_date else None
        survey.user_gender = profile.gender if profile else None
        survey.user_gender_label = (
            {
                "male": "남성",
                "female": "여성",
                "other": "기타",
            }.get((profile.gender or "").strip().lower(), profile.gender)
            if profile and profile.gender
            else None
        )

    return BetaSurveyListResponse(total=total, surveys=surveys)


@router.get("/admin/stats/summary", response_model=BetaSurveyStatsResponse)
def get_beta_survey_stats_admin(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    total = db.query(func.count(BetaSurvey.id)).scalar() or 0
    daily = db.query(func.count(BetaSurvey.id)).filter(BetaSurvey.usage_level == BetaSurveyUsageLevel.daily).scalar() or 0
    weekly = db.query(func.count(BetaSurvey.id)).filter(BetaSurvey.usage_level == BetaSurveyUsageLevel.weekly).scalar() or 0
    first = db.query(func.count(BetaSurvey.id)).filter(BetaSurvey.usage_level == BetaSurveyUsageLevel.first).scalar() or 0

    return BetaSurveyStatsResponse(total=total, daily=daily, weekly=weekly, first=first)
