import json
import secrets
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.auth import require_admin
from app.core.admin import SUPER_ADMIN_EMAILS
from app.core.database import get_db
from app.models.ai_discussion_session import AIDiscussionSession
from app.models.admin_memo import AdminMemo
from app.models.admin_memo_comment import AdminMemoComment
from app.models.beta_access_code import BetaAccessCode
from app.models.beta_survey import BetaSurvey
from app.models.book import Book
from app.models.book_review import BookReview
from app.models.book_review_comment import BookReviewComment
from app.models.book_review_helpful_vote import BookReviewHelpfulVote
from app.models.content_report import ContentReport
from app.models.inquiry import Inquiry, InquiryStatus
from app.models.mypage_profile import MyPageProfile
from app.models.mypage_setting import MyPageSetting
from app.models.notification import Notification
from app.models.recommendation_failure_case import RecommendationFailureCase
from app.models.recommendation_history import RecommendationHistory
from app.models.book import Book
from app.models.sentence_comment import SentenceComment
from app.models.sentence_post import SentencePost
from app.models.sentence_user_action import SentenceUserAction
from app.models.user import User
from app.models.user_follow import UserFollow
from app.models.user_personalization_consent import UserPersonalizationConsent
from app.models.user_phone_number import UserPhoneNumber
from app.models.user_taste_profile import UserTasteProfile
from app.models.wishlist import Wishlist

router = APIRouter(prefix="/api/v1/admin/erp", tags=["erp"])

TOKEN_CHAR_DIVISOR = 2
ESTIMATED_KRW_PER_MILLION_TOKENS = 1620
BETA_ACCESS_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _shorten(value: str | None, limit: int = 96) -> str:
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1]}…"


def _estimate_tokens_from_chars(char_count: int | None) -> int:
    return int(round((char_count or 0) / TOKEN_CHAR_DIVISOR))


def _estimate_cost_krw(token_count: int | None) -> int:
    tokens = int(token_count or 0)
    return int(round(tokens * ESTIMATED_KRW_PER_MILLION_TOKENS / 1_000_000))


def _serialize_admin_memo_comment(comment: AdminMemoComment) -> dict[str, Any]:
    return {
        "id": int(comment.id),
        "content": comment.content,
        "created_at": _iso(comment.created_at),
        "updated_at": _iso(comment.updated_at),
        "author": {
            "id": int(comment.author.id) if comment.author else None,
            "name": comment.author.name if comment.author else "알 수 없음",
            "email": comment.author.email if comment.author else None,
        },
    }


def _serialize_admin_memo(memo: AdminMemo) -> dict[str, Any]:
    return {
        "id": int(memo.id),
        "content": memo.content,
        "created_at": _iso(memo.created_at),
        "updated_at": _iso(memo.updated_at),
        "author": {
            "id": int(memo.author.id) if memo.author else None,
            "name": memo.author.name if memo.author else "알 수 없음",
            "email": memo.author.email if memo.author else None,
        },
        "comments": [_serialize_admin_memo_comment(comment) for comment in memo.comments],
    }


def _serialize_beta_access_code(row: BetaAccessCode) -> dict[str, Any]:
    remaining_uses = None
    if row.max_uses is not None:
        remaining_uses = max(int(row.max_uses) - int(row.used_count or 0), 0)

    is_expired = bool(row.expires_at and row.expires_at < datetime.utcnow())
    creator = _serialize_user_identity(row.created_by_user)
    assigned_user = _serialize_user_identity(row.assigned_user)
    access_state_label = "계정 귀속 완료" if row.assigned_user_id else "미사용"
    if not row.is_active:
        access_state_label = "비활성"
    elif is_expired:
        access_state_label = "만료"

    return {
        "id": int(row.id),
        "code": row.code,
        "label": row.label,
        "description": row.description,
        "max_uses": int(row.max_uses) if row.max_uses is not None else None,
        "used_count": int(row.used_count or 0),
        "remaining_uses": remaining_uses,
        "is_active": bool(row.is_active),
        "is_expired": is_expired,
        "assigned_at": _iso(row.assigned_at),
        "assigned_user_id": int(row.assigned_user_id) if row.assigned_user_id is not None else None,
        "access_state_label": access_state_label,
        "expires_at": _iso(row.expires_at),
        "last_used_at": _iso(row.last_used_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "created_by": {
            "id": creator["id"],
            "name": creator["name"],
            "nickname": creator["nickname"],
            "email": creator["email"],
        },
        "assigned_user": {
            "id": assigned_user["id"],
            "name": assigned_user["name"],
            "nickname": assigned_user["nickname"],
            "email": assigned_user["email"],
        },
    }


def _generate_beta_access_code(db: Session, length: int = 8) -> str:
    for _ in range(20):
        code = "".join(secrets.choice(BETA_ACCESS_CODE_ALPHABET) for _ in range(length))
        exists = db.query(BetaAccessCode.id).filter(BetaAccessCode.code == code).first()
        if not exists:
            return code
    raise HTTPException(status_code=500, detail="베타 코드 생성에 실패했습니다.")


def _parse_optional_datetime(raw_value: str | None) -> datetime | None:
    value = (raw_value or "").strip()
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone().replace(tzinfo=None)
        return parsed
    except ValueError as error:
        raise HTTPException(status_code=400, detail="만료 일시 형식이 올바르지 않습니다.") from error


def _parse_int_list(raw: str | None) -> list[int]:
    if not raw:
        return []
    values: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if token.isdigit():
            values.append(int(token))
    return values


def _oauth_provider_label(value: str | None) -> str:
    mapping = {
        "google": "구글",
        "kakao": "카카오",
        "naver": "네이버",
        "local": "자체계정",
        "": "자체계정",
        None: "자체계정",
    }
    return mapping.get(value, str(value))


def _visibility_label(value: str | None) -> str:
    mapping = {
        "public": "전체 공개",
        "private": "비공개",
        "followers": "팔로워 공개",
    }
    return mapping.get(value, str(value or "-"))


def _theme_label(value: str | None) -> str:
    mapping = {
        "work": "일과 커리어",
        "healing": "힐링",
        "growth": "성장",
        "goals": "목표 달성",
    }
    return mapping.get((value or "").strip().lower(), str(value or "-"))


def _category_label(value: str | None) -> str:
    mapping = {
        "novel": "소설",
        "humanities": "인문",
        "economics": "경제/경영",
        "science": "과학",
        "art": "예술",
        "essay": "에세이",
        "self-improvement": "자기계발",
        "history": "역사",
        "philosophy": "철학",
        "technology": "기술",
        "children": "아동",
        "comic": "만화",
    }
    return mapping.get((value or "").strip().lower(), str(value or "-"))


def _gender_label(value: str | None) -> str | None:
    normalized = (value or "").strip().lower()
    if not normalized:
        return None

    mapping = {
        "male": "남성",
        "female": "여성",
        "other": "기타",
    }
    return mapping.get(normalized, value)


def _date_only(value) -> str | None:
    return value.isoformat() if value else None


def _serialize_user_identity(user: User | None) -> dict[str, Any]:
    if not user:
        return {
            "id": None,
            "name": None,
            "nickname": None,
            "email": None,
            "phone_number": None,
            "birth_date": None,
            "gender": None,
            "gender_label": None,
            "oauth_provider": None,
            "oauth_provider_label": None,
        }

    profile = getattr(user, "mypage_profile", None)
    phone_row = getattr(user, "phone_number_row", None)
    gender = profile.gender if profile else None

    return {
        "id": int(user.id),
        "name": user.name,
        "nickname": user.nickname or user.name,
        "email": user.email,
        "phone_number": phone_row.phone_number if phone_row else None,
        "birth_date": _date_only(profile.birth_date) if profile else None,
        "gender": gender,
        "gender_label": _gender_label(gender),
        "oauth_provider": user.oauth_provider or "local",
        "oauth_provider_label": _oauth_provider_label(user.oauth_provider or "local"),
    }


def _build_user_identity_lines(user: User | None) -> list[str]:
    identity = _serialize_user_identity(user)
    return [
        f"이름: {identity['name'] or '-'}",
        f"닉네임: {identity['nickname'] or '-'}",
        f"이메일: {identity['email'] or '-'}",
        f"전화번호: {identity['phone_number'] or '-'}",
        f"생년월일: {identity['birth_date'] or '-'}",
        f"성별: {identity['gender_label'] or '-'}",
        f"로그인 방식: {identity['oauth_provider_label'] or '-'}",
    ]


def _format_user_activity_actor(user: User | None, extra: str | None = None) -> str:
    identity = _serialize_user_identity(user)
    parts = [
        f"닉네임 {identity['nickname'] or '-'}",
        f"이름 {identity['name'] or '-'}",
        f"이메일 {identity['email'] or '-'}",
        f"전화번호 {identity['phone_number'] or '-'}",
        f"생년월일 {identity['birth_date'] or '-'}",
        f"성별 {identity['gender_label'] or '-'}",
    ]
    if extra:
        parts.append(extra)
    return " / ".join(parts)


def _load_weighted_preferences(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _format_weighted_preferences(rows: list[dict[str, Any]], labeler) -> list[str]:
    formatted: list[str] = []
    for row in rows:
        name = labeler(str(row.get("name") or ""))
        weight = row.get("weight")
        if isinstance(weight, (int, float)):
            formatted.append(f"{name} ({round(float(weight) * 100)}%)")
        else:
            formatted.append(name)
    return formatted


def _build_korean_profile_summary(
    preferred_themes: list[str],
    preferred_categories: list[str],
    fallback: str | None,
) -> str:
    theme_text = ", ".join(preferred_themes[:3]) if preferred_themes else "분석된 선호 테마가 없습니다"
    category_text = ", ".join(preferred_categories[:3]) if preferred_categories else "분석된 선호 카테고리가 없습니다"

    if preferred_themes and preferred_categories:
        return f"선호 테마는 {theme_text} 중심입니다. 선호 카테고리는 {category_text} 성향이 강합니다."
    if preferred_themes:
        return f"선호 테마는 {theme_text} 중심입니다."
    if preferred_categories:
        return f"선호 카테고리는 {category_text} 성향이 강합니다."
    return fallback or "요약 정보가 없습니다."


def _build_taste_profile_summary(taste_profile: UserTasteProfile | None) -> str | None:
    if not taste_profile:
        return None

    preferred_themes = _format_weighted_preferences(
        _load_weighted_preferences(taste_profile.preferred_themes),
        _theme_label,
    )
    preferred_categories = _format_weighted_preferences(
        _load_weighted_preferences(taste_profile.preferred_categories),
        _category_label,
    )
    return _build_korean_profile_summary(
        preferred_themes,
        preferred_categories,
        taste_profile.profile_summary,
    )


def _get_recommendation_token_map(
    db: Session,
    user_ids: list[int] | None = None,
    since: datetime | None = None,
) -> dict[int, int]:
    char_expr = (
        func.coalesce(func.length(func.coalesce(RecommendationHistory.user_message, "")), 0)
        + func.coalesce(func.length(func.coalesce(RecommendationHistory.ai_response, "")), 0)
    )
    query = db.query(
        RecommendationHistory.user_id,
        func.coalesce(func.sum(char_expr), 0).label("char_count"),
    )
    if user_ids is not None:
        if not user_ids:
            return {}
        query = query.filter(RecommendationHistory.user_id.in_(user_ids))
    if since is not None:
        query = query.filter(RecommendationHistory.created_at >= since)

    rows = query.group_by(RecommendationHistory.user_id).all()
    return {int(user_id): _estimate_tokens_from_chars(char_count) for user_id, char_count in rows}


def _get_discussion_token_map(
    db: Session,
    user_ids: list[int] | None = None,
    since: datetime | None = None,
) -> dict[int, int]:
    char_expr = (
        func.coalesce(func.length(func.coalesce(AIDiscussionSession.topic, "")), 0)
        + func.coalesce(func.length(func.coalesce(AIDiscussionSession.context_chunks, "")), 0)
        + func.coalesce(func.length(func.coalesce(AIDiscussionSession.context_sources, "")), 0)
        + func.coalesce(func.length(func.coalesce(AIDiscussionSession.conversation_history, "")), 0)
    )
    query = db.query(
        AIDiscussionSession.user_id,
        func.coalesce(func.sum(char_expr), 0).label("char_count"),
    )
    if user_ids is not None:
        if not user_ids:
            return {}
        query = query.filter(AIDiscussionSession.user_id.in_(user_ids))
    if since is not None:
        query = query.filter(AIDiscussionSession.updated_at >= since)

    rows = query.group_by(AIDiscussionSession.user_id).all()
    return {int(user_id): _estimate_tokens_from_chars(char_count) for user_id, char_count in rows}


def _merge_token_maps(*maps: dict[int, int]) -> dict[int, int]:
    result: dict[int, int] = {}
    for current in maps:
        for user_id, value in current.items():
            result[user_id] = result.get(user_id, 0) + int(value or 0)
    return result


def _partnership_inquiry_filter():
    return Inquiry.title.like("[제휴문의]%")


def _beta_feedback_inquiry_filter():
    return Inquiry.title.like("[베타 의견]%")


def _general_inquiry_filter():
    return or_(
        Inquiry.title.is_(None),
        (~Inquiry.title.like("[제휴문의]%")) & (~Inquiry.title.like("[베타 의견]%")),
    )


def _build_count_map(
    db: Session,
    model: Any,
    user_ids: list[int],
    timestamp_column: Any,
) -> dict[int, dict[str, Any]]:
    if not user_ids:
        return {}

    rows = (
        db.query(
            model.user_id,
            func.count(model.id).label("count"),
            func.max(timestamp_column).label("last_at"),
        )
        .filter(model.user_id.in_(user_ids))
        .group_by(model.user_id)
        .all()
    )
    return {
        int(user_id): {
            "count": int(count or 0),
            "last_at": last_at,
        }
        for user_id, count, last_at in rows
    }


def _build_inquiry_count_map(
    db: Session,
    user_ids: list[int],
) -> dict[int, dict[str, Any]]:
    if not user_ids:
        return {}

    rows = (
        db.query(
            Inquiry.user_id,
            func.count(Inquiry.id).label("count"),
            func.max(Inquiry.created_at).label("last_at"),
        )
        .filter(Inquiry.user_id.in_(user_ids))
        .filter(_general_inquiry_filter())
        .group_by(Inquiry.user_id)
        .all()
    )
    return {
        int(user_id): {
            "count": int(count or 0),
            "last_at": last_at,
        }
        for user_id, count, last_at in rows
    }


def _build_user_summary(
    user: User,
    inquiry_stats: dict[int, dict[str, Any]],
    recommendation_stats: dict[int, dict[str, Any]],
    discussion_stats: dict[int, dict[str, Any]],
    post_stats: dict[int, dict[str, Any]],
    comment_stats: dict[int, dict[str, Any]],
    action_stats: dict[int, dict[str, Any]],
    token_total_map: dict[int, int],
    token_recent_map: dict[int, int],
) -> dict[str, Any]:
    settings = user.mypage_setting
    consent = user.personalization_consent
    taste_profile = user.taste_profile
    profile = user.mypage_profile
    identity = _serialize_user_identity(user)
    user_id = int(user.id)

    last_activity_candidates = [
        user.updated_at,
        user.created_at,
        settings.updated_at if settings else None,
        taste_profile.updated_at if taste_profile else None,
        consent.updated_at if consent else None,
        inquiry_stats.get(user_id, {}).get("last_at"),
        recommendation_stats.get(user_id, {}).get("last_at"),
        discussion_stats.get(user_id, {}).get("last_at"),
        post_stats.get(user_id, {}).get("last_at"),
        comment_stats.get(user_id, {}).get("last_at"),
        action_stats.get(user_id, {}).get("last_at"),
    ]
    valid_last_activity = [value for value in last_activity_candidates if value is not None]
    last_activity_at = max(valid_last_activity) if valid_last_activity else None
    taste_profile_summary = _build_taste_profile_summary(taste_profile)

    return {
        "id": user_id,
        "name": identity["name"],
        "nickname": identity["nickname"],
        "email": identity["email"],
        "phone_number": identity["phone_number"],
        "birth_date": identity["birth_date"],
        "gender": identity["gender"],
        "gender_label": identity["gender_label"],
        "profile_image": profile.avatar_url if profile else None,
        "oauth_provider": user.oauth_provider or "local",
        "is_admin": bool(user.is_admin),
        "is_active": bool(user.is_active),
        "created_at": _iso(user.created_at),
        "updated_at": _iso(user.updated_at),
        "last_activity_at": _iso(last_activity_at),
        "consents": {
            "email_notice": bool(settings.email_notice) if settings else False,
            "sms_notice": bool(settings.sms_notice) if settings else False,
            "marketing_notice": bool(settings.marketing_notice) if settings else False,
            "personalization_status": (consent.consent_status if consent else "pending") or "pending",
        },
        "taste_profile": {
            "ready": taste_profile is not None,
            "summary": taste_profile_summary,
            "confidence_score": float(taste_profile.confidence_score or 0.0) if taste_profile else 0.0,
            "updated_at": _iso(taste_profile.updated_at) if taste_profile else None,
        },
        "activity_counts": {
            "inquiries": inquiry_stats.get(user_id, {}).get("count", 0),
            "recommendations": recommendation_stats.get(user_id, {}).get("count", 0),
            "discussions": discussion_stats.get(user_id, {}).get("count", 0),
            "sentence_posts": post_stats.get(user_id, {}).get("count", 0),
            "sentence_comments": comment_stats.get(user_id, {}).get("count", 0),
            "sentence_actions": action_stats.get(user_id, {}).get("count", 0),
        },
        "ai_token_usage": {
            "estimated_total": token_total_map.get(user_id, 0),
            "estimated_30d": token_recent_map.get(user_id, 0),
            "estimated_total_cost_krw": _estimate_cost_krw(token_total_map.get(user_id, 0)),
            "estimated_30d_cost_krw": _estimate_cost_krw(token_recent_map.get(user_id, 0)),
        },
    }


def _build_recent_activities(
    db: Session,
    user_id: int,
    skip: int = 0,
    limit: int = 18,
) -> tuple[list[dict[str, Any]], int]:
    items: list[tuple[datetime, dict[str, Any]]] = []

    recommendation_rows = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == user_id)
        .order_by(RecommendationHistory.created_at.desc(), RecommendationHistory.id.desc())
        .all()
    )
    for row in recommendation_rows:
        if not row.created_at:
            continue
        items.append(
            (
                row.created_at,
                {
                    "kind": "recommendation",
                    "label": "AI 추천",
                    "created_at": _iso(row.created_at),
                    "message": _shorten(row.user_message, 84),
                    "meta": f"추천 기록 #{row.id}",
                },
            )
        )

    discussion_rows = (
        db.query(AIDiscussionSession)
        .filter(AIDiscussionSession.user_id == user_id)
        .order_by(AIDiscussionSession.updated_at.desc(), AIDiscussionSession.id.desc())
        .all()
    )
    for row in discussion_rows:
        reference_dt = row.updated_at or row.created_at
        if not reference_dt:
            continue
        items.append(
            (
                reference_dt,
                {
                    "kind": "discussion",
                    "label": "AI 토론",
                    "created_at": _iso(reference_dt),
                    "message": _shorten(row.topic, 84),
                    "meta": f"턴 수 {row.turn_count}",
                },
            )
        )

    post_rows = (
        db.query(SentencePost)
        .filter(SentencePost.user_id == user_id)
        .order_by(SentencePost.created_at.desc(), SentencePost.id.desc())
        .all()
    )
    for row in post_rows:
        if not row.created_at:
            continue
        items.append(
            (
                row.created_at,
                {
                    "kind": "sentence_post",
                    "label": "문장 SNS 작성",
                    "created_at": _iso(row.created_at),
                    "message": _shorten(row.sentence_text, 84),
                    "meta": f"게시글 #{row.id}",
                },
            )
        )

    comment_rows = (
        db.query(SentenceComment)
        .filter(SentenceComment.user_id == user_id)
        .order_by(SentenceComment.created_at.desc(), SentenceComment.id.desc())
        .all()
    )
    for row in comment_rows:
        if not row.created_at:
            continue
        items.append(
            (
                row.created_at,
                {
                    "kind": "sentence_comment",
                    "label": "문장 SNS 댓글",
                    "created_at": _iso(row.created_at),
                    "message": _shorten(row.content, 84),
                    "meta": f"게시글 #{row.post_id}",
                },
            )
        )

    action_rows = (
        db.query(SentenceUserAction)
        .filter(SentenceUserAction.user_id == user_id)
        .order_by(SentenceUserAction.created_at.desc(), SentenceUserAction.id.desc())
        .all()
    )
    for row in action_rows:
        if not row.created_at:
            continue
        action_label = "좋아요" if row.action_type == "like" else "저장"
        items.append(
            (
                row.created_at,
                {
                    "kind": row.action_type,
                    "label": f"문장 SNS {action_label}",
                    "created_at": _iso(row.created_at),
                    "message": f"게시글 #{row.post_id}에 {action_label} 처리",
                    "meta": f"활동 #{row.id}",
                },
            )
        )

    inquiry_rows = (
        db.query(Inquiry)
        .filter(Inquiry.user_id == user_id)
        .filter(_general_inquiry_filter())
        .order_by(Inquiry.created_at.desc(), Inquiry.id.desc())
        .all()
    )
    for row in inquiry_rows:
        if not row.created_at:
            continue
        items.append(
            (
                row.created_at,
                {
                    "kind": "inquiry",
                    "label": "문의 접수",
                    "created_at": _iso(row.created_at),
                    "message": _shorten(row.title, 84),
                    "meta": "제휴 문의" if (row.title or "").startswith("[제휴문의]") else "일반 문의",
                },
            )
        )

    items.sort(key=lambda value: value[0], reverse=True)
    total = len(items)
    return [item for _, item in items[skip : skip + limit]], total


@router.get("/summary")
def get_erp_summary(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    seven_days_ago = datetime.utcnow() - timedelta(days=7)

    recommendation_tokens = _merge_token_maps(_get_recommendation_token_map(db), _get_discussion_token_map(db))
    recent_tokens = _merge_token_maps(
        _get_recommendation_token_map(db, since=seven_days_ago),
        _get_discussion_token_map(db, since=seven_days_ago),
    )

    recent_inquiries = (
        db.query(Inquiry)
        .options(
            joinedload(Inquiry.user).joinedload(User.phone_number_row),
            joinedload(Inquiry.user).joinedload(User.mypage_profile),
        )
        .order_by(Inquiry.created_at.desc(), Inquiry.id.desc())
        .limit(6)
        .all()
    )

    recent_inquiry_items = []
    for row in recent_inquiries:
        user_identity = _serialize_user_identity(row.user)
        recent_inquiry_items.append(
            {
                "id": row.id,
                "title": row.title,
                "status": row.status.value if hasattr(row.status, "value") else str(row.status),
                "user_name": user_identity["name"],
                "user_nickname": user_identity["nickname"],
                "user_email": user_identity["email"],
                "user_phone_number": user_identity["phone_number"],
                "user_birth_date": user_identity["birth_date"],
                "user_gender": user_identity["gender"],
                "user_gender_label": user_identity["gender_label"],
                "created_at": _iso(row.created_at),
                "is_partnership": (row.title or "").startswith("[제휴문의]"),
            }
        )

    return {
        "summary": {
            "total_users": db.query(User).count(),
            "active_users": db.query(User).filter(User.is_active.is_(True)).count(),
            "admin_users": db.query(User)
            .filter(User.is_active.is_(True))
            .filter((User.is_admin.is_(True)) | (User.email.in_(list(SUPER_ADMIN_EMAILS))))
            .count(),
            "oauth_users": db.query(User).filter(User.oauth_provider.isnot(None)).count(),
            "marketing_consented_users": db.query(MyPageSetting).filter(MyPageSetting.marketing_notice.is_(True)).count(),
            "personalization_agreed_users": db.query(UserPersonalizationConsent)
            .filter(UserPersonalizationConsent.consent_status == "agreed")
            .count(),
            "taste_profile_users": db.query(UserTasteProfile).count(),
            "total_inquiries": db.query(Inquiry).count(),
            "pending_inquiries": db.query(Inquiry).filter(Inquiry.status == InquiryStatus.pending).count(),
            "completed_inquiries": db.query(Inquiry).filter(Inquiry.status == InquiryStatus.completed).count(),
            "partnership_inquiries": db.query(Inquiry).filter(Inquiry.title.like("[제휴문의]%")).count(),
            "recommendation_runs": db.query(RecommendationHistory).count(),
            "discussion_sessions": db.query(AIDiscussionSession).count(),
            "sentence_posts": db.query(SentencePost).count(),
            "estimated_ai_tokens_total": sum(recommendation_tokens.values()),
            "estimated_ai_tokens_7d": sum(recent_tokens.values()),
            "estimated_ai_cost_total_krw": _estimate_cost_krw(sum(recommendation_tokens.values())),
            "estimated_ai_cost_7d_krw": _estimate_cost_krw(sum(recent_tokens.values())),
        },
        "recent_inquiries": recent_inquiry_items,
        "token_note": "AI 토큰 및 원화 비용은 저장된 프롬프트/응답 및 토론 세션 텍스트 길이와 내부 고정 단가(100만 토큰당 1,620원) 기준 추정치입니다.",
    }


@router.get("/explorer")
def get_erp_explorer(
    type: str = Query(..., alias="type"),
    search: str = Query("", max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    kind = (type or "").strip().lower()
    keyword = (search or "").strip()
    pattern = f"%{keyword}%"

    if kind == "users":
        query = (
            db.query(User)
            .options(
                joinedload(User.phone_number_row),
                joinedload(User.mypage_profile),
            )
            .outerjoin(UserPhoneNumber, UserPhoneNumber.user_id == User.id)
        )
        if keyword:
            filters = [
                User.name.ilike(pattern),
                User.nickname.ilike(pattern),
                User.email.ilike(pattern),
                User.oauth_provider.ilike(pattern),
                UserPhoneNumber.phone_number.ilike(pattern),
            ]
            if keyword.isdigit():
                filters.append(User.id == int(keyword))
            query = query.filter(or_(*filters))
        total = query.count()
        rows = query.order_by(User.created_at.desc(), User.id.desc()).offset(skip).limit(limit).all()
        items = []
        for row in rows:
            user_identity = _serialize_user_identity(row)
            items.append(
                {
                    "id": int(row.id),
                    "title": user_identity["nickname"] or user_identity["name"] or f"사용자 #{row.id}",
                    "subtitle": user_identity["email"] or "-",
                    "meta": f"가입일 {(_iso(row.created_at) or '-')}",
                    "description": f"이름 {user_identity['name'] or '-'} / 전화번호 {user_identity['phone_number'] or '-'} / 생년월일 {user_identity['birth_date'] or '-'} / 성별 {user_identity['gender_label'] or '-'}",
                    "badges": [
                        "활성" if row.is_active else "비활성",
                        "관리자" if (row.is_admin or row.email in SUPER_ADMIN_EMAILS) else "일반",
                        user_identity["oauth_provider_label"] or "로그인 방식 미확인",
                    ],
                    "details": [
                        {
                            "title": "사용자 기본 정보",
                            "items": _build_user_identity_lines(row),
                        },
                    ],
                }
            )

        return {
            "title": "전체 사용자",
            "description": "ERP에서 관리 중인 전체 사용자 계정 목록입니다.",
            "total": total,
            "items": items,
        }

    if kind == "inquiries":
        query = (
            db.query(Inquiry)
            .options(
                joinedload(Inquiry.user).joinedload(User.phone_number_row),
                joinedload(Inquiry.user).joinedload(User.mypage_profile),
            )
            .outerjoin(User, Inquiry.user_id == User.id)
        )
        if keyword:
            query = query.filter(
                or_(
                    Inquiry.title.ilike(pattern),
                    Inquiry.content.ilike(pattern),
                    User.name.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
        total = query.count()
        rows = query.order_by(Inquiry.created_at.desc(), Inquiry.id.desc()).offset(skip).limit(limit).all()
        items = []
        for row in rows:
            user_identity = _serialize_user_identity(row.user)
            items.append(
                {
                    "id": int(row.id),
                    "title": row.title,
                    "subtitle": user_identity["nickname"] or user_identity["name"] or "비로그인 사용자",
                    "meta": _iso(row.created_at) or "-",
                    "description": _shorten(row.content, 160),
                    "badges": [
                        "제휴 문의" if (row.title or "").startswith("[제휴문의]") else "일반 문의",
                        "답변완료" if (row.status == InquiryStatus.completed) else "답변대기",
                    ],
                    "details": [
                        {
                            "title": "문의자 정보",
                            "items": _build_user_identity_lines(row.user) if row.user else ["비로그인 사용자가 남긴 문의입니다."],
                        },
                        {
                            "title": "문의 정보",
                            "items": [
                                f"문의자 이메일: {user_identity['email'] or '-'}",
                                f"등록일: {_iso(row.created_at) or '-'}",
                                f"수정일: {_iso(row.updated_at) or '-'}",
                            ],
                        },
                        {
                            "title": "문의 내용",
                            "items": [row.content or "-"],
                        },
                        {
                            "title": "운영자 답변",
                            "items": [row.admin_reply or "아직 등록된 답변이 없습니다."],
                        },
                    ],
                }
            )

        return {
            "title": "전체 문의",
            "description": "일반 문의와 제휴 문의를 포함한 전체 문의 목록입니다.",
            "total": total,
            "items": items,
        }

    if kind == "ai_tokens":
        user_query = db.query(User).options(joinedload(User.phone_number_row), joinedload(User.mypage_profile))
        if keyword:
            user_query = user_query.filter(or_(User.name.ilike(pattern), User.email.ilike(pattern)))
        users = user_query.all()
        user_ids = [int(user.id) for user in users]
        total_map = _merge_token_maps(
            _get_recommendation_token_map(db, user_ids=user_ids),
            _get_discussion_token_map(db, user_ids=user_ids),
        )
        filtered_users = [user for user in users if total_map.get(int(user.id), 0) > 0]
        filtered_users.sort(key=lambda row: total_map.get(int(row.id), 0), reverse=True)
        total = len(filtered_users)
        rows = filtered_users[skip : skip + limit]
        items = []
        for row in rows:
            user_identity = _serialize_user_identity(row)
            token_total = total_map.get(int(row.id), 0)
            items.append(
                {
                    "id": int(row.id),
                    "title": user_identity["nickname"] or user_identity["name"] or f"사용자 #{row.id}",
                    "subtitle": user_identity["email"] or "-",
                    "meta": f"추정 토큰 {token_total:,}",
                    "description": f"추정 비용 {_estimate_cost_krw(token_total):,}원",
                    "badges": [user_identity["oauth_provider_label"] or "-"],
                    "details": [
                        {
                            "title": "사용자 정보",
                            "items": _build_user_identity_lines(row),
                        },
                        {
                            "title": "AI 사용량",
                            "items": [
                                f"누적 추정 토큰: {token_total:,}",
                                f"누적 추정 비용: {_estimate_cost_krw(token_total):,}원",
                            ],
                        },
                    ],
                }
            )

        return {
            "title": "추정 AI 토큰 사용량",
            "description": "추천/토론 텍스트 기준으로 계산한 사용자별 추정 토큰 및 비용 목록입니다.",
            "total": total,
            "items": items,
        }

    if kind == "taste_profiles":
        query = (
            db.query(UserTasteProfile)
            .options(
                joinedload(UserTasteProfile.user).joinedload(User.phone_number_row),
                joinedload(UserTasteProfile.user).joinedload(User.mypage_profile),
            )
            .join(User, UserTasteProfile.user_id == User.id)
            .outerjoin(MyPageSetting, MyPageSetting.user_id == User.id)
        )
        if keyword:
            query = query.filter(
                or_(
                    User.name.ilike(pattern),
                    User.email.ilike(pattern),
                    UserTasteProfile.profile_summary.ilike(pattern),
                )
            )
        total = query.count()
        rows = query.order_by(UserTasteProfile.updated_at.desc(), UserTasteProfile.id.desc()).offset(skip).limit(limit).all()
        items = []
        for row in rows:
            source_ids = _parse_int_list(row.source_book_ids)
            source_books = []
            preferred_themes = _format_weighted_preferences(
                _load_weighted_preferences(row.preferred_themes),
                _theme_label,
            )
            preferred_categories = _format_weighted_preferences(
                _load_weighted_preferences(row.preferred_categories),
                _category_label,
            )
            korean_summary = _build_korean_profile_summary(
                preferred_themes,
                preferred_categories,
                row.profile_summary,
            )
            if source_ids:
                source_book_rows = db.query(Book).filter(Book.id.in_(source_ids)).all()
                source_book_map = {int(book.id): book for book in source_book_rows}
                for book_id in source_ids:
                    book = source_book_map.get(book_id)
                    if book:
                        source_books.append(f"{book.title} / {book.author}")
                    else:
                        source_books.append(f"도서 ID {book_id}")
            items.append(
                {
                    "id": int(row.id),
                    "title": (row.user.nickname or row.user.name) if row.user else f"사용자 #{row.user_id}",
                    "subtitle": row.user.email if row.user else "-",
                    "meta": f"신뢰도 {float(row.confidence_score or 0.0):.2f}",
                    "description": _shorten(korean_summary, 160),
                    "badges": [f"기반 도서 {row.source_explicit_count + row.source_behavior_count}건"],
                    "details": [
                        {
                            "title": "사용자 정보",
                            "items": _build_user_identity_lines(row.user),
                        },
                        {
                            "title": "선호 테마",
                            "items": preferred_themes or ["분석된 선호 테마가 없습니다."],
                        },
                        {
                            "title": "선호 카테고리",
                            "items": preferred_categories or ["분석된 선호 카테고리가 없습니다."],
                        },
                        {
                            "title": "독서 성향 요약",
                            "items": [korean_summary],
                        },
                        {
                            "title": "입력 도서 정보",
                            "items": source_books or ["연결된 입력 도서가 없습니다."],
                        },
                        {
                            "title": "프로필 수집 정보",
                            "items": [
                                f"명시적 근거 수: {row.source_explicit_count}",
                                f"행동 기반 근거 수: {row.source_behavior_count}",
                                f"업데이트 일시: {_iso(row.updated_at) or '-'}",
                            ],
                        },
                    ],
                }
            )
        return {
            "title": "독서 성향 프로필",
            "description": "생성된 사용자 독서 성향 프로필 목록입니다.",
            "total": total,
            "items": items,
        }

    if kind == "ai_runs":
        recommendation_rows = (
            db.query(RecommendationHistory, User)
            .join(User, RecommendationHistory.user_id == User.id)
            .filter(
                or_(
                    RecommendationHistory.user_message.ilike(pattern),
                    RecommendationHistory.theme.ilike(pattern),
                    User.name.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
            .all()
            if keyword
            else db.query(RecommendationHistory, User).join(User, RecommendationHistory.user_id == User.id).all()
        )
        discussion_rows = (
            db.query(AIDiscussionSession, User)
            .join(User, AIDiscussionSession.user_id == User.id)
            .filter(
                or_(
                    AIDiscussionSession.topic.ilike(pattern),
                    User.name.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
            .all()
            if keyword
            else db.query(AIDiscussionSession, User).join(User, AIDiscussionSession.user_id == User.id).all()
        )
        items: list[tuple[datetime, dict[str, Any]]] = []
        for row, user in recommendation_rows:
            ref_dt = row.created_at or datetime.utcnow()
            items.append(
                (
                    ref_dt,
                    {
                        "id": int(row.id),
                        "title": _shorten(row.user_message, 72),
                        "subtitle": user.email,
                        "meta": _iso(ref_dt) or "-",
                        "description": _shorten(row.ai_response, 140),
                        "badges": ["AI 추천", row.theme or "테마 없음"],
                        "details": [
                            {
                                "title": "실행 사용자 정보",
                                "items": _build_user_identity_lines(user),
                            },
                            {
                                "title": "실행 정보",
                                "items": [
                                    f"추천 테마: {row.theme or '-'}",
                                    f"실행 일시: {_iso(ref_dt) or '-'}",
                                ],
                            },
                            {
                                "title": "입력 내용",
                                "items": [row.user_message or "-"],
                            },
                        ],
                    },
                )
            )
        for row, user in discussion_rows:
            ref_dt = row.updated_at or row.created_at or datetime.utcnow()
            items.append(
                (
                    ref_dt,
                    {
                        "id": int(row.id),
                        "title": _shorten(row.topic, 72),
                        "subtitle": user.email,
                        "meta": _iso(ref_dt) or "-",
                        "description": f"토론 턴 수 {row.turn_count} / 도서 ID {row.book_id}",
                        "badges": ["AI 토론"],
                        "details": [
                            {
                                "title": "실행 사용자 정보",
                                "items": _build_user_identity_lines(user),
                            },
                            {
                                "title": "토론 정보",
                                "items": [
                                    f"토론 턴 수: {row.turn_count}",
                                    f"도서 ID: {row.book_id}",
                                    f"실행 일시: {_iso(ref_dt) or '-'}",
                                ],
                            },
                        ],
                    },
                )
            )
        items.sort(key=lambda value: value[0], reverse=True)
        sliced = [item for _, item in items[skip : skip + limit]]
        return {
            "title": "AI 추천 및 토론 실행",
            "description": "AI 추천 실행 기록과 도서 토론 세션 기록입니다.",
            "total": len(items),
            "items": sliced,
        }

    if kind == "sentence_posts":
        query = db.query(SentencePost, User).join(User, SentencePost.user_id == User.id)
        if keyword:
            query = query.filter(
                or_(
                    SentencePost.sentence_text.ilike(pattern),
                    SentencePost.thoughts.ilike(pattern),
                    User.name.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
        total = query.count()
        rows = query.order_by(SentencePost.created_at.desc(), SentencePost.id.desc()).offset(skip).limit(limit).all()
        items = []
        for post, user in rows:
            comment_rows = (
                db.query(SentenceComment)
                .options(
                    joinedload(SentenceComment.user).joinedload(User.phone_number_row),
                    joinedload(SentenceComment.user).joinedload(User.mypage_profile),
                )
                .filter(SentenceComment.post_id == post.id)
                .order_by(SentenceComment.created_at.asc(), SentenceComment.id.asc())
                .all()
            )
            action_rows = (
                db.query(SentenceUserAction)
                .options(
                    joinedload(SentenceUserAction.user).joinedload(User.phone_number_row),
                    joinedload(SentenceUserAction.user).joinedload(User.mypage_profile),
                )
                .filter(SentenceUserAction.post_id == post.id)
                .order_by(SentenceUserAction.created_at.asc(), SentenceUserAction.id.asc())
                .all()
            )
            like_users = [_format_user_activity_actor(row.user) for row in action_rows if row.action_type == "like" and row.user]
            bookmark_users = [_format_user_activity_actor(row.user) for row in action_rows if row.action_type == "bookmark" and row.user]
            comment_items = [
                _format_user_activity_actor(row.user, f"댓글 {row.content}")
                for row in comment_rows
            ]
            book = db.query(Book).filter(Book.id == post.book_id).first()
            items.append(
                {
                    "id": int(post.id),
                    "title": _shorten(post.sentence_text, 72),
                    "subtitle": user.email,
                    "meta": _iso(post.created_at) or "-",
                    "description": _shorten(post.thoughts or f"도서 ID {post.book_id}", 140),
                    "badges": [
                        "문장 SNS 작성",
                        _visibility_label(post.visibility),
                        f"공감 {post.like_count}",
                        f"댓글 {post.comment_count}",
                        f"저장 {post.bookmark_count}",
                    ],
                    "details": [
                        {
                            "title": "작성자 정보",
                            "items": _build_user_identity_lines(user),
                        },
                        {
                            "title": "게시글 정보",
                            "items": [
                                f"도서: {book.title if book else f'도서 ID {post.book_id}'}{f' / {book.author}' if book else ''}",
                                f"공개 범위: {_visibility_label(post.visibility)}",
                            ],
                        },
                        {
                            "title": "작성한 생각",
                            "items": [post.thoughts or "작성한 생각이 없습니다."],
                        },
                        {
                            "title": "댓글 작성자",
                            "items": comment_items or ["댓글이 없습니다."],
                        },
                        {
                            "title": "공감한 사용자",
                            "items": like_users or ["공감한 사용자가 없습니다."],
                        },
                        {
                            "title": "저장한 사용자",
                            "items": bookmark_users or ["저장한 사용자가 없습니다."],
                        },
                    ],
                }
            )
        return {
            "title": "문장 SNS 게시글",
            "description": "사용자가 작성한 문장 SNS 게시글 목록입니다.",
            "total": total,
            "items": items,
        }

    raise HTTPException(status_code=400, detail="지원하지 않는 탐색 타입입니다.")


@router.get("/users")
def get_erp_users(
    search: str = Query("", max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(12, ge=1, le=50),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    query = (
        db.query(User)
        .options(
            joinedload(User.mypage_setting),
            joinedload(User.mypage_profile),
            joinedload(User.taste_profile),
            joinedload(User.personalization_consent),
            joinedload(User.phone_number_row),
        )
        .outerjoin(UserPhoneNumber, UserPhoneNumber.user_id == User.id)
    )

    keyword = (search or "").strip()
    if keyword:
        pattern = f"%{keyword}%"
        filters = [
            User.name.ilike(pattern),
            User.nickname.ilike(pattern),
            User.email.ilike(pattern),
            User.oauth_provider.ilike(pattern),
            UserPhoneNumber.phone_number.ilike(pattern),
        ]
        if keyword.isdigit():
            filters.append(User.id == int(keyword))
        query = query.filter(or_(*filters))

    total = query.count()
    users = query.order_by(User.created_at.desc(), User.id.desc()).offset(skip).limit(limit).all()
    user_ids = [int(user.id) for user in users]

    inquiry_stats = _build_inquiry_count_map(db, user_ids)
    recommendation_stats = _build_count_map(db, RecommendationHistory, user_ids, RecommendationHistory.created_at)
    discussion_stats = _build_count_map(db, AIDiscussionSession, user_ids, AIDiscussionSession.updated_at)
    post_stats = _build_count_map(db, SentencePost, user_ids, SentencePost.created_at)
    comment_stats = _build_count_map(db, SentenceComment, user_ids, SentenceComment.created_at)
    action_stats = _build_count_map(db, SentenceUserAction, user_ids, SentenceUserAction.created_at)
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    token_total_map = _merge_token_maps(
        _get_recommendation_token_map(db, user_ids=user_ids),
        _get_discussion_token_map(db, user_ids=user_ids),
    )
    token_recent_map = _merge_token_maps(
        _get_recommendation_token_map(db, user_ids=user_ids, since=thirty_days_ago),
        _get_discussion_token_map(db, user_ids=user_ids, since=thirty_days_ago),
    )

    items = [
        _build_user_summary(
            user,
            inquiry_stats=inquiry_stats,
            recommendation_stats=recommendation_stats,
            discussion_stats=discussion_stats,
            post_stats=post_stats,
            comment_stats=comment_stats,
            action_stats=action_stats,
            token_total_map=token_total_map,
            token_recent_map=token_recent_map,
        )
        for user in users
    ]

    return {
        "total": total,
        "users": items,
    }


@router.get("/users/{user_id}")
def get_erp_user_detail(
    user_id: int,
    activity_skip: int = Query(0, ge=0),
    activity_limit: int = Query(24, ge=1, le=100),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    user = (
        db.query(User)
        .options(
            joinedload(User.mypage_setting),
            joinedload(User.mypage_profile),
            joinedload(User.taste_profile),
            joinedload(User.personalization_consent),
            joinedload(User.phone_number_row),
        )
        .filter(User.id == user_id)
        .first()
    )
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")

    inquiry_stats = _build_inquiry_count_map(db, [user_id])
    recommendation_stats = _build_count_map(db, RecommendationHistory, [user_id], RecommendationHistory.created_at)
    discussion_stats = _build_count_map(db, AIDiscussionSession, [user_id], AIDiscussionSession.updated_at)
    post_stats = _build_count_map(db, SentencePost, [user_id], SentencePost.created_at)
    comment_stats = _build_count_map(db, SentenceComment, [user_id], SentenceComment.created_at)
    action_stats = _build_count_map(db, SentenceUserAction, [user_id], SentenceUserAction.created_at)
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    token_total_map = _merge_token_maps(
        _get_recommendation_token_map(db, user_ids=[user_id]),
        _get_discussion_token_map(db, user_ids=[user_id]),
    )
    token_recent_map = _merge_token_maps(
        _get_recommendation_token_map(db, user_ids=[user_id], since=thirty_days_ago),
        _get_discussion_token_map(db, user_ids=[user_id], since=thirty_days_ago),
    )

    recent_inquiries = (
        db.query(Inquiry)
        .filter(Inquiry.user_id == user_id)
        .filter(_general_inquiry_filter())
        .order_by(Inquiry.created_at.desc(), Inquiry.id.desc())
        .limit(8)
        .all()
    )
    beta_surveys = (
        db.query(BetaSurvey)
        .filter(BetaSurvey.user_id == user_id)
        .order_by(BetaSurvey.created_at.desc(), BetaSurvey.id.desc())
        .all()
    )

    activities, activity_total = _build_recent_activities(
        db,
        user_id,
        skip=activity_skip,
        limit=activity_limit,
    )

    return {
        "user": _build_user_summary(
            user,
            inquiry_stats=inquiry_stats,
            recommendation_stats=recommendation_stats,
            discussion_stats=discussion_stats,
            post_stats=post_stats,
            comment_stats=comment_stats,
            action_stats=action_stats,
            token_total_map=token_total_map,
            token_recent_map=token_recent_map,
        ),
        "activities": activities,
        "activity_total": activity_total,
        "recent_activities": activities,
        "recent_inquiries": [
            {
                "id": row.id,
                "title": row.title,
                "content": row.content,
                "category": row.category.value if hasattr(row.category, "value") else str(row.category),
                "status": row.status.value if hasattr(row.status, "value") else str(row.status),
                "admin_reply": row.admin_reply,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
            }
            for row in recent_inquiries
        ],
        "beta_surveys": [
            {
                "id": row.id,
                "nickname": row.nickname,
                "usage_level": row.usage_level.value if hasattr(row.usage_level, "value") else str(row.usage_level),
                "satisfaction": row.satisfaction,
                "opinion": row.opinion,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
            }
            for row in beta_surveys
        ],
    }


@router.delete("/users/{user_id}")
def delete_erp_user(
    user_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없습니다.")

    current_admin_email = (current_user.email or "").strip().lower()
    target_email = (user.email or "").strip().lower()

    if int(current_user.id) == int(user.id):
        raise HTTPException(status_code=400, detail="현재 로그인한 관리자 계정은 삭제할 수 없습니다.")

    if target_email in SUPER_ADMIN_EMAILS:
        raise HTTPException(status_code=403, detail="최상위 관리자 계정은 삭제할 수 없습니다.")

    if user.is_admin and current_admin_email not in SUPER_ADMIN_EMAILS:
        raise HTTPException(status_code=403, detail="다른 관리자 계정 삭제는 최상위 관리자만 가능합니다.")

    deleted_beta_access_codes = (
        db.query(BetaAccessCode)
        .filter(BetaAccessCode.assigned_user_id == user_id)
        .count()
    )

    try:
        db.query(BetaAccessCode).filter(BetaAccessCode.assigned_user_id == user_id).delete(synchronize_session=False)
        db.query(RecommendationFailureCase).filter(RecommendationFailureCase.user_id == user_id).delete(synchronize_session=False)
        db.query(RecommendationHistory).filter(RecommendationHistory.user_id == user_id).delete(synchronize_session=False)
        db.query(AIDiscussionSession).filter(AIDiscussionSession.user_id == user_id).delete(synchronize_session=False)
        db.query(BetaSurvey).filter(BetaSurvey.user_id == user_id).delete(synchronize_session=False)
        db.query(Inquiry).filter(Inquiry.user_id == user_id).delete(synchronize_session=False)
        db.query(BookReviewHelpfulVote).filter(BookReviewHelpfulVote.user_id == user_id).delete(synchronize_session=False)
        db.query(BookReviewComment).filter(BookReviewComment.user_id == user_id).delete(synchronize_session=False)
        db.query(BookReview).filter(BookReview.user_id == user_id).delete(synchronize_session=False)
        db.query(SentenceUserAction).filter(SentenceUserAction.user_id == user_id).delete(synchronize_session=False)
        db.query(SentenceComment).filter(SentenceComment.user_id == user_id).delete(synchronize_session=False)
        db.query(SentencePost).filter(SentencePost.user_id == user_id).delete(synchronize_session=False)
        db.query(Wishlist).filter(Wishlist.user_id == user_id).delete(synchronize_session=False)
        db.query(ContentReport).filter(ContentReport.reporter_id == user_id).delete(synchronize_session=False)
        db.query(Notification).filter(Notification.user_id == user_id).delete(synchronize_session=False)
        db.query(UserFollow).filter(
            or_(UserFollow.follower_id == user_id, UserFollow.following_id == user_id)
        ).delete(synchronize_session=False)
        db.query(AdminMemoComment).filter(AdminMemoComment.author_user_id == user_id).delete(synchronize_session=False)
        db.query(AdminMemo).filter(AdminMemo.author_user_id == user_id).delete(synchronize_session=False)
        db.query(UserPersonalizationConsent).filter(UserPersonalizationConsent.user_id == user_id).delete(synchronize_session=False)
        db.query(UserTasteProfile).filter(UserTasteProfile.user_id == user_id).delete(synchronize_session=False)
        db.query(UserPhoneNumber).filter(UserPhoneNumber.user_id == user_id).delete(synchronize_session=False)
        db.query(MyPageProfile).filter(MyPageProfile.user_id == user_id).delete(synchronize_session=False)
        db.query(MyPageSetting).filter(MyPageSetting.user_id == user_id).delete(synchronize_session=False)
        db.delete(user)
        db.commit()
    except Exception as error:
        db.rollback()
        raise HTTPException(status_code=500, detail="사용자 삭제 처리 중 오류가 발생했습니다.") from error

    return {
        "success": True,
        "message": "계정과 귀속된 베타 코드를 삭제했습니다.",
        "deleted_user_id": int(user_id),
        "deleted_beta_access_codes": int(deleted_beta_access_codes),
    }


@router.get("/inquiries")
def get_erp_inquiries(
    search: str = Query("", max_length=100),
    status_filter: str = Query("all"),
    inquiry_type: str = Query("all"),
    skip: int = Query(0, ge=0),
    limit: int = Query(12, ge=1, le=50),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    query = db.query(Inquiry).options(joinedload(Inquiry.user)).outerjoin(User, Inquiry.user_id == User.id)
    query = query.options(
        joinedload(Inquiry.user).joinedload(User.phone_number_row),
        joinedload(Inquiry.user).joinedload(User.mypage_profile),
    )

    if status_filter in {"pending", "completed"}:
        query = query.filter(Inquiry.status == status_filter)

    if inquiry_type == "partnership":
        query = query.filter(_partnership_inquiry_filter())
    elif inquiry_type == "beta_feedback":
        query = query.filter(_beta_feedback_inquiry_filter())
    elif inquiry_type == "general":
        query = query.filter(_general_inquiry_filter())

    keyword = (search or "").strip()
    if keyword:
        pattern = f"%{keyword}%"
        query = query.filter(
            or_(
                Inquiry.title.ilike(pattern),
                Inquiry.content.ilike(pattern),
                User.name.ilike(pattern),
                User.email.ilike(pattern),
            )
        )

    total = query.count()
    rows = query.order_by(Inquiry.created_at.desc(), Inquiry.id.desc()).offset(skip).limit(limit).all()

    return {
        "total": total,
        "inquiries": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "user_name": (user_identity := _serialize_user_identity(row.user))["name"],
                "user_nickname": user_identity["nickname"],
                "user_email": user_identity["email"],
                "user_phone_number": user_identity["phone_number"],
                "user_birth_date": user_identity["birth_date"],
                "user_gender": user_identity["gender"],
                "user_gender_label": user_identity["gender_label"],
                "category": row.category.value if hasattr(row.category, "value") else str(row.category),
                "title": row.title,
                "content": row.content,
                "status": row.status.value if hasattr(row.status, "value") else str(row.status),
                "admin_reply": row.admin_reply,
                "created_at": _iso(row.created_at),
                "updated_at": _iso(row.updated_at),
                "replied_at": _iso(row.replied_at),
                "is_partnership": (row.title or "").startswith("[제휴문의]"),
            }
            for row in rows
        ],
    }


@router.get("/notes")
def get_erp_notes(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    rows = (
        db.query(AdminMemo)
        .options(
            joinedload(AdminMemo.author),
            joinedload(AdminMemo.comments).joinedload(AdminMemoComment.author),
        )
        .order_by(AdminMemo.created_at.desc(), AdminMemo.id.desc())
        .limit(40)
        .all()
    )
    return {
        "notes": [_serialize_admin_memo(row) for row in rows],
    }


@router.get("/beta-access-codes")
def get_beta_access_codes(
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    del current_user

    rows = (
        db.query(BetaAccessCode)
        .options(joinedload(BetaAccessCode.created_by_user), joinedload(BetaAccessCode.assigned_user))
        .order_by(BetaAccessCode.created_at.desc(), BetaAccessCode.id.desc())
        .limit(60)
        .all()
    )
    return {
        "codes": [_serialize_beta_access_code(row) for row in rows],
    }


@router.post("/beta-access-codes")
def create_beta_access_code(
    payload: dict[str, Any],
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    raw_code = (str(payload.get("code") or "")).strip().upper()
    if not raw_code:
        raise HTTPException(status_code=400, detail="생성할 베타 코드를 입력해주세요.")
    if len(raw_code) < 4 or len(raw_code) > 32:
        raise HTTPException(status_code=400, detail="베타 코드는 4자 이상 32자 이하로 입력해주세요.")
    if db.query(BetaAccessCode).filter(BetaAccessCode.code == raw_code).first():
        raise HTTPException(status_code=400, detail="이미 사용 중인 베타 코드입니다.")

    label = (str(payload.get("label") or "")).strip() or raw_code
    description = (str(payload.get("description") or "")).strip() or None

    raw_max_uses = payload.get("max_uses")
    max_uses = 1
    if raw_max_uses not in (None, ""):
        try:
            max_uses = int(raw_max_uses)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=400, detail="사용 가능 횟수는 숫자여야 합니다.") from error
        if max_uses <= 0:
            raise HTTPException(status_code=400, detail="사용 가능 횟수는 1 이상이어야 합니다.")

    expires_at = _parse_optional_datetime(payload.get("expires_at"))
    if expires_at and expires_at <= datetime.utcnow():
        raise HTTPException(status_code=400, detail="만료 일시는 현재보다 이후여야 합니다.")

    row = BetaAccessCode(
        code=raw_code,
        label=label[:120],
        description=description,
        created_by_user_id=current_user.id,
        max_uses=max_uses,
        expires_at=expires_at,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    created = (
        db.query(BetaAccessCode)
        .options(joinedload(BetaAccessCode.created_by_user), joinedload(BetaAccessCode.assigned_user))
        .filter(BetaAccessCode.id == row.id)
        .first()
    )
    return {
        "code": _serialize_beta_access_code(created or row),
    }


@router.delete("/beta-access-codes/{code_id}")
def delete_beta_access_code(
    code_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.query(BetaAccessCode).filter(BetaAccessCode.id == code_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="베타 코드를 찾을 수 없습니다.")

    db.delete(row)
    db.commit()

    return {
        "deleted_id": code_id,
        "deleted_by_user_id": current_user.id,
        "message": "베타 코드가 삭제되었습니다.",
    }


@router.post("/notes")
def create_erp_note(
    payload: dict[str, str],
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    content = (payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="메모 내용을 입력해주세요.")

    memo = AdminMemo(
        author_user_id=current_user.id,
        content=content,
    )
    db.add(memo)
    db.commit()
    db.refresh(memo)

    row = (
        db.query(AdminMemo)
        .options(
            joinedload(AdminMemo.author),
            joinedload(AdminMemo.comments).joinedload(AdminMemoComment.author),
        )
        .filter(AdminMemo.id == memo.id)
        .first()
    )
    return {
        "note": _serialize_admin_memo(row or memo),
    }


@router.post("/notes/{note_id}/comments")
def create_erp_note_comment(
    note_id: int,
    payload: dict[str, str],
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    content = (payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="댓글 내용을 입력해주세요.")

    memo = db.query(AdminMemo).filter(AdminMemo.id == note_id).first()
    if not memo:
        raise HTTPException(status_code=404, detail="메모를 찾을 수 없습니다.")

    comment = AdminMemoComment(
        memo_id=note_id,
        author_user_id=current_user.id,
        content=content,
    )
    db.add(comment)
    db.commit()

    row = (
        db.query(AdminMemo)
        .options(
            joinedload(AdminMemo.author),
            joinedload(AdminMemo.comments).joinedload(AdminMemoComment.author),
        )
        .filter(AdminMemo.id == note_id)
        .first()
    )
    return {
        "note": _serialize_admin_memo(row or memo),
    }


@router.put("/notes/{note_id}")
def update_erp_note(
    note_id: int,
    payload: dict[str, str],
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    content = (payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="메모 내용을 입력해주세요.")

    memo = db.query(AdminMemo).filter(AdminMemo.id == note_id).first()
    if not memo:
        raise HTTPException(status_code=404, detail="메모를 찾을 수 없습니다.")
    if int(memo.author_user_id) != int(current_user.id):
        raise HTTPException(status_code=403, detail="본인이 작성한 메모만 수정할 수 있습니다.")

    memo.content = content
    db.commit()

    row = (
        db.query(AdminMemo)
        .options(
            joinedload(AdminMemo.author),
            joinedload(AdminMemo.comments).joinedload(AdminMemoComment.author),
        )
        .filter(AdminMemo.id == note_id)
        .first()
    )
    return {
        "note": _serialize_admin_memo(row or memo),
    }


@router.delete("/notes/{note_id}")
def delete_erp_note(
    note_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    memo = db.query(AdminMemo).filter(AdminMemo.id == note_id).first()
    if not memo:
        raise HTTPException(status_code=404, detail="메모를 찾을 수 없습니다.")
    if int(memo.author_user_id) != int(current_user.id):
        raise HTTPException(status_code=403, detail="본인이 작성한 메모만 삭제할 수 있습니다.")

    db.delete(memo)
    db.commit()
    return {"success": True}


@router.put("/notes/comments/{comment_id}")
def update_erp_note_comment(
    comment_id: int,
    payload: dict[str, str],
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    content = (payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="댓글 내용을 입력해주세요.")

    comment = db.query(AdminMemoComment).filter(AdminMemoComment.id == comment_id).first()
    if not comment:
        raise HTTPException(status_code=404, detail="댓글을 찾을 수 없습니다.")
    if int(comment.author_user_id) != int(current_user.id):
        raise HTTPException(status_code=403, detail="본인이 작성한 댓글만 수정할 수 있습니다.")

    comment.content = content
    db.commit()
    return {"success": True}


@router.delete("/notes/comments/{comment_id}")
def delete_erp_note_comment(
    comment_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    comment = db.query(AdminMemoComment).filter(AdminMemoComment.id == comment_id).first()
    if not comment:
        raise HTTPException(status_code=404, detail="댓글을 찾을 수 없습니다.")
    if int(comment.author_user_id) != int(current_user.id):
        raise HTTPException(status_code=403, detail="본인이 작성한 댓글만 삭제할 수 있습니다.")

    db.delete(comment)
    db.commit()
    return {"success": True}
