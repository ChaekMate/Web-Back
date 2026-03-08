"""Outbound HTTP safety helpers."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import settings


class SSRFProtectionError(ValueError):
    """Raised when outbound URL validation fails."""


def _is_allowed_host(hostname: str, allowed_hosts: set[str]) -> bool:
    if hostname in allowed_hosts:
        return True
    return any(hostname.endswith(f".{allowed}") for allowed in allowed_hosts)


def _reject_private_addresses(hostname: str, port: int | None) -> None:
    resolved = socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)
    for _, _, _, _, sockaddr in resolved:
        ip = ipaddress.ip_address(sockaddr[0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise SSRFProtectionError("Private or reserved address is not allowed")


def validate_outbound_url(url: str, *, allowed_hosts: set[str] | None = None) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"https", "http"}:
        raise SSRFProtectionError("Unsupported URL scheme")
    if parsed.scheme == "http" and not settings.ALLOW_HTTP_OUTBOUND:
        raise SSRFProtectionError("Plain HTTP outbound requests are not allowed")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise SSRFProtectionError("Hostname is required")

    effective_allowlist = {host.strip().lower() for host in settings.OUTBOUND_ALLOWED_HOSTS if host.strip()}
    if allowed_hosts:
        effective_allowlist.update({host.strip().lower() for host in allowed_hosts if host.strip()})

    if effective_allowlist and not _is_allowed_host(hostname, effective_allowlist):
        raise SSRFProtectionError("Outbound host is not allow-listed")

    _reject_private_addresses(hostname, parsed.port)
    return parsed.geturl()
