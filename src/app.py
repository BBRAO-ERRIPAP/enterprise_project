"""
app.py — FastAPI Application Factory
======================================
Creates the FastAPI instance, registers middleware, mounts routers,
and sets up global exception handlers.

Usage::

    uvicorn src.app:app --reload
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from src.api.routers import (
    analytics_router,
    auth_router,
    order_router,
    product_router,
    system_router,
)
from src.core.config import settings
from src.core.exceptions import AppError
from src.database.database import create_all_tables
from src.middleware.middleware import (
    RateLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
    TenantMiddleware,
)
from src.monitoring.logger import get_logger

logger = get_logger(__name__)


def create_app() -> FastAPI:
    """Application factory — returns a configured FastAPI instance."""

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Enterprise-Grade Scalable Application Platform. "
            "Features: JWT auth, RBAC, multi-tenancy, caching, rate limiting."
        ),
        docs_url="/docs"        if not settings.is_production else None,
        redoc_url="/redoc"      if not settings.is_production else None,
        openapi_url="/openapi.json" if not settings.is_production else None,
        swagger_ui_parameters={"defaultModelsExpandDepth": -1},
        contact={
            "name":  settings.APP_NAME,
            "email": "admin@enterprise-platform.dev",
        },
        license_info={"name": "MIT"},
    )

    # ── Middleware (applied outer→inner) ──────────────────────────────────
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        requests=settings.RATE_LIMIT_REQUESTS,
        window=settings.RATE_LIMIT_WINDOW_SECONDS,
    )
    app.add_middleware(TenantMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Global exception handler ──────────────────────────────────────────
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        status_map = {
            "NOT_FOUND": 404, "CONFLICT": 409, "AUTH_ERROR": 401,
            "AUTHZ_ERROR": 403, "VALIDATION_ERROR": 422, "RATE_LIMIT": 429,
        }
        return JSONResponse(
            status_code=status_map.get(exc.code, 500),
            content={"error": exc.message, "code": exc.code},
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_exception", extra={"path": request.url.path})
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error", "code": "INTERNAL_ERROR"},
        )

    # ── Root endpoint ────────────────────────────────────────────────────
    @app.get("/", tags=["System"], summary="API root", include_in_schema=True)
    async def root():
        """Entry point — confirms the API is running and lists key URLs."""
        return {
            "message": f"{settings.APP_NAME} is running",
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "docs":    "/docs",
            "redoc":   "/redoc",
            "health":  "/health",
            "api":     settings.API_PREFIX,
        }

    # ── Routers ───────────────────────────────────────────────────────────
    prefix = settings.API_PREFIX
    app.include_router(system_router)
    app.include_router(auth_router, prefix=prefix)
    app.include_router(product_router, prefix=prefix)
    app.include_router(order_router, prefix=prefix)
    app.include_router(analytics_router, prefix=prefix)

    # ── Startup / shutdown ────────────────────────────────────────────────
    @app.on_event("startup")
    async def startup() -> None:
        create_all_tables()
        logger.info("app_started", extra={
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "env": settings.ENVIRONMENT,
        })

    @app.on_event("shutdown")
    async def shutdown() -> None:
        logger.info("app_shutdown")

    return app


app = create_app()
