import urllib.parse
from typing import Optional

from app.core.config import settings


class AffiliateService:
    """제휴 링크 생성 서비스"""
    
    @staticmethod
    def generate_coupang_link(title: str, author: str, isbn: Optional[str] = None) -> str:
        """쿠팡 검색 링크 생성"""
        keyword = " ".join(part for part in [title, author, isbn] if part).strip()
        encoded = urllib.parse.quote(keyword)
        partner_id = settings.COUPANG_PARTNER_ID.strip()
        if partner_id:
            return f"https://link.coupang.com/a/{partner_id}?q={encoded}"
        return f"https://www.coupang.com/np/search?q={encoded}&channel=user"
    
    @staticmethod
    def generate_aladin_link(isbn: Optional[str]) -> Optional[str]:
        """알라딘 링크 생성 (ISBN 기반)"""
        if not isbn:
            return None
        partner_id = settings.ALADIN_PARTNER_ID.strip()
        if partner_id:
            return f"https://www.aladin.co.kr/shop/wproduct.aspx?ISBN={isbn}&partner={partner_id}"
        return f"https://www.aladin.co.kr/shop/wproduct.aspx?ISBN={isbn}"
    
    @staticmethod
    def generate_yes24_link(title: str) -> str:
        """예스24 검색 링크"""
        encoded_title = urllib.parse.quote(title)
        return f"https://www.yes24.com/Product/Search?domain=BOOK&query={encoded_title}"
    
    @staticmethod
    def generate_kyobo_link(title: str) -> str:
        """교보문고 검색 링크"""
        encoded_title = urllib.parse.quote(title)
        return f"https://search.kyobobook.co.kr/search?keyword={encoded_title}&gbCode=TOT&target=total"

    @classmethod
    def generate_store_links(cls, title: str, author: str, isbn: Optional[str] = None) -> dict[str, Optional[str]]:
        return {
            "coupang": cls.generate_coupang_link(title, author, isbn),
            "aladin": cls.generate_aladin_link(isbn),
            "yes24": cls.generate_yes24_link(title),
            "kyobo": cls.generate_kyobo_link(title),
        }

    @classmethod
    def hydrate_book_links(cls, book) -> None:
        links = cls.generate_store_links(book.title or "", book.author or "", getattr(book, "isbn", None))
        book.coupang_link = links.get("coupang")
        book.aladin_link = links.get("aladin")
        book.yes24_link = links.get("yes24")
        book.kyobo_link = links.get("kyobo")
