"""
도서 리뷰 API 엔드포인트
"""

from __future__ import annotations

import json
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, get_current_user_optional
from app.core.database import get_db
from app.models.book import Book
from app.models.book_review import BookReview
from app.models.book_review_comment import BookReviewComment
from app.models.book_review_helpful_vote import BookReviewHelpfulVote
from app.models.user import User
from app.services.notification_service import (
    create_review_comment_notification,
    create_review_comment_reply_notification,
    create_review_helpful_notification,
)

router = APIRouter()


class ReviewUpsertRequest(BaseModel):
    book_id: int = Field(..., ge=1)
    rating: int = Field(..., ge=1, le=5)
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=20, max_length=5000)
    pros: Optional[str] = Field(default=None, max_length=5000)
    cons: Optional[str] = Field(default=None, max_length=5000)
    recommend_to: List[str] = Field(default_factory=list)
    has_spoiler: bool = False
    visibility: Literal["public", "friends", "private"] = "public"


class ReviewCommentCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=1000)
    parent_comment_id: Optional[int] = Field(default=None, ge=1)


def _normalize_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _normalize_tags(tags: List[str]) -> List[str]:
    unique: List[str] = []
    seen = set()
    for tag in tags:
        value = (tag or "").strip()
        if not value:
            continue
        lowered = value.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        unique.append(value)
    return unique[:10]


def _decode_recommend_to(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _serialize_review(review: BookReview, current_user_id: Optional[int], helpful_by_me: bool) -> Dict:
    return {
        "id": review.id,
        "book_id": review.book_id,
        "user_id": review.user_id,
        "rating": review.rating,
        "title": review.title,
        "content": review.content,
        "pros": review.pros,
        "cons": review.cons,
        "recommend_to": _decode_recommend_to(review.recommend_to),
        "has_spoiler": bool(review.has_spoiler),
        "visibility": review.visibility,
        "user_display_name": review.user.name if review.user else "사용자",
        "helpful_count": max(0, int(review.helpful_count or 0)),
        "helpful_by_me": bool(helpful_by_me),
        "is_mine": bool(current_user_id is not None and review.user_id == current_user_id),
        "created_at": review.created_at.isoformat() if review.created_at else None,
        "updated_at": review.updated_at.isoformat() if review.updated_at else None,
    }


def _serialize_review_comment(comment: BookReviewComment, current_user_id: Optional[int]) -> Dict:
    author_name = comment.user.name if comment.user else "사용자"
    return {
        "id": comment.id,
        "review_id": comment.review_id,
        "parent_comment_id": comment.parent_comment_id,
        "content": comment.content,
        "author": {
            "id": comment.user_id,
            "name": author_name,
        },
        "is_mine": bool(current_user_id is not None and comment.user_id == current_user_id),
        "created_at": comment.created_at.isoformat() if comment.created_at else None,
        "updated_at": comment.updated_at.isoformat() if comment.updated_at else None,
    }


def _recalculate_book_rating(db: Session, book_id: int) -> None:
    review_count, rating_avg = (
        db.query(func.count(BookReview.id), func.avg(BookReview.rating))
        .filter(BookReview.book_id == book_id)
        .one()
    )

    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        return

    safe_count = int(review_count or 0)
    safe_avg = float(rating_avg or 0.0) if safe_count > 0 else 0.0

    book.review_count = safe_count
    book.rating = round(safe_avg, 1)


@router.get("/books/{book_id}")
def get_book_reviews(
    book_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")

    reviews = (
        db.query(BookReview)
        .filter(BookReview.book_id == book_id)
        .order_by(BookReview.updated_at.desc(), BookReview.id.desc())
        .all()
    )

    current_user_id = current_user.id if current_user else None
    review_ids = [review.id for review in reviews]

    helpful_voted_ids = set()
    if current_user_id and review_ids:
        voted_rows = (
            db.query(BookReviewHelpfulVote.review_id)
            .filter(
                BookReviewHelpfulVote.user_id == current_user_id,
                BookReviewHelpfulVote.review_id.in_(review_ids),
            )
            .all()
        )
        helpful_voted_ids = {row[0] for row in voted_rows}

    items = [
        _serialize_review(
            review=review,
            current_user_id=current_user_id,
            helpful_by_me=review.id in helpful_voted_ids,
        )
        for review in reviews
    ]

    distribution = {str(score): 0 for score in range(1, 6)}
    for review in reviews:
        key = str(review.rating)
        distribution[key] = distribution.get(key, 0) + 1

    review_count = len(reviews)
    average_rating = round(sum(review.rating for review in reviews) / review_count, 1) if review_count else 0.0

    my_review_id = None
    if current_user_id:
        mine = next((review.id for review in reviews if review.user_id == current_user_id), None)
        my_review_id = mine

    return {
        "success": True,
        "data": {
            "summary": {
                "average_rating": average_rating,
                "review_count": review_count,
                "distribution": distribution,
            },
            "my_review_id": my_review_id,
            "items": items,
        },
    }


@router.get("/books/{book_id}/mine")
def get_my_book_review(
    book_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = (
        db.query(BookReview)
        .filter(BookReview.book_id == book_id, BookReview.user_id == current_user.id)
        .first()
    )

    if not review:
        return {"success": True, "data": None}

    return {
        "success": True,
        "data": _serialize_review(review, current_user.id, helpful_by_me=False),
    }


@router.get("/{review_id}")
def get_review_detail(
    review_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    helpful_by_me = False
    if current_user:
        helpful_by_me = (
            db.query(BookReviewHelpfulVote)
            .filter(
                BookReviewHelpfulVote.review_id == review.id,
                BookReviewHelpfulVote.user_id == current_user.id,
            )
            .first()
            is not None
        )

    return {
        "success": True,
        "data": _serialize_review(
            review=review,
            current_user_id=current_user.id if current_user else None,
            helpful_by_me=helpful_by_me,
        ),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_review(
    request: ReviewUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    book = db.query(Book).filter(Book.id == request.book_id).first()
    if not book:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")

    existing = (
        db.query(BookReview)
        .filter(BookReview.book_id == request.book_id, BookReview.user_id == current_user.id)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Review already exists for this book and user",
        )

    review = BookReview(
        book_id=request.book_id,
        user_id=current_user.id,
        rating=request.rating,
        title=request.title.strip(),
        content=request.content.strip(),
        pros=_normalize_text(request.pros),
        cons=_normalize_text(request.cons),
        recommend_to=json.dumps(_normalize_tags(request.recommend_to), ensure_ascii=False),
        has_spoiler=bool(request.has_spoiler),
        visibility=request.visibility,
        helpful_count=0,
    )
    db.add(review)
    db.flush()
    _recalculate_book_rating(db, request.book_id)
    db.commit()
    db.refresh(review)

    return {
        "success": True,
        "data": _serialize_review(review, current_user.id, helpful_by_me=False),
    }


@router.put("/{review_id}")
def update_review(
    review_id: int,
    request: ReviewUpsertRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if review.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only author can update review")

    if review.book_id != request.book_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="book_id mismatch")

    review.rating = request.rating
    review.title = request.title.strip()
    review.content = request.content.strip()
    review.pros = _normalize_text(request.pros)
    review.cons = _normalize_text(request.cons)
    review.recommend_to = json.dumps(_normalize_tags(request.recommend_to), ensure_ascii=False)
    review.has_spoiler = bool(request.has_spoiler)
    review.visibility = request.visibility

    db.flush()
    _recalculate_book_rating(db, review.book_id)
    db.commit()
    db.refresh(review)

    helpful_by_me = (
        db.query(BookReviewHelpfulVote)
        .filter(
            BookReviewHelpfulVote.review_id == review.id,
            BookReviewHelpfulVote.user_id == current_user.id,
        )
        .first()
        is not None
    )

    return {
        "success": True,
        "data": _serialize_review(review, current_user.id, helpful_by_me=helpful_by_me),
    }


@router.delete("/{review_id}")
def delete_review(
    review_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if review.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only author can delete review")

    book_id = review.book_id
    db.delete(review)
    db.flush()
    _recalculate_book_rating(db, book_id)
    db.commit()

    return {"success": True, "message": "Review deleted"}


@router.post("/{review_id}/helpful")
def toggle_review_helpful(
    review_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    if review.user_id == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot vote your own review")

    vote = (
        db.query(BookReviewHelpfulVote)
        .filter(
            BookReviewHelpfulVote.review_id == review_id,
            BookReviewHelpfulVote.user_id == current_user.id,
        )
        .first()
    )

    if vote:
        db.delete(vote)
        helpful_by_me = False
    else:
        db.add(BookReviewHelpfulVote(review_id=review_id, user_id=current_user.id))
        helpful_by_me = True
        if review.user_id != current_user.id:
            create_review_helpful_notification(
                db,
                user_id=review.user_id,
                review_id=review.id,
                book_id=review.book_id,
                actor_name=current_user.name or "사용자",
            )

    db.flush()
    helpful_count = (
        db.query(func.count(BookReviewHelpfulVote.id))
        .filter(BookReviewHelpfulVote.review_id == review_id)
        .scalar()
        or 0
    )
    review.helpful_count = int(helpful_count)
    db.commit()

    return {
        "success": True,
        "data": {
            "review_id": review_id,
            "helpful_by_me": helpful_by_me,
            "helpful_count": int(helpful_count),
        },
    }


@router.get("/{review_id}/comments")
def get_review_comments(
    review_id: int,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    base = (
        db.query(BookReviewComment)
        .filter(BookReviewComment.review_id == review_id)
        .order_by(BookReviewComment.created_at.asc(), BookReviewComment.id.asc())
    )
    total = base.count()
    rows = base.offset(offset).limit(limit).all()

    return {
        "success": True,
        "data": {
            "total": total,
            "items": [
                _serialize_review_comment(comment, current_user.id if current_user else None)
                for comment in rows
            ],
        },
    }


@router.post("/{review_id}/comments", status_code=status.HTTP_201_CREATED)
def create_review_comment(
    review_id: int,
    payload: ReviewCommentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    parent_comment = None
    if payload.parent_comment_id is not None:
        parent_comment = (
            db.query(BookReviewComment)
            .filter(
                BookReviewComment.id == payload.parent_comment_id,
                BookReviewComment.review_id == review_id,
            )
            .first()
        )
        if not parent_comment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent comment not found")

    comment = BookReviewComment(
        review_id=review_id,
        user_id=current_user.id,
        parent_comment_id=payload.parent_comment_id,
        content=payload.content.strip(),
    )
    db.add(comment)

    if parent_comment is None:
        if review.user_id != current_user.id:
            create_review_comment_notification(
                db,
                user_id=review.user_id,
                review_id=review.id,
                book_id=review.book_id,
                actor_name=current_user.name or "사용자",
                comment_content=comment.content,
            )
    else:
        if parent_comment.user_id != current_user.id:
            create_review_comment_reply_notification(
                db,
                user_id=parent_comment.user_id,
                review_id=review.id,
                book_id=review.book_id,
                actor_name=current_user.name or "사용자",
                comment_content=comment.content,
            )
        if review.user_id not in {current_user.id, parent_comment.user_id}:
            create_review_comment_notification(
                db,
                user_id=review.user_id,
                review_id=review.id,
                book_id=review.book_id,
                actor_name=current_user.name or "사용자",
                comment_content=comment.content,
            )

    db.commit()
    db.refresh(comment)

    return {
        "success": True,
        "data": _serialize_review_comment(comment, current_user.id),
    }


@router.delete("/{review_id}/comments/{comment_id}")
def delete_review_comment(
    review_id: int,
    comment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = (
        db.query(BookReviewComment)
        .filter(
            BookReviewComment.id == comment_id,
            BookReviewComment.review_id == review_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found")

    review = db.query(BookReview).filter(BookReview.id == review_id).first()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")

    can_delete = row.user_id == current_user.id or review.user_id == current_user.id or current_user.is_admin
    if not can_delete:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No permission to delete comment")

    db.delete(row)
    db.commit()
    return {"success": True, "data": {"id": comment_id}}
