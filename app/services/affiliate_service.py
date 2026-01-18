import urllib.parse
from typing import Optional


class AffiliateService:
    """제휴 링크 생성 서비스"""
    
    # TODO: .env에서 파트너 ID 가져오기
    COUPANG_PARTNER_ID = "YOUR_PARTNER_ID"
    ALADIN_PARTNER_ID = "YOUR_PARTNER_ID"
    
    @staticmethod
    def generate_coupang_link(title: str, author: str, isbn: Optional[str] = None) -> str:
        """쿠팡 검색 링크 생성"""
        keyword = f"{title} {author}"
        encoded = urllib.parse.quote(keyword)
        # 쿠팡 파트너스 딥링크 (실제로는 쿠팡 API 사용 권장)
        return f"https://www.coupang.com/np/search?q={encoded}&channel=user"
    
    @staticmethod
    def generate_aladin_link(isbn: Optional[str]) -> Optional[str]:
        """알라딘 링크 생성 (ISBN 기반)"""
        if not isbn:
            return None
        # 알라딘 제휴 링크
        partner_id = AffiliateService.ALADIN_PARTNER_ID
        return f"https://www.aladin.co.kr/shop/wproduct.aspx?ISBN={isbn}&partner={partner_id}"
    
    @staticmethod
    def generate_yes24_link(title: str) -> str:
        """예스24 검색 링크"""
        encoded_title = urllib.parse.quote(title)
        return f"http://www.yes24.com/Product/Search?domain=BOOK&query={encoded_title}"
    
    @staticmethod
    def generate_kyobo_link(title: str) -> str:
        """교보문고 검색 링크"""
        encoded_title = urllib.parse.quote(title)
        return f"https://search.kyobobook.co.kr/search?keyword={encoded_title}&gbCode=TOT&target=total"