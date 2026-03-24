from google import genai
from google.genai import types
import os
import random
import time
from typing import Optional, Dict, List
from dotenv import load_dotenv
from pathlib import Path

# 현재 디렉토리의 .env만 로드
current_dir = Path(__file__).parent
env_file = current_dir / ".env"
load_dotenv(env_file, override=False)

class CuratorAIService:
    """AI 기반 큐레이터 멘트 생성"""
    
    # 큐레이터 프로필
    CURATORS = [
        {"name": "김서연", "specialty": "문학 전문", "avatar": "김", "themes": ["healing", "growth"]},
        {"name": "이준호", "specialty": "자기계발 전문", "avatar": "이", "themes": ["work", "growth", "goals"]},
        {"name": "박민지", "specialty": "인문 전문", "avatar": "박", "themes": ["work", "growth"]},
        {"name": "최지훈", "specialty": "경영·경제 전문", "avatar": "최", "themes": ["work", "goals"]},
        {"name": "정수아", "specialty": "소설 전문", "avatar": "정", "themes": ["healing"]},
    ]
    
    def __init__(self):
        api_key = os.environ.get("GOOGLE_API_KEY")
        
        # ✅ 캐싱 및 Rate Limiting
        self.comment_cache = {}
        self.last_api_call = 0
        self.min_interval = 2  # 최소 2초 간격
        
        if api_key:
            try:
                self.client = genai.Client(api_key=api_key)
                self.enabled = True
                print(f"✅ Gemini API 활성화 (캐싱 사용)")
            except Exception as e:
                print(f"❌ Gemini API 설정 실패: {type(e).__name__}: {e}")
                self.enabled = False
                self.client = None
        else:
            self.enabled = False
            self.client = None
            print("⚠️ GOOGLE_API_KEY 없음 - 폴백 모드")
    
    def generate_comment_for_book(self, book: Dict) -> dict:
        """도서에 대한 큐레이터 + 추천 멘트 생성"""
        theme = book.get("theme", "growth")
        matching_curators = [c for c in self.CURATORS if theme in c["themes"]]
        curator = random.choice(matching_curators if matching_curators else self.CURATORS)
        
        if self.enabled:
            comment = self._generate_ai_comment(book, curator)
        else:
            comment = self._get_fallback_comment(theme)
        
        return {
            "curator_name": curator["name"],
            "curator_specialty": curator["specialty"],
            "curator_avatar": curator["avatar"],
            "comment": comment,
        }
    
    def _generate_ai_comment(self, book: Dict, curator: dict) -> str:
        """Gemini API로 멘트 생성"""
        title = book.get("title", "")
        book_id = book.get("id")
        
        # ✅ 캐시 확인
        cache_key = f"{book_id}_{title}"
        if cache_key in self.comment_cache:
            print(f"📦 캐시 사용: {title[:25]}...")
            return self.comment_cache[cache_key]
        
        # ✅ Rate Limiting
        current_time = time.time()
        time_since_last_call = current_time - self.last_api_call
        
        if time_since_last_call < self.min_interval:
            wait_time = self.min_interval - time_since_last_call
            print(f"⏳ Rate limit: {wait_time:.1f}초 대기...")
            time.sleep(wait_time)
        
        author = book.get("author", "").replace("^", ", ") if book.get("author") else ""
        theme = self._get_theme_korean(book.get("theme"))
        
        # ✅ 개선된 프롬프트
        prompt = f"""도서 큐레이터가 책을 추천하는 멘트를 작성합니다.

예제 1:
책: 아웃풋 트레이닝
멘트: 업무 효율을 높이고 커리어를 성장시키는 실용적인 인사이트가 가득합니다. 실전에 바로 적용할 수 있는 구체적인 방법론이 인상적입니다.

예제 2:
책: 작별하지 않는다  
멘트: 지친 마음에 따뜻한 위로를 건네는 한강 작가의 섬세한 문장이 돋보입니다. 삶과 죽음, 기억에 대한 깊이 있는 성찰을 경험할 수 있습니다.

예제 3:
책: 사피엔스
멘트: 인류의 역사를 통해 현재를 이해하고 미래를 예측하는 통찰력을 얻을 수 있습니다. 복잡한 역사를 흥미롭게 풀어낸 서술이 매력적입니다.

이제 다음 책의 멘트를 작성하세요.
- 책 제목: {title}
- 저자: {author}
- 테마: {theme}

규칙:
1. 정확히 2개의 완전한 문장으로 작성 (각 문장은 최소 20자 이상)
2. 첫 문장: 이 책의 핵심 가치와 내용
3. 두 번째 문장: 독자가 얻을 수 있는 구체적인 혜택
4. 인사말, 레이블 없이 바로 시작

멘트:"""

        try:
            response = self.client.models.generate_content(
                model='models/gemini-2.5-flash',
                contents=prompt,
                config=types.GenerateContentConfig(
                    max_output_tokens=250,
                    temperature=0.8,
                    top_p=0.95,
                    stop_sequences=["\n\n"],
                )
            )
            
            self.last_api_call = time.time()
            
            comment = response.text.strip()
            
            # 정제
            comment = comment.replace('"', '').replace("'", '').replace('`', '')
            comment = ' '.join(comment.split('\n'))
            
            # "멘트:" 레이블 제거
            if comment.startswith("멘트:"):
                comment = comment[3:].strip()
            
            # ✅ 완성되지 않은 문장 감지 및 재시도
            if not any(comment.endswith(end) for end in ['.', '!', '?', '다', '요', '죠']):
                print(f"⚠️ 문장 미완성: '{comment}'")
                return self._get_fallback_comment(book.get("theme"))
        
            # ✅ 최소 길이를 40자로 완화
            if len(comment) < 40:
                print(f"⚠️ 너무 짧음 ({len(comment)}자): '{comment}'")
                return self._get_fallback_comment(book.get("theme"))
            
            print(f"✅ AI 생성 ({len(comment)}자): '{title[:20]}...'")
            
            # ✅ 캐시 저장
            self.comment_cache[cache_key] = comment
            
            return comment
            
        except Exception as e:
            error_msg = str(e)
        
            if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
                print(f"⚠️ API 할당량 초과 - 폴백 사용")
                self.enabled = False
            else:
                print(f"❌ Gemini API 에러: {e}")
        
            return self._get_fallback_comment(book.get("theme"))
    
    def _get_theme_korean(self, theme: Optional[str]) -> str:
        """테마 한글 변환"""
        theme_map = {
            "work": "일과 성장",
            "healing": "힐링과 위로",
            "growth": "자기계발",
            "goals": "목표 달성"
        }
        return theme_map.get(theme, "자기계발")
    
    def _get_fallback_comment(self, theme: Optional[str]) -> str:
        """API 실패시 폴백 멘트"""
        fallbacks = {
            "work": "업무 효율을 높이고 커리어를 성장시키는 실용적인 인사이트가 가득합니다. 실전에 바로 적용할 수 있는 구체적인 방법론이 인상적입니다.",
            "healing": "지친 마음에 따뜻한 위로를 건네는 책입니다. 일상의 소소한 행복을 다시 느낄 수 있게 해줍니다.",
            "growth": "더 나은 나를 만들고 싶은 모든 분들께 추천합니다. 성장을 위한 구체적이고 실천 가능한 방법들을 제시합니다.",
            "goals": "목표를 현실로 만드는 구체적인 실행 전략을 배울 수 있습니다. 동기부여와 함께 실천력을 높여줍니다."
        }
        return fallbacks.get(theme, fallbacks["growth"])
    
    def generate_comments_for_books(self, books: List[Dict]) -> List[dict]:
        """여러 도서에 대한 큐레이터 추천 생성 (중복 방지)"""
        result = []
        used_curators = []
        
        for book in books:
            available_curators = [
                c for c in self.CURATORS
                if c["name"] not in used_curators[-2:]
            ]
            
            theme = book.get("theme", "growth")
            matching = [c for c in available_curators if theme in c["themes"]]
            curator = random.choice(matching if matching else available_curators)
            used_curators.append(curator["name"])
            
            if self.enabled:
                comment = self._generate_ai_comment(book, curator)
            else:
                comment = self._get_fallback_comment(theme)
            
            result.append({
                "book_id": book.get("id"),
                "curator_name": curator["name"],
                "curator_specialty": curator["specialty"],
                "curator_avatar": curator["avatar"],
                "comment": comment,
            })
        
        return result