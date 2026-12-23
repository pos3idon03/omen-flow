"""URL validation utilities to prevent SSRF (Server-Side Request Forgery).

Blocks requests to private networks, loopback addresses, cloud metadata
endpoints, and link-local ranges, also when a public name leads there.

A name can lead somewhere else a moment after it was checked. ``checked_transport``
closes that gap for the HTTP clients that this app makes itself: those of custom
MCP servers and of pictures. It stays open for models, whose clients are made
inside LiteLLM and the SDKs of the vendors, and for what another service fetches.
"""

import asyncio
import functools
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlparse
from urllib.request import getproxies

import httpx

from app.utils.config import get_env
from app.utils.errors import AddressNotAllowedError
from app.utils.logger import get_logger

logger = get_logger(__name__)

# The services of docker-compose.yml. ``ALLOWED_PRIVATE_HOSTS`` cannot name them. A model server is not among them.
APP_SERVICES = frozenset({
    "app-db", "arq-ui", "auth-gateway", "cadvisor", "chat-frontend", "checkpoint-db", "crawl4ai", "db-migrate",
    "documents-reader", "gotenberg", "grafana", "loki", "mcp-drawio", "mcp-excel", "mcp-markitdown", "mcp-pdf",
    "mcp-powerpoint", "mcp-runner", "mcp-word", "mcp-yahoo-finance", "neo4j", "phoenix", "phoenix-db", "postgrest", "prometheus", "promtail", "redis",
    "redis-exporter", "sandbox-service", "searxng", "supabase-gateway", "workflow-builder-backend",
    "workflow-builder-frontend", "workflow-worker",
})

_ALLOWED_SCHEMES = {"http", "https"}
_READ_DIFFERENTLY = re.compile(r"[\s\\\x00-\x1f\x7f]")  # by browsers than by Python


def _is_blocked_ip(ip_str: str) -> bool:
    """Return True unless *ip_str* is an address of the public internet. False for a host name."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    addr = getattr(addr, "ipv4_mapped", None) or addr
    return not addr.is_global or addr.is_multicast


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

    if _is_blocked_ip(hostname):
        return False

    resolved_ips = _resolve_host(hostname)
    if not resolved_ips:
        return True

    for ip_str in resolved_ips:
        if _is_blocked_ip(ip_str):
            logger.warning("SSRF blocked: a name that leads to a private address")
            return False

    return True


def is_public_page(url: str) -> bool:
    """Whether another service may fetch this page for us. Stricter than ``is_safe_url``.

    That service reads the address once more, in its own way. So it must be written
    plainly up to the path, and its name must be known here: for a name that is not,
    ``is_safe_url`` says yes.
    """
    try:
        parsed = urlparse(url)
        place, name = parsed.netloc, parsed.hostname or ""
    except (ValueError, AttributeError, TypeError):
        return False
    if _READ_DIFFERENTLY.search(url) or "%" in place or not place.isascii():
        return False
    return is_safe_url(url) and bool(_resolve_host(name))


def _named_hosts() -> set[str]:
    """Hosts of the own network that the person who runs the app lets through (``ALLOWED_PRIVATE_HOSTS``)."""
    return {h.strip().lower().rstrip(".") for h in get_env("ALLOWED_PRIVATE_HOSTS").split(",") if h.strip()}


def is_service_url_allowed(url: str) -> bool:
    """Whether a model or an MCP server may be at this address, which somebody entered in the app."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().rstrip(".")
    except (ValueError, AttributeError, TypeError):
        return False
    if host in APP_SERVICES or parsed.scheme not in _ALLOWED_SCHEMES:
        return False
    return host in _named_hosts() or is_safe_url(url)


def check_service_url(url: str) -> None:
    """Raise ``AddressNotAllowedError`` unless ``is_service_url_allowed``."""
    if not is_service_url_allowed(url):
        raise AddressNotAllowedError()


def guard_redirects() -> None:
    """Let no HTTP client of this process follow a redirect to where ``is_service_url_allowed`` says no.

    The clients that call models are made inside LiteLLM and the SDKs of the vendors,
    which follow redirects and offer no way to check them. All of them use httpx.
    A service may redirect within itself.
    """
    build = httpx._client.BaseClient._build_redirect_request
    if getattr(build, "guarded", False):
        return

    @functools.wraps(build)
    def checked(self: Any, request: httpx.Request, response: httpx.Response) -> httpx.Request:
        redirect = build(self, request, response)
        if redirect.url.host != request.url.host and not is_service_url_allowed(str(redirect.url)):
            logger.warning("Redirect to a private address not followed")
            raise httpx.RequestError("Redirect to an address that may not be used", request=request)
        return redirect

    checked.guarded = True
    httpx._client.BaseClient._build_redirect_request = checked


class _CheckedTransport(httpx.AsyncHTTPTransport):
    """Looks a name up once, refuses it if it leads to the own network, and connects to what it found."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host.lower().rstrip(".")
        if host in _named_hosts() - APP_SERVICES:
            return await super().handle_async_request(request)
        addresses = await asyncio.to_thread(_resolve_host, host)
        if not addresses:
            raise httpx.ConnectError("The name of the server was not found", request=request)
        if host in APP_SERVICES or any(_is_blocked_ip(address) for address in addresses):
            logger.warning("Connection to a private address refused")
            raise httpx.ConnectError("An address that may not be used", request=request)
        error: httpx.TransportError | None = None
        for address in sorted(addresses, key=lambda a: ":" in a):  # IPv4 first: a container often has no IPv6
            try:
                return await super().handle_async_request(httpx.Request(
                    request.method, request.url.copy_with(host=address), headers=request.headers, stream=request.stream,
                    extensions={**request.extensions, "sni_hostname": request.url.host},  # the certificate is for the name
                ))
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                error = exc
        raise error  # of the last address


def checked_transport() -> httpx.AsyncHTTPTransport | None:
    """For a client that calls an address which somebody entered. None behind a proxy, which looks names up itself."""
    return None if getproxies().keys() & {"http", "https", "all"} else _CheckedTransport()


def checked_client(
    headers: dict[str, str] | None = None, timeout: httpx.Timeout | None = None, auth: httpx.Auth | None = None,
) -> httpx.AsyncClient:
    """The client for an address that somebody entered, such as a custom MCP server. It connects only to one that was checked."""
    return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, transport=checked_transport())


def check_secure_url(url: str) -> None:
    """``check_service_url``, and https unless the host is one of ALLOWED_PRIVATE_HOSTS: what passes there are secrets."""
    check_service_url(url)
    parsed = urlparse(url)
    if parsed.scheme != "https" and (parsed.hostname or "").lower().rstrip(".") not in _named_hosts():
        raise AddressNotAllowedError("This sign-in server must use https.")
