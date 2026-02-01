"""
위시리스트 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from typing import List

from app.core.database import get_db
from app.models.wishlist import Wishlist
from app.models.book import Book
from app.schemas.wishlist import (
    WishlistItemCreate,
    WishlistItemResponse,
    WishlistResponse,
    WishlistBatchDeleteRequest
)
from app.core.auth import get_current_user
from app.models.user import User

router = APIRouter()


def serialize_wishlist_item(wishlist: Wishlist) -> dict:
    """위시리스트 아이템을 딕셔너리로 변환"""
    
    book = wishlist.book
    DEFAULT_IMAGE = "https://via.placeholder.com/150x220/e0e0e0/999999?text=No+Image"
     
    return {
        "id": wishlist.id,
        "book_id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else "",
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "price": book.price,
        "image_url": book.cover_image or DEFAULT_IMAGE,
        "description": book.description,
        "created_at": wishlist.created_at
    }


@router.get("", response_model=WishlistResponse)
async def get_wishlist(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    현재 사용자의 위시리스트 조회
    
    - 로그인한 사용자의 위시리스트 전체 목록을 반환합니다
    - 최신 추가순으로 정렬됩니다
    """
    try:
        # 사용자의 위시리스트 조회 (최신순)
        wishlists = (
            db.query(Wishlist)
            .filter(Wishlist.user_id == current_user.id)
            .order_by(Wishlist.created_at.desc())
            .all()
        )

        items = [serialize_wishlist_item(w) for w in wishlists]

        return {
            "items": items,
            "total": len(items)
        }

    except Exception as e:
        print(f"❌ 위시리스트 조회 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="위시리스트를 불러오는데 실패했습니다"
        )


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_to_wishlist(
    request: WishlistItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    위시리스트에 도서 추가
    
    - **book_id**: 추가할 도서 ID
    - 이미 위시리스트에 있는 도서는 중복 추가되지 않습니다
    """
    try:
        # 1. 도서가 존재하는지 확인
        book = db.query(Book).filter(Book.id == request.book_id).first()
        if not book:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="해당 도서를 찾을 수 없습니다"
            )

        # 2. 이미 위시리스트에 있는지 확인
        existing = (
            db.query(Wishlist)
            .filter(
                Wishlist.user_id == current_user.id,
                Wishlist.book_id == request.book_id
            )
            .first()
        )

        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="이미 위시리스트에 추가된 도서입니다"
            )

        # 3. 위시리스트에 추가
        new_wishlist = Wishlist(
            user_id=current_user.id,
            book_id=request.book_id
        )
        db.add(new_wishlist)
        db.commit()
        db.refresh(new_wishlist)

        print(f"✅ 위시리스트 추가: user_id={current_user.id}, book_id={request.book_id}")

        return {
            "success": True,
            "message": "위시리스트에 추가되었습니다",
            "data": serialize_wishlist_item(new_wishlist)
        }

    except HTTPException:
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="이미 위시리스트에 추가된 도서입니다"
        )
    except Exception as e:
        db.rollback()
        print(f"❌ 위시리스트 추가 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="위시리스트 추가 중 오류가 발생했습니다"
        )


@router.delete("/{wishlist_id}", status_code=status.HTTP_200_OK)
async def delete_from_wishlist(
    wishlist_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    위시리스트에서 도서 삭제
    
    - **wishlist_id**: 삭제할 위시리스트 아이템 ID
    - 본인의 위시리스트 아이템만 삭제할 수 있습니다
    """
    try:
        # 위시리스트 아이템 조회
        wishlist = (
            db.query(Wishlist)
            .filter(
                Wishlist.id == wishlist_id,
                Wishlist.user_id == current_user.id
            )
            .first()
        )

        if not wishlist:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="위시리스트 항목을 찾을 수 없습니다"
            )

        # 삭제
        db.delete(wishlist)
        db.commit()

        print(f"✅ 위시리스트 삭제: wishlist_id={wishlist_id}")

        return {
            "success": True,
            "message": "위시리스트에서 삭제되었습니다"
        }

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"❌ 위시리스트 삭제 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="위시리스트 삭제 중 오류가 발생했습니다"
        )


@router.delete("/batch-delete", status_code=status.HTTP_200_OK)
async def batch_delete_from_wishlist(
    request: WishlistBatchDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    위시리스트에서 여러 도서 일괄 삭제
    
    - **ids**: 삭제할 위시리스트 아이템 ID 목록
    - 본인의 위시리스트 아이템만 삭제할 수 있습니다
    """
    try:
        if not request.ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="삭제할 항목을 선택해주세요"
            )

        # 사용자의 위시리스트 아이템만 삭제
        deleted_count = (
            db.query(Wishlist)
            .filter(
                Wishlist.id.in_(request.ids),
                Wishlist.user_id == current_user.id
            )
            .delete(synchronize_session=False)
        )

        db.commit()

        print(f"✅ 위시리스트 일괄 삭제: {deleted_count}개 항목 삭제")

        return {
            "success": True,
            "message": f"{deleted_count}개 항목이 삭제되었습니다",
            "deleted_count": deleted_count
        }

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"❌ 위시리스트 일괄 삭제 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="위시리스트 삭제 중 오류가 발생했습니다"
        )


@router.get("/check/{book_id}", status_code=status.HTTP_200_OK)
async def check_wishlist(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    특정 도서가 위시리스트에 있는지 확인
    
    - **book_id**: 확인할 도서 ID
    - 위시리스트에 있으면 True, 없으면 False 반환
    """
    try:
        exists = (
            db.query(Wishlist)
            .filter(
                Wishlist.user_id == current_user.id,
                Wishlist.book_id == book_id
            )
            .first()
        ) is not None

        return {
            "success": True,
            "in_wishlist": exists
        }

    except Exception as e:
        print(f"❌ 위시리스트 확인 실패: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="위시리스트 확인 중 오류가 발생했습니다"
        )