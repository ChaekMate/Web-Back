from __future__ import annotations

from pathlib import Path
from typing import Optional
from urllib.parse import quote, unquote, urlparse

import boto3
from botocore.client import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings


class ObjectStorageService:
    def __init__(self) -> None:
        self.provider = (settings.OBJECT_STORAGE_PROVIDER or "local").strip().lower()
        self._client = None

    @property
    def uses_r2(self) -> bool:
        return self.provider == "r2"

    def upload_bytes(
        self,
        *,
        content: bytes,
        object_key: str,
        content_type: Optional[str] = None,
        local_dir: Optional[Path] = None,
        local_url_prefix: Optional[str] = None,
    ) -> str:
        if self.uses_r2:
            self._put_r2_object(content=content, object_key=object_key, content_type=content_type)
            return self._public_r2_url(object_key)

        if local_dir is None or not local_url_prefix:
            raise RuntimeError("로컬 업로드 경로 설정이 누락되었습니다.")

        local_dir.mkdir(parents=True, exist_ok=True)
        filename = Path(object_key).name
        save_path = local_dir / filename
        save_path.write_bytes(content)
        return f"{local_url_prefix.rstrip('/')}/{filename}"

    def delete_by_url(
        self,
        stored_url: Optional[str],
        *,
        local_dir: Optional[Path] = None,
        local_url_prefix: Optional[str] = None,
    ) -> None:
        if not stored_url:
            return

        if self.uses_r2:
            object_key = self._extract_r2_key(stored_url)
            if not object_key:
                return
            try:
                self._get_r2_client().delete_object(Bucket=settings.R2_BUCKET_NAME, Key=object_key)
            except (BotoCoreError, ClientError):
                return
            return

        if local_dir is None or not local_url_prefix:
            return

        filename = self._extract_local_filename(stored_url, local_url_prefix)
        if not filename:
            return

        local_path = local_dir / filename
        if local_path.exists():
            try:
                local_path.unlink()
            except OSError:
                return

    def _put_r2_object(self, *, content: bytes, object_key: str, content_type: Optional[str]) -> None:
        client = self._get_r2_client()
        try:
            client.put_object(
                Bucket=settings.R2_BUCKET_NAME,
                Key=object_key,
                Body=content,
                ContentType=content_type or "application/octet-stream",
            )
        except (BotoCoreError, ClientError) as exc:
            raise RuntimeError("R2 업로드에 실패했습니다.") from exc

    def _get_r2_client(self):
        if self._client is not None:
            return self._client

        missing = [
            name
            for name, value in [
                ("R2_ACCESS_KEY_ID", settings.R2_ACCESS_KEY_ID),
                ("R2_SECRET_ACCESS_KEY", settings.R2_SECRET_ACCESS_KEY),
                ("R2_BUCKET_NAME", settings.R2_BUCKET_NAME),
                ("R2_ENDPOINT_URL", settings.R2_ENDPOINT_URL),
                ("R2_PUBLIC_BASE_URL", settings.R2_PUBLIC_BASE_URL),
            ]
            if not value
        ]
        if missing:
            raise RuntimeError(f"R2 설정이 누락되었습니다: {', '.join(missing)}")

        self._client = boto3.client(
            "s3",
            endpoint_url=settings.R2_ENDPOINT_URL,
            aws_access_key_id=settings.R2_ACCESS_KEY_ID,
            aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
            region_name=settings.R2_REGION or "auto",
            config=BotoConfig(signature_version="s3v4"),
        )
        return self._client

    def _public_r2_url(self, object_key: str) -> str:
        base = settings.R2_PUBLIC_BASE_URL.rstrip("/")
        if not base:
            raise RuntimeError("R2_PUBLIC_BASE_URL이 설정되지 않았습니다.")
        return f"{base}/{quote(object_key)}"

    def _extract_r2_key(self, stored_url: str) -> Optional[str]:
        if not stored_url:
            return None

        public_base = settings.R2_PUBLIC_BASE_URL.rstrip("/")
        if public_base and stored_url.startswith(f"{public_base}/"):
            return unquote(stored_url[len(public_base) + 1 :])

        endpoint = settings.R2_ENDPOINT_URL.rstrip("/")
        bucket = settings.R2_BUCKET_NAME.strip()
        if endpoint and bucket and stored_url.startswith(f"{endpoint}/{bucket}/"):
            return unquote(stored_url[len(endpoint) + len(bucket) + 2 :])

        parsed = urlparse(stored_url)
        if parsed.scheme and parsed.netloc:
            path = parsed.path.lstrip("/")
            if bucket and path.startswith(f"{bucket}/"):
                return unquote(path[len(bucket) + 1 :])

        return None

    @staticmethod
    def _extract_local_filename(stored_url: str, local_url_prefix: str) -> Optional[str]:
        prefix = local_url_prefix.rstrip("/")
        if stored_url.startswith(f"{prefix}/"):
            return stored_url[len(prefix) + 1 :]

        parsed = urlparse(stored_url)
        if parsed.path.startswith(f"{prefix}/"):
            return parsed.path[len(prefix) + 1 :]

        return None


object_storage_service = ObjectStorageService()
