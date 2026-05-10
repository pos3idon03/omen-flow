"""URL validation utilities to prevent SSRF (Server-Side Request Forgery).

Blocks requests to private networks, loopback addresses, cloud metadata
endpoints, and link-local ranges.  Resolves hostnames to catch DNS rebinding
attacks where an external domain points to an internal IP.
"""

import ipaddress
import socket
from urllib.parse import urlparse

from app.utils.logger import get_logger

logger = get_logger(__name__)

_BLOCKED_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("::ffff:127.0.0.0/104"),
    ipaddress.ip_network("::ffff:10.0.0.0/104"),
    ipaddress.ip_network("::ffff:172.16.0.0/108"),
    ipaddress.ip_network("::ffff:192.168.0.0/112"),
]

_ALLOWED_SCHEMES = {"http", "https"}


def _is_blocked_ip(ip_str: str) -> bool:
    """Return True if *ip_str* falls within any blocked network range."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return any(addr in net for net in _BLOCKED_NETWORKS)


def _resolve_host(hostname: str) -> list[str]:
    """Resolve *hostname* to IP addresses via DNS.

    Returns an empty list on resolution failure so the caller can decide
    whether to block or allow.
    """
    try:
        results = socket.getaddrinfo(hostname, None, socket.AF_UNSPEC, socket.SOCK_STREAM)
        return list({r[4][0] for r in results})
    except (socket.gaierror, OSError):
        return []


def is_safe_url(url: str, *, allow_localhost: bool = False) -> bool:
    """Return True if *url* is safe to fetch from the server side.

    Checks the scheme, parsed hostname, and DNS-resolved IPs against
    blocked ranges.  When *allow_localhost* is True, loopback and
    private addresses are permitted (useful for dev/test only).
    """
    if not url or not isinstance(url, str):
        return False

    try:
        parsed = urlparse(url)
    except Exception:
        return False

    if parsed.scheme not in _ALLOWED_SCHEMES:
        return False

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False

    if allow_localhost:
        return True

    try:
        addr = ipaddress.ip_address(hostname)
        if any(addr in net for net in _BLOCKED_NETWORKS):
            return False
        return True
    except ValueError:
        pass

    resolved_ips = _resolve_host(hostname)
    if not resolved_ips:
        return True

    for ip_str in resolved_ips:
        if _is_blocked_ip(ip_str):
            logger.warning(
                "SSRF blocked: hostname '%s' resolves to private IP %s (url: %s)",
                hostname, ip_str, url[:200],
            )
            return False

    return True


def validate_url(url: str, *, allow_localhost: bool = False) -> None:
    """Raise ``ValueError`` if *url* is not safe for server-side fetching."""
    if not is_safe_url(url, allow_localhost=allow_localhost):
        raise ValueError(
            f"URL blocked by SSRF policy: {url[:200]}"
        )
