"""
middleware.py — FastAPI Middleware Stack
=========================================
Applied in order (outermost first):

  1. RequestContextMiddleware  — injects request_id, starts timer, logs completion
  2. TenantMiddleware          — resolves tenant from header / JWT, sets context
  3. RateLimitMiddleware       — token-bucket per IP+tenant
  4. SecurityHeadersMiddleware — adds OWASP-recommended response headers
"""

import time
import uuid
from collections import defaultdict
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.monitoring.logger import get_logger, set_request_context
from src.monitoring.metrics import MetricsRegistry

logger = get_logger(__name__)
metrics = MetricsRegistry.instance()


class RequestContextMiddleware(BaseHTTPMiddleware):
    """
    Assign a unique request_id to every request and log completion.

    Emits:
      - request_started (DEBUG)
      - request_complete (INFO) with method, path, status, duration_ms
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        rid = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        set_request_context(rid)
        request.state.request_id = rid

        start = time.perf_counter()
        logger.debug("request_started", extra={
            "http_method": request.method,
            "http_path": request.url.path,
        })

        response = await call_next(request)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Response-Time"] = f"{elapsed_ms}ms"

        metrics.counter("http.requests").inc()
        metrics.histogram("http.duration_ms").observe(elapsed_ms)
        metrics.counter(f"http.status.{response.status_code // 100}xx").inc()

        logger.info("request_complete", extra={
            "http_method": request.method,
            "http_path": request.url.path,
            "http_status": response.status_code,
            "duration_ms": elapsed_ms,
        })
        return response


class TenantMiddleware(BaseHTTPMiddleware):
    """
    Resolve the current tenant from the X-Tenant-ID header.
    Falls back to 'default' for single-tenant deployments.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        tenant_id = request.headers.get("X-Tenant-ID", "default")
        request.state.tenant_id = tenant_id
        # Update log context (request_id already set by prior middleware)
        set_request_context(
            request_id=getattr(request.state, "request_id", "-"),
            tenant_id=tenant_id,
        )
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Simple sliding-window rate limiter keyed on client IP.

    Limits: RATE_LIMIT_REQUESTS per RATE_LIMIT_WINDOW_SECONDS.
    Returns HTTP 429 with Retry-After header on breach.
    Health and metrics endpoints are excluded.
    """

    EXCLUDED_PATHS = {"/health", "/api/v1/metrics", "/docs", "/openapi.json"}

    def __init__(self, app, requests: int = 100, window: int = 60) -> None:
        super().__init__(app)
        self._limit = requests
        self._window = window
        self._buckets: dict[str, list] = defaultdict(list)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if request.url.path in self.EXCLUDED_PATHS:
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        bucket = self._buckets[client_ip]

        # Remove timestamps outside the window
        self._buckets[client_ip] = [t for t in bucket if now - t < self._window]

        if len(self._buckets[client_ip]) >= self._limit:
            metrics.counter("http.rate_limited").inc()
            logger.warning("rate_limit_exceeded", extra={"client_ip": client_ip})
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=429,
                content={"error": "Rate limit exceeded", "code": "RATE_LIMIT"},
                headers={"Retry-After": str(self._window)},
            )

        self._buckets[client_ip].append(now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Add OWASP-recommended security headers to every response.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cache-Control"] = "no-store"
        return response
