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
    # Auth
    "SignupRequest",
    "SignupResponse", 
    "LoginRequest",
    "TokenResponse",
    "UserResponse",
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
    "PersonalizedCompareRequest",
    "PersonalizedCompareResponse",
    "PersonalizedBookFit",
]
