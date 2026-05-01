"""
routers.py — API Route Definitions
=====================================
All endpoints are thin: parse → call service → return schema.
No business logic lives here.

Routes:
  /auth       — register, login
  /products   — CRUD with RBAC
  /orders     — place, list, transition
  /analytics  — dashboard
  /health     — liveness + readiness
  /metrics    — prometheus-style snapshot
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from src.api.dependencies import (
    get_current_user,
    get_tenant_id,
    require_permission,
    require_role,
)
from src.api.schemas import (
    DashboardResponse,
    HealthResponse,
    LoginRequest,
    OrderCreate,
    OrderResponse,
    OrderTransition,
    PagedResponse,
    ProductCreate,
    ProductResponse,
    ProductUpdate,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from src.cache.cache import CacheManager, get_cache
from src.core.config import settings
from src.core.exceptions import AppError, ConflictError, NotFoundError, OrderStateError
from src.core.security import Permission, Role
from src.database.database import get_db, health_check
from src.models.models import User
from src.monitoring.metrics import MetricsRegistry
from src.services.services import (
    AnalyticsService,
    AuthService,
    OrderService,
    ProductService,
)

metrics = MetricsRegistry.instance()


# ── Error helper ─────────────────────────────────────────────────────────────

def _to_http(exc: AppError) -> HTTPException:
    mapping = {
        "NOT_FOUND": 404,
        "CONFLICT": 409,
        "VALIDATION_ERROR": 422,
        "AUTH_ERROR": 401,
        "AUTHZ_ERROR": 403,
        "INSUFFICIENT_STOCK": 422,
        "ORDER_STATE_ERROR": 422,
        "RATE_LIMIT": 429,
    }
    return HTTPException(
        status_code=mapping.get(exc.code, 500),
        detail={"error": exc.message, "code": exc.code},
    )


# ── Auth router ───────────────────────────────────────────────────────────────

auth_router = APIRouter(prefix="/auth", tags=["Authentication"])


@auth_router.post("/register", response_model=UserResponse, status_code=201)
async def register(
    body: RegisterRequest,
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    """Register a new user account."""
    svc = AuthService(db, cache)
    try:
        user = svc.register(
            email=body.email,
            password=body.password,
            full_name=body.full_name,
            tenant_id=body.tenant_id,
        )
        db.commit()
        return UserResponse(**user.to_dict())
    except AppError as exc:
        raise _to_http(exc)


@auth_router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    """Authenticate and receive access + refresh tokens."""
    svc = AuthService(db, cache)
    try:
        access, refresh = svc.login(body.email, body.password, body.tenant_id)
        return TokenResponse(
            access_token=access,
            refresh_token=refresh,
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )
    except AppError as exc:
        raise _to_http(exc)


@auth_router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's profile."""
    return UserResponse(**current_user.to_dict())


# ── Product router ────────────────────────────────────────────────────────────

product_router = APIRouter(prefix="/products", tags=["Products"])


@product_router.get("/", response_model=PagedResponse[ProductResponse])
async def list_products(
    category: Optional[str] = Query(None),
    product_status: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.PRODUCT_READ)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = ProductService(db, cache)
    products, total = svc.list(tenant_id, category, product_status, page, page_size)
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PagedResponse(
        items=[ProductResponse.from_orm_model(p) for p in products],
        total=total, page=page, page_size=page_size,
        total_pages=total_pages, has_next=page < total_pages,
    )


@product_router.get("/{product_id}", response_model=ProductResponse)
async def get_product(
    product_id: str,
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.PRODUCT_READ)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = ProductService(db, cache)
    try:
        return ProductResponse.from_orm_model(svc.get(product_id, tenant_id))
    except NotFoundError as exc:
        raise _to_http(exc)


@product_router.post("/", response_model=ProductResponse, status_code=201)
async def create_product(
    body: ProductCreate,
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.PRODUCT_WRITE)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = ProductService(db, cache)
    product = svc.create(tenant_id=tenant_id, **body.model_dump())
    db.commit()
    return ProductResponse.from_orm_model(product)


@product_router.patch("/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: str,
    body: ProductUpdate,
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.PRODUCT_WRITE)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = ProductService(db, cache)
    try:
        updated = svc.update(product_id, tenant_id, **body.model_dump(exclude_none=True))
        db.commit()
        return ProductResponse.from_orm_model(updated)
    except NotFoundError as exc:
        raise _to_http(exc)


@product_router.delete("/{product_id}", status_code=204)
async def delete_product(
    product_id: str,
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.PRODUCT_DELETE)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = ProductService(db, cache)
    try:
        svc.delete(product_id, tenant_id)
        db.commit()
    except NotFoundError as exc:
        raise _to_http(exc)


# ── Order router ──────────────────────────────────────────────────────────────

order_router = APIRouter(prefix="/orders", tags=["Orders"])


@order_router.post("/", response_model=OrderResponse, status_code=201)
async def place_order(
    body: OrderCreate,
    tenant_id: str = Depends(get_tenant_id),
    current_user: User = Depends(require_permission(Permission.ORDER_WRITE)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = OrderService(db, cache)
    try:
        order = svc.place_order(
            user_id=current_user.id,
            tenant_id=tenant_id,
            items=[i.model_dump() for i in body.items],
            notes=body.notes,
        )
        db.commit()
        return OrderResponse.from_orm_model(order)
    except AppError as exc:
        raise _to_http(exc)


@order_router.get("/", response_model=PagedResponse[OrderResponse])
async def list_orders(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    tenant_id: str = Depends(get_tenant_id),
    current_user: User = Depends(require_permission(Permission.ORDER_READ)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = OrderService(db, cache)
    orders, total = svc.list_for_user(current_user.id, tenant_id, page, page_size)
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PagedResponse(
        items=[OrderResponse.from_orm_model(o) for o in orders],
        total=total, page=page, page_size=page_size,
        total_pages=total_pages, has_next=page < total_pages,
    )


@order_router.patch("/{order_id}/status", response_model=OrderResponse)
async def transition_order(
    order_id: str,
    body: OrderTransition,
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.ORDER_MANAGE)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = OrderService(db, cache)
    try:
        order = svc.transition(order_id, tenant_id, body.status)
        db.commit()
        return OrderResponse.from_orm_model(order)
    except AppError as exc:
        raise _to_http(exc)


# ── Analytics router ──────────────────────────────────────────────────────────

analytics_router = APIRouter(prefix="/analytics", tags=["Analytics"])


@analytics_router.get("/dashboard", response_model=DashboardResponse)
async def dashboard(
    tenant_id: str = Depends(get_tenant_id),
    _: User = Depends(require_permission(Permission.ANALYTICS_READ)),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
):
    svc = AnalyticsService(db, cache)
    return DashboardResponse(**svc.dashboard(tenant_id))


# ── System routers ────────────────────────────────────────────────────────────

system_router = APIRouter(tags=["System"])


@system_router.get("/health", response_model=HealthResponse)
async def health():
    """Liveness + readiness probe — used by Kubernetes and load balancers."""
    db_ok = health_check()
    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        database=db_ok,
        timestamp=datetime.now(timezone.utc),
    )


@system_router.get("/metrics")
async def get_metrics(_: User = Depends(require_role(Role.ADMIN, Role.SUPER_ADMIN))):
    """Return a live metrics snapshot (admin only)."""
    return MetricsRegistry.instance().snapshot()
