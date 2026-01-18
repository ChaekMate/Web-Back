import sys
from pathlib import Path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import requests
from app.core.config import settings
import json

headers = {
    "X-Naver-Client-Id": settings.NAVER_CLIENT_ID,
    "X-Naver-Client-Secret": settings.NAVER_CLIENT_SECRET
}

response = requests.get(
    "https://openapi.naver.com/v1/search/book.json",
    headers=headers,
    params={"query": "파이썬", "display": 3}
)

data = response.json()
print("=" * 60)
for i, item in enumerate(data.get("items", []), 1):
    print(f"\n📚 도서 {i}")
    print(f"제목: {item.get('title')}")
    print(f"출판일: {item.get('pubdate')}")
    print(f"\n전체 필드:")
    for key, value in item.items():
        print(f"  {key}: {value}")
    print("=" * 60)