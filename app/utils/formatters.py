"""데이터 포맷팅 유틸리티"""

import re


_AUTHOR_SEPARATOR_PATTERN = re.compile(r"\s*\^\s*")


def format_author(author: str) -> str:
    """
    저자명 포맷팅: 여러 저자 구분자를 ', '로 통일
    
    Args:
        author: 원본 저자명 (예: "김영하^이창동^박민규")
    
    Returns:
        포맷된 저자명 (예: "김영하, 이창동, 박민규")
    """
    if not author:
        return ""

    normalized = _AUTHOR_SEPARATOR_PATTERN.sub(", ", author.strip())
    normalized = re.sub(r"\s*,\s*", ", ", normalized)
    normalized = re.sub(r"(,\s*){2,}", ", ", normalized)
    return normalized.strip(" ,")

def format_book_data(book) -> dict:
    """
    Book 모델을 딕셔너리로 변환하며 포맷팅
    
    Args:
        book: Book 모델 인스턴스
    
    Returns:
        포맷된 딕셔너리
    """
    return {
        "id": book.id,
        "title": book.title,
        "author": format_author(book.author),
        "publisher": book.publisher,
        "price": book.price,
        "cover_image": book.cover_image,
        "rating": book.rating,
        "description": book.description,
        "theme": book.theme,
        "genre": book.genre if hasattr(book, 'genre') else None,
        "age_group": book.age_group if hasattr(book, 'age_group') else None,
    }
