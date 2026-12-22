"""Rate limiting via slowapi."""

import os
from ipaddress import IPv6Address, IPv6Network, ip_address

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request


def visitor(request: Request) -> str:
    """Who a limit counts for: an IPv4 address, or the /64 network of an IPv6 one.

    One connection gets a whole /64 and can use any address in it.
    """
    address = get_remote_address(request)
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    if not isinstance(ip, IPv6Address):
        return address
    if ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    return str(IPv6Network((int(ip), 64), strict=False))


def storage() -> str:
    """Where the counts are kept. Several gateways share one limit only in Redis (``RATE_LIMIT_STORAGE_URL``,
    such as ``redis://:password@redis:6379/1``). In memory each process counts for itself."""
    return os.environ.get("RATE_LIMIT_STORAGE_URL", "").strip() or "memory://"


# When Redis does not answer, each process counts in memory until it does again: sign-in is not refused.
limiter = Limiter(key_func=visitor, storage_uri=storage(), in_memory_fallback_enabled=True)
