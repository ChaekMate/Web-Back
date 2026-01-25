"""데이터 포맷팅 유틸리티"""

def format_author(author: str) -> str:
    """
    저자명 포맷팅: ^ 구분자를 , 로 변경
    
    Args:
        author: 원본 저자명 (예: "김영하^이창동^박민규")
    
    Returns:
        포맷된 저자명 (예: "김영하, 이창동, 박민규")
    """
    if not author:
        return ""
    return author.replace("^", ", ")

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