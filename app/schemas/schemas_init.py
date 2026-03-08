from app.schemas.auth import (
    RefreshTokenRequest,
    TokenResponse,
    UserResponse,
    MessageResponse,
)
from app.schemas.book import (
    BookBase,
    BookDetail,
    BookResponse,
    BookDetailResponse,
    BookListResponse,
    RecommendedBook,
    RecommendedBookList,
    BookCreate,
    BookUpdate,
)
from app.schemas.personalization import (
    TasteProfileAnalyzeRequest,
    TasteProfileAnalyzeResponse,
    TasteProfileData,
    PersonalizationConsentUpdateRequest,
    PersonalizationConsentStatusResponse,
    PersonalizedCompareRequest,
    PersonalizedCompareResponse,
    PersonalizedBookFit,
    BookDiscussionRequest,
    BookDiscussionResponse,
    DiscussionHistoryBook,
    DiscussionHistoryTurn,
    DiscussionHistoryItem,
    DiscussionHistoryListResponse,
    DiscussionHistoryDetailResponse,
)
from app.schemas.notification import (
    NotificationResponse,
    NotificationListData,
    NotificationListResponse,
    NotificationUnreadCountResponse,
    NotificationReadResponse,
)
from app.schemas.report import (
    ContentReportCreateRequest,
    ContentReportStatusUpdateRequest,
    ContentReportResponse,
    ContentReportListResponse,
)

__all__ = [
    # Auth
    "RefreshTokenRequest",
    "TokenResponse",
    "UserResponse",
    "MessageResponse",
    # Book
    "BookBase",
    "BookDetail",
    "BookResponse",
    "BookDetailResponse",
    "BookListResponse",
    "RecommendedBook",
    "RecommendedBookList",
    "BookCreate",
    "BookUpdate",
    # Personalization
    "TasteProfileAnalyzeRequest",
    "TasteProfileAnalyzeResponse",
    "TasteProfileData",
    "PersonalizationConsentUpdateRequest",
    "PersonalizationConsentStatusResponse",
    "PersonalizedCompareRequest",
    "PersonalizedCompareResponse",
    "PersonalizedBookFit",
    "BookDiscussionRequest",
    "BookDiscussionResponse",
    "DiscussionHistoryBook",
    "DiscussionHistoryTurn",
    "DiscussionHistoryItem",
    "DiscussionHistoryListResponse",
    "DiscussionHistoryDetailResponse",
    # Notification
    "NotificationResponse",
    "NotificationListData",
    "NotificationListResponse",
    "NotificationUnreadCountResponse",
    "NotificationReadResponse",
    # Report
    "ContentReportCreateRequest",
    "ContentReportStatusUpdateRequest",
    "ContentReportResponse",
    "ContentReportListResponse",
]
