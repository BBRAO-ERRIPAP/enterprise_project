"""
models.py — ORM & Domain Models
================================
SQLAlchemy models for all core entities.
Each model includes:
  - UUID primary key (decoupled from DB auto-increment)
  - Audit fields (created_at, updated_at)
  - tenant_id for multi-tenancy row-level isolation
  - to_dict() for serialisation
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum as PyEnum
from typing import List, Optional

from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey,
    Integer, String, Text, UniqueConstraint, Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.utcnow()


# ── Enumerations ─────────────────────────────────────────────────────────────

class UserRole(str, PyEnum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MANAGER = "manager"
    USER = "user"
    READONLY = "readonly"


class OrderStatus(str, PyEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    PROCESSING = "processing"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class ProductStatus(str, PyEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    OUT_OF_STOCK = "out_of_stock"
    DISCONTINUED = "discontinued"


# ── Tenant ────────────────────────────────────────────────────────────────────

class Tenant(Base):
    """
    Multi-tenant isolation unit.
    Every other entity references tenant_id for row-level security.
    """
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    plan: Mapped[str] = mapped_column(String(50), default="free")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    users: Mapped[List["User"]] = relationship("User", back_populates="tenant")
    products: Mapped[List["Product"]] = relationship("Product", back_populates="tenant")
    orders: Mapped[List["Order"]] = relationship("Order", back_populates="tenant")

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "slug": self.slug,
            "is_active": self.is_active, "plan": self.plan,
            "created_at": self.created_at.isoformat(),
        }


# ── User ──────────────────────────────────────────────────────────────────────

class User(Base):
    """
    Application user with RBAC role and tenant affiliation.
    Passwords are stored as bcrypt hashes — never plaintext.
    """
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", "tenant_id", name="uq_user_email_tenant"),
        Index("idx_user_tenant", "tenant_id"),
        Index("idx_user_email", "email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.USER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")
    orders: Mapped[List["Order"]] = relationship("Order", back_populates="user")

    def to_dict(self) -> dict:
        return {
            "id": self.id, "email": self.email, "full_name": self.full_name,
            "role": self.role.value, "is_active": self.is_active,
            "tenant_id": self.tenant_id, "created_at": self.created_at.isoformat(),
        }


# ── Product ───────────────────────────────────────────────────────────────────

class Product(Base):
    """
    Product entity with inventory tracking and multi-tenant isolation.
    Indexed on (tenant_id, category) for fast filtered queries.
    """
    __tablename__ = "products"
    __table_args__ = (
        Index("idx_product_tenant_category", "tenant_id", "category"),
        Index("idx_product_sku", "sku"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    sku: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float] = mapped_column(Float, nullable=False)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    stock: Mapped[int] = mapped_column(Integer, default=0)
    category: Mapped[str] = mapped_column(String(100), default="general")
    status: Mapped[ProductStatus] = mapped_column(Enum(ProductStatus), default=ProductStatus.ACTIVE)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="products")
    order_items: Mapped[List["OrderItem"]] = relationship("OrderItem", back_populates="product")

    @property
    def is_available(self) -> bool:
        return self.status == ProductStatus.ACTIVE and self.stock > 0

    @property
    def margin(self) -> float:
        return self.price - self.cost

    def to_dict(self) -> dict:
        return {
            "id": self.id, "sku": self.sku, "name": self.name,
            "description": self.description, "price": self.price,
            "stock": self.stock, "category": self.category,
            "status": self.status.value, "available": self.is_available,
            "tenant_id": self.tenant_id,
            "created_at": self.created_at.isoformat(),
        }


# ── Order ─────────────────────────────────────────────────────────────────────

class Order(Base):
    """
    Order aggregate with line items and status state machine.
    Valid transitions: PENDING → CONFIRMED → PROCESSING → SHIPPED → DELIVERED
                       Any state → CANCELLED (before SHIPPED)
    """
    __tablename__ = "orders"
    __table_args__ = (
        Index("idx_order_tenant_user", "tenant_id", "user_id"),
        Index("idx_order_status", "status"),
    )

    _VALID_TRANSITIONS = {
        OrderStatus.PENDING: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
        OrderStatus.CONFIRMED: {OrderStatus.PROCESSING, OrderStatus.CANCELLED},
        OrderStatus.PROCESSING: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
        OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
        OrderStatus.DELIVERED: {OrderStatus.REFUNDED},
        OrderStatus.CANCELLED: set(),
        OrderStatus.REFUNDED: set(),
    }

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    status: Mapped[OrderStatus] = mapped_column(Enum(OrderStatus), default=OrderStatus.PENDING)
    total: Mapped[float] = mapped_column(Float, default=0.0)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="orders")
    user: Mapped["User"] = relationship("User", back_populates="orders")
    items: Mapped[List["OrderItem"]] = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )

    def can_transition_to(self, new_status: OrderStatus) -> bool:
        return new_status in self._VALID_TRANSITIONS.get(self.status, set())

    def to_dict(self) -> dict:
        return {
            "id": self.id, "user_id": self.user_id, "status": self.status.value,
            "total": round(self.total, 2), "item_count": len(self.items),
            "tenant_id": self.tenant_id, "created_at": self.created_at.isoformat(),
        }


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    order_id: Mapped[str] = mapped_column(String(36), ForeignKey("orders.id"), nullable=False)
    product_id: Mapped[str] = mapped_column(String(36), ForeignKey("products.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)

    order: Mapped["Order"] = relationship("Order", back_populates="items")
    product: Mapped["Product"] = relationship("Product", back_populates="order_items")

    @property
    def subtotal(self) -> float:
        return self.unit_price * self.quantity
