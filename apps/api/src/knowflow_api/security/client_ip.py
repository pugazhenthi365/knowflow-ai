"""Client IP address for rate limiting and the audit trail.

``X-Forwarded-For`` is only trusted for the configured number of proxy hops. Each proxy
appends the address it received the request from, so with N trusted proxies the client is
the N-th entry from the right; anything further left could have been sent by the client.
"""

from __future__ import annotations

from ipaddress import ip_address

from starlette.requests import Request


def client_ip(request: Request, trusted_proxy_hops: int) -> str | None:
    peer = request.client.host if request.client else None
    if trusted_proxy_hops <= 0:
        return peer
    forwarded = [
        part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()
    ]
    if len(forwarded) < trusted_proxy_hops:
        return peer
    candidate = forwarded[-trusted_proxy_hops]
    try:
        return str(ip_address(candidate))
    except ValueError:
        return peer
