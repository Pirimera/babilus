"""Outbound URL security — SSRF protection for consumer-supplied URLs.

Validates URLs before the platform fetches them (job input media, callback
delivery). Blocks private/reserved/loopback/link-local targets so a tenant
cannot make the platform reach internal services (Redis, Postgres, workers,
cloud metadata endpoints).

Environment:
- ``SSRF_ALLOW_PRIVATE_URLS=true`` disables the private-range block (dev only).
- ``SSRF_ALLOWED_HOSTS=host1,host2`` exempts specific hostnames (e.g. an
  internal object store that must stay reachable).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import socket
from urllib.parse import urlparse, urlunparse

import httpx

ALLOWED_SCHEMES = ("http", "https")


class UrlSecurityError(ValueError):
    """Raised when a consumer-supplied URL fails SSRF validation."""


def _allow_private() -> bool:
    return os.environ.get("SSRF_ALLOW_PRIVATE_URLS", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("SSRF_ALLOWED_HOSTS", "")
    return frozenset(host.strip().lower() for host in raw.split(",") if host.strip())


def _unwrap_mapped_ip(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if isinstance(ip, ipaddress.IPv6Address):
        mapped = ip.ipv4_mapped or ip.sixtofour
        if mapped is not None:
            return mapped
        teredo = ip.teredo
        if teredo is not None:
            return teredo[1]
    return ip


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    ip = _unwrap_mapped_ip(ip)
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _format_ip_host(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    if isinstance(ip, ipaddress.IPv6Address):
        return f"[{ip}]"
    return str(ip)


def _resolve_safe_ip(
    host: str, port: int, *, purpose: str
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError):
        raise UrlSecurityError(f"{purpose}: cannot resolve host") from None

    for info in infos:
        resolved = ipaddress.ip_address(info[4][0])
        if not _is_forbidden_ip(resolved):
            return resolved

    raise UrlSecurityError(f"{purpose}: host resolves only to forbidden addresses")


def pin_outbound_url(url: str, *, purpose: str = "url") -> tuple[str, str | None]:
    """Validate a URL and pin its hostname to a vetted IP literal.

    Returns ``(pinned_url, host_header)``. ``host_header`` is set when the
    connection target was rewritten so callers can preserve SNI/virtual-host
    semantics via the original HTTP authority and TLS server name.
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise UrlSecurityError(f"{purpose}: invalid URL or port") from None

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlSecurityError(f"{purpose}: scheme must be http or https")

    # Reject even on trusted hosts. HTTPX converts URL credentials to a Basic header.
    if "@" in parsed.netloc:
        raise UrlSecurityError(f"{purpose}: URL credentials are not allowed")
    if not host:
        raise UrlSecurityError(f"{purpose}: URL has no host")
    if port == 0 or "\\" in parsed.netloc or any(c.isspace() for c in parsed.netloc):
        raise UrlSecurityError(f"{purpose}: invalid host or port")

    if _allow_private() or host.lower() in _allowed_hosts():
        return url, None

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_forbidden_ip(literal_ip):
            raise UrlSecurityError(f"{purpose}: address is in a forbidden range")
        return url, None

    resolved = _resolve_safe_ip(
        host, port or (443 if scheme == "https" else 80), purpose=purpose
    )
    pinned_host = _format_ip_host(resolved)
    netloc = f"{pinned_host}:{port}" if port is not None else pinned_host
    pinned_url = urlunparse(
        (
            parsed.scheme,
            netloc,
            parsed.path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )
    return pinned_url, host


def validate_outbound_url(url: str, *, purpose: str = "url") -> None:
    """Validate a consumer-supplied URL before the platform fetches it.

    Raises ``UrlSecurityError`` on invalid scheme, missing host, or resolution
    to a private/reserved address. Resolves DNS synchronously — call
    :func:`async_validate_outbound_url` from async code.
    """
    pin_outbound_url(url, purpose=purpose)


async def async_validate_outbound_url(url: str, *, purpose: str = "url") -> None:
    """Async wrapper — runs DNS resolution off the event loop."""
    await asyncio.to_thread(validate_outbound_url, url, purpose=purpose)


async def ssrf_request_hook(request: httpx.Request) -> None:
    """httpx request event hook — validates and pins every request, including redirects.

    Usage: ``httpx.AsyncClient(event_hooks={"request": [ssrf_request_hook]})``.
    """
    pinned_url, host_header = await asyncio.to_thread(
        pin_outbound_url,
        str(request.url),
        purpose="outbound request",
    )
    if host_header:
        # httpcore otherwise verifies the certificate against the pinned IP.
        request.extensions["sni_hostname"] = request.url.raw_host.decode("ascii")
        request.headers["Host"] = request.url.netloc.decode("ascii")
        request.url = httpx.URL(pinned_url)
