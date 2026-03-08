"""
알림 생성 서비스
"""

from datetime import datetime, timedelta
from typing import Iterable

from sqlalchemy.orm import Session

from app.models.notification import Notification, NotificationType
from app.models.user import User
from app.core.admin import SUPER_ADMIN_EMAILS


def shorten_text(value: str, max_length: int = 80) -> str:
    text = (value or "").strip()
    if len(text) <= max_length:
        return text
    return f"{text[:max_length - 3]}..."


def resolve_notification_prefix(notification_type: NotificationType) -> str:
    if notification_type in {
        NotificationType.sentence_comment,
        NotificationType.sentence_comment_reply,
        NotificationType.sentence_like,
        NotificationType.sentence_bookmark,
        NotificationType.user_follow,
    }:
        return "SNS"
    if notification_type in {
        NotificationType.inquiry_received,
        NotificationType.inquiry_replied,
        NotificationType.inquiry_reply_updated,
        NotificationType.inquiry_status_changed,
    }:
        return "문의"
    if notification_type in {
        NotificationType.partnership_inquiry_received,
        NotificationType.partnership_additional_info_requested,
    }:
        return "제휴"
    if notification_type in {
        NotificationType.review_helpful,
        NotificationType.review_comment,
        NotificationType.review_comment_reply,
    }:
        return "리뷰"
    if notification_type in {
        NotificationType.notice_published,
        NotificationType.event_starting_soon,
        NotificationType.event_ending_soon,
        NotificationType.event_result_announced,
    }:
        return "공지"
    if notification_type in {
        NotificationType.admin_report_received,
        NotificationType.admin_inquiry_backlog,
        NotificationType.admin_notification_delivery_failed,
        NotificationType.admin_notification_queue_backlog,
    }:
        return "관리자"
    return "알림"


def get_admin_user_ids(db: Session) -> list[int]:
    rows = (
        db.query(User.id)
        .filter(User.is_active == True)  # noqa: E712
        .filter((User.is_admin == True) | (User.email.in_(list(SUPER_ADMIN_EMAILS))))  # noqa: E712
        .all()
    )
    return [row[0] for row in rows]


def create_notification(
    db: Session,
    *,
    user_id: int,
    notification_type: NotificationType,
    title: str,
    message: str,
    target_url: str | None = None,
) -> Notification:
    clean_title = title.strip()
    prefix = resolve_notification_prefix(notification_type)
    if prefix and not clean_title.startswith("["):
        clean_title = f"[{prefix}] {clean_title}"

    notification = Notification(
        user_id=user_id,
        type=notification_type,
        title=clean_title[:200],
        message=message.strip(),
        target_url=(target_url or "").strip() or None,
        is_read=False,
    )
    db.add(notification)
    return notification


def create_notifications_for_users(
    db: Session,
    *,
    user_ids: Iterable[int],
    notification_type: NotificationType,
    title: str,
    message: str,
    target_url: str | None = None,
    notify_admin_health: bool = False,
) -> tuple[int, int]:
    unique_user_ids = []
    seen = set()
    for user_id in user_ids:
        safe_id = int(user_id)
        if safe_id <= 0 or safe_id in seen:
            continue
        seen.add(safe_id)
        unique_user_ids.append(safe_id)

    for user_id in unique_user_ids:
        create_notification(
            db,
            user_id=user_id,
            notification_type=notification_type,
            title=title,
            message=message,
            target_url=target_url,
        )

    if notify_admin_health and len(unique_user_ids) >= 300:
        create_admin_queue_backlog_notification(db, queue_size=len(unique_user_ids))

    return len(unique_user_ids), 0


def _has_recent_notification(
    db: Session,
    *,
    user_id: int,
    notification_type: NotificationType,
    window_minutes: int = 60,
) -> bool:
    threshold = datetime.utcnow() - timedelta(minutes=max(1, window_minutes))
    row = (
        db.query(Notification.id)
        .filter(
            Notification.user_id == user_id,
            Notification.type == notification_type,
            Notification.created_at >= threshold,
        )
        .first()
    )
    return row is not None


def _notify_admins(
    db: Session,
    *,
    notification_type: NotificationType,
    title: str,
    message: str,
    target_url: str | None = "/erp.html",
    dedupe_minutes: int = 0,
) -> int:
    admin_ids = get_admin_user_ids(db)
    if not admin_ids:
        return 0

    target_admin_ids = []
    for admin_id in admin_ids:
        if dedupe_minutes > 0 and _has_recent_notification(
            db,
            user_id=admin_id,
            notification_type=notification_type,
            window_minutes=dedupe_minutes,
        ):
            continue
        target_admin_ids.append(admin_id)

    if not target_admin_ids:
        return 0

    created, _ = create_notifications_for_users(
        db,
        user_ids=target_admin_ids,
        notification_type=notification_type,
        title=title,
        message=message,
        target_url=target_url,
        notify_admin_health=False,
    )
    return created


def create_sentence_comment_notification(
    db: Session,
    *,
    user_id: int,
    sentence_id: int,
    commenter_name: str,
    comment_content: str,
) -> Notification:
    title = "문장 SNS에 새 댓글이 달렸습니다"
    message = f"{shorten_text(commenter_name, 20)}: {shorten_text(comment_content, 72)}"
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.sentence_comment,
        title=title,
        message=message,
        target_url=f"/sentence-detail.html?id={sentence_id}",
    )


def create_sentence_comment_reply_notification(
    db: Session,
    *,
    user_id: int,
    sentence_id: int,
    replier_name: str,
    comment_content: str,
) -> Notification:
    title = "내 댓글에 답글이 달렸습니다"
    message = f"{shorten_text(replier_name, 20)}: {shorten_text(comment_content, 72)}"
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.sentence_comment_reply,
        title=title,
        message=message,
        target_url=f"/sentence-detail.html?id={sentence_id}",
    )


def create_sentence_like_notification(
    db: Session,
    *,
    user_id: int,
    sentence_id: int,
    actor_name: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.sentence_like,
        title="문장 SNS 좋아요 알림",
        message=f"{shorten_text(actor_name, 20)}님이 내 문장을 좋아합니다.",
        target_url=f"/sentence-detail.html?id={sentence_id}",
    )


def create_sentence_bookmark_notification(
    db: Session,
    *,
    user_id: int,
    sentence_id: int,
    actor_name: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.sentence_bookmark,
        title="문장 SNS 북마크 알림",
        message=f"{shorten_text(actor_name, 20)}님이 내 문장을 저장했습니다.",
        target_url=f"/sentence-detail.html?id={sentence_id}",
    )


def create_follow_notification(
    db: Session,
    *,
    user_id: int,
    follower_name: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.user_follow,
        title="새 팔로워가 생겼습니다",
        message=f"{shorten_text(follower_name, 20)}님이 회원님을 팔로우했습니다.",
        target_url="/follow-list.html",
    )


def create_inquiry_received_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    inquiry_title: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.inquiry_received,
        title="문의가 접수되었습니다",
        message=shorten_text(inquiry_title, 90),
        target_url="/cs.html#inquiry",
    )


def create_partnership_inquiry_received_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    inquiry_title: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.partnership_inquiry_received,
        title="제휴 문의가 접수되었습니다",
        message=shorten_text(inquiry_title, 90),
        target_url="/contact.html",
    )


def create_inquiry_reply_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    inquiry_title: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.inquiry_replied,
        title="문의 답변이 등록되었습니다",
        message=shorten_text(inquiry_title, 90),
        target_url="/cs.html#inquiry",
    )


def create_inquiry_reply_updated_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    inquiry_title: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.inquiry_reply_updated,
        title="문의 답변이 수정되었습니다",
        message=shorten_text(inquiry_title, 90),
        target_url="/cs.html#inquiry",
    )


def create_inquiry_status_changed_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    old_status: str,
    new_status: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.inquiry_status_changed,
        title="문의 상태가 변경되었습니다",
        message=f"{old_status} → {new_status}",
        target_url="/cs.html#inquiry",
    )


def create_partnership_additional_info_requested_notification(
    db: Session,
    *,
    user_id: int,
    inquiry_id: int,
    request_message: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.partnership_additional_info_requested,
        title="제휴 문의 추가 자료 요청",
        message=shorten_text(request_message, 100),
        target_url="/contact.html",
    )


def create_review_helpful_notification(
    db: Session,
    *,
    user_id: int,
    review_id: int,
    book_id: int,
    actor_name: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.review_helpful,
        title="내 리뷰에 도움돼요가 눌렸습니다",
        message=f"{shorten_text(actor_name, 20)}님이 리뷰를 추천했습니다.",
        target_url=f"/book-detail.html?id={book_id}&tab=reviews&reviewId={review_id}",
    )


def create_review_comment_notification(
    db: Session,
    *,
    user_id: int,
    review_id: int,
    book_id: int,
    actor_name: str,
    comment_content: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.review_comment,
        title="내 리뷰에 댓글이 달렸습니다",
        message=f"{shorten_text(actor_name, 20)}: {shorten_text(comment_content, 72)}",
        target_url=f"/book-detail.html?id={book_id}&tab=reviews&reviewId={review_id}",
    )


def create_review_comment_reply_notification(
    db: Session,
    *,
    user_id: int,
    review_id: int,
    book_id: int,
    actor_name: str,
    comment_content: str,
) -> Notification:
    return create_notification(
        db,
        user_id=user_id,
        notification_type=NotificationType.review_comment_reply,
        title="내 리뷰 댓글에 답글이 달렸습니다",
        message=f"{shorten_text(actor_name, 20)}: {shorten_text(comment_content, 72)}",
        target_url=f"/book-detail.html?id={book_id}&tab=reviews&reviewId={review_id}",
    )


def resolve_notice_notification_type(
    *,
    notice_type: str,
    title: str,
    content: str,
) -> NotificationType:
    if notice_type != "event":
        return NotificationType.notice_published

    normalized = f"{title}\n{content}".lower()
    ending_keywords = ("마감", "종료", "종료 임박", "closing", "deadline")
    result_keywords = ("당첨", "선정", "결과", "발표", "winner", "announce")
    if any(keyword in normalized for keyword in result_keywords):
        return NotificationType.event_result_announced
    if any(keyword in normalized for keyword in ending_keywords):
        return NotificationType.event_ending_soon
    return NotificationType.event_starting_soon


def create_notice_broadcast_notifications(
    db: Session,
    *,
    notice_id: int,
    notice_type: str,
    title: str,
    content: str,
) -> tuple[int, int]:
    notification_type = resolve_notice_notification_type(
        notice_type=notice_type,
        title=title,
        content=content,
    )
    target_url = f"/notice-detail.html?id={notice_id}"
    user_ids = [row[0] for row in db.query(User.id).filter(User.is_active == True).all()]  # noqa: E712
    return create_notifications_for_users(
        db,
        user_ids=user_ids,
        notification_type=notification_type,
        title=shorten_text(title, 80) or "공지사항 알림",
        message=shorten_text(content, 120) or "새 공지사항이 등록되었습니다.",
        target_url=target_url,
        notify_admin_health=True,
    )


def create_admin_report_received_notification(
    db: Session,
    *,
    report_id: int,
    target_type: str,
    target_id: int,
    reason: str,
) -> int:
    return _notify_admins(
        db,
        notification_type=NotificationType.admin_report_received,
        title="신고가 접수되었습니다",
        message=f"신고 #{report_id} | 대상: {target_type}#{target_id} | 사유: {shorten_text(reason, 40)}",
        target_url="/erp.html",
    )


def maybe_notify_admin_inquiry_backlog(
    db: Session,
    *,
    threshold: int = 10,
) -> int:
    from app.models.inquiry import Inquiry, InquiryStatus

    pending_count = db.query(Inquiry).filter(Inquiry.status == InquiryStatus.pending).count()
    if pending_count < threshold:
        return 0

    return _notify_admins(
        db,
        notification_type=NotificationType.admin_inquiry_backlog,
        title="미처리 문의가 누적되고 있습니다",
        message=f"답변 대기 문의 {pending_count}건",
        target_url="/erp.html",
        dedupe_minutes=60,
    )


def create_admin_delivery_failed_notification(
    db: Session,
    *,
    failed_count: int,
) -> int:
    if failed_count <= 0:
        return 0
    return _notify_admins(
        db,
        notification_type=NotificationType.admin_notification_delivery_failed,
        title="알림 발송 실패 감지",
        message=f"실패 건수: {failed_count}건",
        target_url="/erp.html",
        dedupe_minutes=30,
    )


def create_admin_queue_backlog_notification(
    db: Session,
    *,
    queue_size: int,
) -> int:
    if queue_size <= 0:
        return 0
    return _notify_admins(
        db,
        notification_type=NotificationType.admin_notification_queue_backlog,
        title="알림 큐 적체 가능성 감지",
        message=f"대상 사용자 수: {queue_size}명",
        target_url="/erp.html",
        dedupe_minutes=30,
    )
