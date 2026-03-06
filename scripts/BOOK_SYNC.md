# Book Sync Guide

## 1) 인덱스 보강
```bash
cd Backend
python scripts/ensure_book_indexes.py
```

## 2) 최신화(증분 업데이트)
```bash
cd Backend
python scripts/run_book_sync_pipeline.py --mode refresh --max-pages-per-query 2
```

## 3) DB 증량 (목표 5천권)
```bash
cd Backend
python scripts/run_book_sync_pipeline.py --mode backfill --target-total 5000
```

## 4) 자동화
- GitHub Actions: `.github/workflows/book-sync.yml`
- 스케줄: 매일 KST 03:00 `refresh`
- 수동 실행: Actions > `Book Data Sync` > `Run workflow`

## Required Secrets
- `DATABASE_URL`
- `NAVER_CLIENT_ID`
- `NAVER_CLIENT_SECRET`
- `SECRET_KEY`
