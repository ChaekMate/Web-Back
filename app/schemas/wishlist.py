"""
위시리스트 스키마
"""

from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, List


class WishlistItemCreate(BaseModel):
    """위시리스트 아이템 생성 요청"""
    book_id: int


class WishlistItemResponse(BaseModel):
    """위시리스트 아이템 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    book_id: int
    title: str
    author: str
    publisher: str
    price: int
    image_url: str
    description: Optional[str] = None
    created_at: datetime

class WishlistResponse(BaseModel):
    """위시리스트 목록 응답"""
    items: List[WishlistItemResponse]
    total: int


class WishlistBatchDeleteRequest(BaseModel):
    """위시리스트 일괄 삭제 요청"""
    ids: List[int]
