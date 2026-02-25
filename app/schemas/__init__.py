from app.schemas.auth import (
    SignupRequest,
    SignupResponse,
    LoginRequest,
    TokenResponse,
    UserResponse,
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
    PersonalizedCompareRequest,
    PersonalizedCompareResponse,
    PersonalizedBookFit,
)

__all__ = [
    "SignupRequest",
    "SignupResponse", 
    "LoginRequest",
    "TokenResponse",
    "UserResponse",
    "BookBase",
    "BookDetail",
    "BookResponse",
    "BookDetailResponse",
    "BookListResponse",
    "RecommendedBook",
    "RecommendedBookList",
    "BookCreate",
    "BookUpdate",
    "TasteProfileAnalyzeRequest",
    "TasteProfileAnalyzeResponse",
    "TasteProfileData",
    "PersonalizedCompareRequest",
    "PersonalizedCompareResponse",
    "PersonalizedBookFit",
]
