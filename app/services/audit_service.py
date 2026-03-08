"""Audit logging helpers."""

from __future__ import annotations

import json
from typing import Any

from fastapi import Request

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.user import User


_AUDIT_EXCLUDED_PREFIXES = {
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/static",
}


def _truncate(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    return cleaned[:limit]


def _client_ip(request: Request) -> str | None:
    forwarded_for = request.headers.get("x-forwarded-for")
    if forwarded_for:
        return _truncate(forwarded_for.split(",")[0], 128)
    if request.client and request.client.host:
        return _truncate(request.client.host, 128)
    return None


def should_audit_path(path: str) -> bool:
    if not path.startswith(settings.API_V1_PREFIX):
        return False
    return not any(path.startswith(prefix) for prefix in _AUDIT_EXCLUDED_PREFIXES)


def record_request_audit_log(request: Request, status_code: int) -> None:
    path = request.url.path
    if not should_audit_path(path):
        return

    details_payload: dict[str, Any] = {
        "query": sorted(request.query_params.keys()),
        "auth_method": getattr(request.state, "auth_method", None),
    }

    db = SessionLocal()
    try:
        entry = AuditLog(
            request_id=_truncate(getattr(request.state, "request_id", None), 64) or "unknown",
            tenant_id=_truncate(getattr(request.state, "tenant_id", None), 64) or settings.DEFAULT_TENANT_ID,
            user_id=getattr(request.state, "user_id", None),
            user_email=_truncate(getattr(request.state, "user_email", None), 255),
            action=f"{request.method} {path}",
            method=request.method,
            path=_truncate(path, 512) or path,
            status_code=status_code,
            success=status_code < 400,
            ip_address=_client_ip(request),
            user_agent=_truncate(request.headers.get("user-agent"), 512),
            details=json.dumps(details_payload, ensure_ascii=False),
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def record_security_event(
    *,
    action: str,
    request: Request | None = None,
    user: User | None = None,
    status_code: int = 200,
    details: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        entry = AuditLog(
            request_id=_truncate(getattr(request.state, "request_id", None), 64) if request else "system",
            tenant_id=(
                _truncate(getattr(request.state, "tenant_id", None), 64)
                if request else settings.DEFAULT_TENANT_ID
            ) or settings.DEFAULT_TENANT_ID,
            user_id=getattr(user, "id", None),
            user_email=_truncate(getattr(user, "email", None), 255),
            action=_truncate(action, 200) or "security_event",
            method=request.method if request else "SYSTEM",
            path=_truncate(request.url.path, 512) if request else "/system",
            status_code=status_code,
            success=status_code < 400,
            ip_address=_client_ip(request) if request else None,
            user_agent=_truncate(request.headers.get("user-agent"), 512) if request else None,
            details=_truncate(details, 4000),
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()
