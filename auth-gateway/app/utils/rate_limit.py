"""Rate limiting via slowapi."""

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


limiter = Limiter(key_func=visitor)
