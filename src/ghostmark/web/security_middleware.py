"""ASGI middleware for running GhostMark's web UI on the public internet.

Two independent concerns, kept in separate middleware classes:

- ``SecurityHeadersMiddleware``: sets defensive response headers on every
  response (CSP, no-sniff, no-frame, etc). GhostMark intentionally never
  adds CORS headers -- the frontend is same-origin only, so there is no
  legitimate cross-origin caller and no ``Access-Control-Allow-Origin`` is
  ever set.
- ``RateLimitMiddleware``: a simple in-memory sliding-window limiter per
  client IP, applied only to ``/api/*`` routes. This is intentionally
  lightweight (no Redis, no external service) since GhostMark is meant to
  stay a small, dependency-light tool -- see ``GHOSTMARK_RATE_LIMIT_PER_MINUTE``.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), interest-cohort=()"
        response.headers["Content-Security-Policy"] = _CSP
        response.headers["Server"] = "GhostMark"
        # Pages name their CSS and JS by content version (static_versions.py):
        # an old page kept by the browser would keep the old files too.
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response


def _client_ip(request: Request) -> str:
    """The caller's IP for rate limiting, behind exactly ONE trusted proxy.

    Supported topology (current production): Internet -> Caddy ->
    127.0.0.1:8765 -> app. Caddy (>=2.5) IGNORES X-Forwarded-For arriving
    from untrusted clients by default ("the proxy will ignore their
    values from incoming requests, to prevent spoofing" -- Caddy
    reverse_proxy docs), so the header the app receives contains only the
    real client address.

    Defense in depth for THAT topology: we take the RIGHTMOST entry
    rather than the first. With a single trusted reverse proxy the
    rightmost entry is the address the proxy itself observed and is the
    only part of the chain a client can never forge -- correct both when
    the proxy strips inbound XFF (modern Caddy) and when a proxy appends
    to it (the older/other common behavior, where trusting the FIRST
    entry would let any client spoof its way past per-IP rate limiting).

    NOT a universal rule: if a CDN or any second proxy layer is ever put
    in front of Caddy, the rightmost entry becomes the CDN's OWN address
    (rate limiting would lump all visitors together), and picking the
    real client requires walking the chain right-to-left past an
    explicitly configured list of trusted proxy IPs. Re-audit this
    function (and Caddy's trusted_proxies) before any such change.
    """

    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    if request.client:
        return request.client.host
    return "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window rate limit per client IP, applied only to /api/ routes
    (``requests_per_minute``, from GHOSTMARK_RATE_LIMIT_PER_MINUTE)."""

    def __init__(
        self,
        app,
        *,
        requests_per_minute: int,
        window_seconds: int = 60,
        exempt_prefixes: tuple[str, ...] = (),
    ) -> None:
        super().__init__(app)
        self._limit = requests_per_minute
        self._window = window_seconds
        # /api/ paths that authenticate by other means (a Bearer pack token,
        # a Stripe webhook signature) and legitimately burst above the
        # anonymous per-IP budget -- see ghostmark.web.batch.
        self._exempt_prefixes = exempt_prefixes
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/") or path.startswith(self._exempt_prefixes):
            return await call_next(request)

        ip = _client_ip(request)
        now = time.time()
        with self._lock:
            hits = self._hits[ip]
            while hits and now - hits[0] > self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                retry_after = max(1, int(self._window - (now - hits[0])))
                return JSONResponse(
                    {"detail": "Too many requests. Please slow down and try again shortly."},
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
            hits.append(now)

        return await call_next(request)
