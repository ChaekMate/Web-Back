"""
애널리틱스 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional

from app.core.database import get_db
from app.models.book import Book
from app.core.auth import get_current_user
from app.models.user import User

router = APIRouter()


class PurchaseClickRequest(BaseModel):
    """구매 클릭 이벤트 요청"""
    book_id: int
    store: str  # "coupang", "aladin", "yes24", "kyobo"
    source: str  # "wishlist", "detail", "home" 등


@router.post("/purchase-click")
async def track_purchase_click(
    request: PurchaseClickRequest,
    current_user: Optional[User] = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    구매 클릭 이벤트 추적
    
    - **book_id**: 클릭한 도서 ID
    - **store**: 이동한 서점
    - **source**: 클릭 발생 위치 (wishlist, detail, home 등)
    
    이벤트를 로그로 기록하고, 향후 분석에 활용합니다.
    """
    try:
        # 도서 존재 여부 확인
        book = db.query(Book).filter(Book.id == request.book_id).first()
        if not book:
            # 도서가 없어도 에러는 발생시키지 않음 (클라이언트 흐름 방해 방지)
            print(f"⚠️ 존재하지 않는 도서 클릭: book_id={request.book_id}")
        
        # 클릭 카운트 증가
        if book:
            book.click_count = (book.click_count or 0) + 1
            db.commit()
        
        # 로그 기록 (추후 별도 테이블로 관리 가능)
        user_id = current_user.id if current_user else "anonymous"
        print(f"📊 구매 클릭: user={user_id}, book_id={request.book_id}, "
              f"store={request.store}, source={request.source}")
        
        return {
            "success": True,
            "message": "클릭 이벤트가 기록되었습니다"
        }
        
    except Exception as e:
        # 애널리틱스는 실패해도 사용자 경험에 영향을 주지 않도록
        print(f"⚠️ 애널리틱스 기록 실패 (무시됨): {e}")
        return {
            "success": False,
            "message": "클릭 이벤트 기록 실패 (무시됨)"
        }