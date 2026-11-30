"""Fetch an image by URL without letting the server be used to reach internal
addresses (SSRF). The first version passed any URL straight to an HTTP client
with redirects on, which would happily fetch cloud metadata endpoints.

Known gap: the hostname is resolved here and again by the HTTP client, so a
hostile DNS server could answer differently the second time. Production fix:
fetch through an egress proxy that enforces the allowlist."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

MAX_REDIRECTS = 3


class FetchRejected(ValueError):
    """Raised with a message that is safe to show the user."""


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def check_url(url: str, resolver=_resolve) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise FetchRejected("Only http and https image links are accepted.")
    if not parts.hostname or parts.username or parts.password:
        raise FetchRejected("That link is not a plain public web address.")
    try:
        addresses = resolver(parts.hostname)
    except OSError as exc:
        raise FetchRejected("Could not find that host.") from exc
    for addr in addresses:
        ip = ipaddress.ip_address(addr.split("%")[0])
        if not ip.is_global:
            raise FetchRejected("That link points to a private or internal address.")
    return parts.geturl()


async def fetch_image(url: str, max_bytes: int, timeout_s: float = 15.0) -> bytes:
    import httpx  # imported here so URL checks can be tested without it

    current = check_url(url)
    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                async with client.stream("GET", current, headers={"User-Agent": "ClaimVision-prototype/0.2"}) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        target = resp.headers.get("location")
                        if not target:
                            raise FetchRejected("The link redirected without a destination.")
                        current = check_url(urljoin(current, target))  # re-check every hop
                        continue
                    if resp.status_code != 200:
                        raise FetchRejected(f"The image host answered with status {resp.status_code}.")
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
                        raise FetchRejected(f"That link returned {ctype}, not an image.")
                    data = bytearray()
                    async for chunk in resp.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > max_bytes:
                            raise FetchRejected(f"Image is larger than {max_bytes // (1024 * 1024)} MB.")
                    return bytes(data)
            except httpx.HTTPError as exc:
                raise FetchRejected("Could not download the image from that link.") from exc
    raise FetchRejected("Too many redirects.")
