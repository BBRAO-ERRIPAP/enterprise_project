"""
schemas.py — Pydantic API Schemas
===================================
Request bodies and response models for the API layer.
Completely decoupled from SQLAlchemy ORM models — the API contract
can evolve independently of the database schema.
"""

from __future__ import annotations

from datetime import datetime
from typing import Generic, List, Optional, TypeVar
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

T = TypeVar("T")


# ── Generic paginated response ────────────────────────────────────────────────

class PagedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool


# ── Auth ──────────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    tenant_id: str = Field(default="default")

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    tenant_id: str = "default"


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int   # seconds


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool
    tenant_id: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Product ───────────────────────────────────────────────────────────────────

class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=5000)
    price: float = Field(gt=0)
    cost: float = Field(default=0.0, ge=0)
    stock: int = Field(default=0, ge=0)
    category: str = Field(default="general", max_length=100)

    @field_validator("price", "cost")
    @classmethod
    def round_currency(cls, v: float) -> float:
        return round(v, 2)


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = Field(None, max_length=5000)
    price: Optional[float] = Field(None, gt=0)
    stock: Optional[int] = Field(None, ge=0)
    category: Optional[str] = Field(None, max_length=100)
    status: Optional[str] = None


class ProductResponse(BaseModel):
    id: str
    sku: str
    name: str
    description: str
    price: float
    stock: int
    category: str
    status: str
    available: bool
    tenant_id: str
    created_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm_model(cls, p) -> "ProductResponse":
        return cls(
            id=p.id, sku=p.sku, name=p.name, description=p.description,
            price=p.price, stock=p.stock, category=p.category,
            status=p.status.value, available=p.is_available,
            tenant_id=p.tenant_id, created_at=p.created_at,
        )


# ── Order ─────────────────────────────────────────────────────────────────────

class OrderItemRequest(BaseModel):
    product_id: str
    quantity: int = Field(gt=0)


class OrderCreate(BaseModel):
    items: List[OrderItemRequest] = Field(min_length=1)
    notes: Optional[str] = Field(None, max_length=1000)


class OrderItemResponse(BaseModel):
    product_id: str
    quantity: int
    unit_price: float
    subtotal: float

    model_config = {"from_attributes": True}


class OrderResponse(BaseModel):
    id: str
    user_id: str
    status: str
    total: float
    item_count: int
    tenant_id: str
    created_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_orm_model(cls, o) -> "OrderResponse":
        return cls(
            id=o.id, user_id=o.user_id, status=o.status.value,
            total=o.total, item_count=len(o.items),
            tenant_id=o.tenant_id, created_at=o.created_at,
        )


class OrderTransition(BaseModel):
    status: str


# ── Analytics ────────────────────────────────────────────────────────────────

class DashboardResponse(BaseModel):
    total_products: int
    total_orders: int
    total_users: int
    total_revenue: float


# ── Health ────────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str
    database: bool
    timestamp: datetime
