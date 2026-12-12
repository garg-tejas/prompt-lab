import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURL(ValueError):
    pass


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr.split("%")[0])
    return ip.is_global and not ip.is_multicast


def check_public_url(url: str) -> None:
    """Reject non-http(s) URLs and hosts resolving to private, loopback or link-local addresses."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeURL("URL must be http(s) with a host")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeURL(f"Cannot resolve host: {parts.hostname}") from exc
    for info in infos:
        if not _is_public(info[4][0]):
            raise UnsafeURL("URL resolves to a non-public address")


async def acheck_public_url(url: str) -> None:
    await asyncio.to_thread(check_public_url, url)
