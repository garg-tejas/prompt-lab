import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.config import get_settings

# NAT64 prefixes embed an IPv4 address, which may itself be private.
_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))


class UnsafeURL(ValueError):
    pass


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    if ip.version == 6 and any(ip in network for network in _NAT64):
        return False
    return ip.is_global and not ip.is_multicast


def check_public_url(url: str) -> None:
    """Reject non-http(s) URLs and hosts resolving to private, loopback or link-local addresses."""
    try:
        parts = urlsplit(url)
        port = parts.port or 443
    except ValueError as exc:
        raise UnsafeURL("URL is malformed") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("URL must be http(s) with a host")
    try:
        infos = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeURL(f"Cannot resolve host: {parts.hostname}") from exc
    for info in infos:
        if not _is_public(info[4][0]):
            raise UnsafeURL("URL resolves to a non-public address")


async def acheck_public_url(url: str) -> None:
    await asyncio.to_thread(check_public_url, url)


async def check_model_url(url: str) -> None:
    """Model endpoints are user-supplied, so they get the same guard as webhooks."""
    settings = get_settings()
    if settings.environment != "development" and not settings.allow_private_model_hosts:
        await acheck_public_url(url)
