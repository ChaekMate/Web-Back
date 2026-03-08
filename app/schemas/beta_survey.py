from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.beta_survey import BetaSurveyUsageLevel


class BetaSurveyCreate(BaseModel):
    nickname: Optional[str] = Field(default=None, max_length=100)
    usage_level: BetaSurveyUsageLevel
    satisfaction: int = Field(..., ge=1, le=5)
    opinion: str = Field(..., min_length=1, max_length=5000)


class BetaSurveyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    nickname: str
    user_name: Optional[str] = None
    user_nickname: Optional[str] = None
    usage_level: BetaSurveyUsageLevel
    satisfaction: int
    opinion: str
    created_at: datetime
    updated_at: datetime
    user_email: Optional[str] = None
    user_phone_number: Optional[str] = None
    user_birth_date: Optional[str] = None
    user_gender: Optional[str] = None
    user_gender_label: Optional[str] = None

class BetaSurveyListResponse(BaseModel):
    total: int
    surveys: list[BetaSurveyResponse]


class BetaSurveyStatsResponse(BaseModel):
    total: int
    daily: int
    weekly: int
    first: int
