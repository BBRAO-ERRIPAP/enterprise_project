"""
services.py — Business Logic Layer
=====================================
Four service classes, each with a single responsibility:

  AuthService     — registration, login, token management
  ProductService  — product CRUD with cache-aside
  OrderService    — order lifecycle + state machine
  AnalyticsService — aggregated metrics for the dashboard

Services receive repositories/DB sessions via constructor injection.
They never import FastAPI or HTTP concerns.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from src.cache.cache import CacheManager
from src.core.exceptions import (
    AuthenticationError,
    ConflictError,
    InsufficientStockError,
    NotFoundError,
    OrderStateError,
    ValidationError,
)
from src.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from src.models.models import (
    Order,
    OrderItem,
    OrderStatus,
    Product,
    ProductStatus,
    Tenant,
    User,
    UserRole,
)
from src.monitoring.logger import TimedOperation, get_logger
from src.monitoring.metrics import MetricsRegistry, timed

logger = get_logger(__name__)
metrics = MetricsRegistry.instance()

# Cache key prefixes
_PFX_PRODUCT = "product:"
_PFX_PRODUCTS = "products:"
_PFX_USER = "user:"
_PFX_ORDER = "order:"


# ===========================================================================
# Auth Service
# ===========================================================================

class AuthService:
    """Handles registration, authentication, and token lifecycle."""

    def __init__(self, db: Session, cache: CacheManager) -> None:
        self._db = db
        self._cache = cache

    def register(
        self,
        email: str,
        password: str,
        full_name: str,
        tenant_id: str,
        role: UserRole = UserRole.USER,
    ) -> User:
        """
        Register a new user.

        Raises:
            ConflictError: if the email is already registered in this tenant.
            ValidationError: if password is too short.
        """
        if len(password) < 8:
            raise ValidationError("Password must be at least 8 characters", "password")

        existing = (
            self._db.query(User)
            .filter(User.email == email, User.tenant_id == tenant_id)
            .first()
        )
        if existing:
            raise ConflictError(f"Email '{email}' is already registered")

        user = User(
            email=email,
            hashed_password=hash_password(password),
            full_name=full_name,
            tenant_id=tenant_id,
            role=role,
        )
        self._db.add(user)
        self._db.flush()
        metrics.counter("auth.registrations").inc()
        logger.info("user_registered", extra={"user_id": user.id, "tenant_id": tenant_id})
        return user

    def login(self, email: str, password: str, tenant_id: str) -> Tuple[str, str]:
        """
        Authenticate user and return (access_token, refresh_token).

        Raises:
            AuthenticationError: on invalid credentials or inactive account.
        """
        user = (
            self._db.query(User)
            .filter(User.email == email, User.tenant_id == tenant_id)
            .first()
        )
        if not user or not verify_password(password, user.hashed_password):
            metrics.counter("auth.failed_logins").inc()
            raise AuthenticationError("Invalid email or password")

        if not user.is_active:
            raise AuthenticationError("Account is deactivated")

        user.last_login = datetime.utcnow()
        self._db.flush()

        access = create_access_token(user.id, user.role.value, tenant_id)
        refresh = create_refresh_token(user.id, tenant_id)

        metrics.counter("auth.successful_logins").inc()
        logger.info("user_login", extra={"user_id": user.id, "tenant_id": tenant_id})
        return access, refresh

    def get_current_user(self, token: str) -> User:
        """Decode token and return the corresponding User."""
        payload = decode_token(token)
        user_id = payload.get("sub")
        user = self._db.get(User, user_id)
        if not user or not user.is_active:
            raise AuthenticationError("User not found or inactive")
        return user


# ===========================================================================
# Product Service
# ===========================================================================

class ProductService:
    """Product CRUD with cache-aside reads and tenant isolation."""

    def __init__(self, db: Session, cache: CacheManager) -> None:
        self._db = db
        self._cache = cache

    # ------------------------------------------------------------------

    def get(self, product_id: str, tenant_id: str) -> Product:
        p = (
            self._db.query(Product)
            .filter(Product.id == product_id, Product.tenant_id == tenant_id)
            .first()
        )
        if not p:
            raise NotFoundError("Product", product_id)
        return p

    def list(
        self,
        tenant_id: str,
        category: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[Product], int]:
        key = f"{_PFX_PRODUCTS}{tenant_id}:{category}:{status}:{page}:{page_size}"
        cached = self._cache.get(key)
        if cached:
            return cached

        q = self._db.query(Product).filter(Product.tenant_id == tenant_id)
        if category:
            q = q.filter(Product.category == category)
        if status:
            q = q.filter(Product.status == status)

        total = q.count()
        products = q.offset((page - 1) * page_size).limit(page_size).all()
        result = (products, total)
        self._cache.set(key, result, ttl=60)
        return result

    def create(self, tenant_id: str, **data) -> Product:
        product = Product(tenant_id=tenant_id, **data)
        self._db.add(product)
        self._db.flush()
        self._cache.invalidate_prefix(f"{_PFX_PRODUCTS}{tenant_id}:")
        metrics.counter("product.created").inc()
        logger.info("product_created", extra={"product_id": product.id, "tenant_id": tenant_id})
        return product

    def update(self, product_id: str, tenant_id: str, **data) -> Product:
        product = self.get(product_id, tenant_id)
        for k, v in data.items():
            if hasattr(product, k):
                setattr(product, k, v)
        self._db.flush()
        self._cache.invalidate(f"{_PFX_PRODUCT}{tenant_id}:{product_id}")
        self._cache.invalidate_prefix(f"{_PFX_PRODUCTS}{tenant_id}:")
        return product

    def delete(self, product_id: str, tenant_id: str) -> None:
        product = self.get(product_id, tenant_id)
        product.status = ProductStatus.DISCONTINUED
        self._db.flush()
        self._cache.invalidate(f"{_PFX_PRODUCT}{tenant_id}:{product_id}")


# ===========================================================================
# Order Service
# ===========================================================================

class OrderService:
    """Order placement, retrieval, and state-machine transitions."""

    def __init__(self, db: Session, cache: CacheManager) -> None:
        self._db = db
        self._cache = cache

    def place_order(
        self,
        user_id: str,
        tenant_id: str,
        items: List[Dict],
        notes: Optional[str] = None,
    ) -> Order:
        """
        Place a new order after validating product availability.

        Args:
            user_id:   Authenticated user ID.
            tenant_id: Tenant scope.
            items:     List of {"product_id": ..., "quantity": ...}.
            notes:     Optional order notes.

        Raises:
            NotFoundError: product not found.
            InsufficientStockError: requested qty exceeds stock.
        """
        order = Order(user_id=user_id, tenant_id=tenant_id, notes=notes)
        self._db.add(order)
        self._db.flush()

        total = 0.0
        for item_data in items:
            pid = item_data["product_id"]
            qty = int(item_data.get("quantity", 1))

            product = (
                self._db.query(Product)
                .filter(Product.id == pid, Product.tenant_id == tenant_id)
                .with_for_update()   # pessimistic lock prevents overselling
                .first()
            )
            if not product:
                raise NotFoundError("Product", pid)
            if product.stock < qty:
                raise InsufficientStockError(pid, qty, product.stock)

            product.stock -= qty
            if product.stock == 0:
                product.status = ProductStatus.OUT_OF_STOCK

            item = OrderItem(
                order_id=order.id,
                product_id=pid,
                quantity=qty,
                unit_price=product.price,
            )
            self._db.add(item)
            total += product.price * qty

        order.total = round(total, 2)
        self._db.flush()

        metrics.counter("order.placed").inc()
        metrics.histogram("order.total").observe(total)
        logger.info("order_placed", extra={
            "order_id": order.id, "user_id": user_id,
            "tenant_id": tenant_id, "total": total,
        })
        return order

    def get(self, order_id: str, tenant_id: str) -> Order:
        order = (
            self._db.query(Order)
            .filter(Order.id == order_id, Order.tenant_id == tenant_id)
            .first()
        )
        if not order:
            raise NotFoundError("Order", order_id)
        return order

    def transition(self, order_id: str, tenant_id: str, new_status: str) -> Order:
        """
        Advance order through the state machine.

        Raises:
            OrderStateError: if the transition is not allowed.
        """
        order = self.get(order_id, tenant_id)
        target = OrderStatus(new_status)
        if not order.can_transition_to(target):
            raise OrderStateError(order.status.value, new_status)
        order.status = target
        self._db.flush()
        logger.info("order_transition", extra={
            "order_id": order_id, "new_status": new_status,
        })
        return order

    def list_for_user(self, user_id: str, tenant_id: str, page: int = 1, page_size: int = 20):
        q = (
            self._db.query(Order)
            .filter(Order.user_id == user_id, Order.tenant_id == tenant_id)
            .order_by(Order.created_at.desc())
        )
        total = q.count()
        orders = q.offset((page - 1) * page_size).limit(page_size).all()
        return orders, total


# ===========================================================================
# Analytics Service
# ===========================================================================

class AnalyticsService:
    """Read-only aggregated metrics for dashboards."""

    def __init__(self, db: Session, cache: CacheManager) -> None:
        self._db = db
        self._cache = cache

    def dashboard(self, tenant_id: str) -> dict:
        key = f"analytics:dashboard:{tenant_id}"
        cached = self._cache.get(key)
        if cached:
            return cached

        total_products = (
            self._db.query(Product)
            .filter(Product.tenant_id == tenant_id)
            .count()
        )
        total_orders = (
            self._db.query(Order)
            .filter(Order.tenant_id == tenant_id)
            .count()
        )
        total_users = (
            self._db.query(User)
            .filter(User.tenant_id == tenant_id)
            .count()
        )
        revenue = (
            self._db.query(Order)
            .filter(
                Order.tenant_id == tenant_id,
                Order.status == OrderStatus.DELIVERED,
            )
            .all()
        )
        total_revenue = sum(o.total for o in revenue)

        result = {
            "total_products": total_products,
            "total_orders": total_orders,
            "total_users": total_users,
            "total_revenue": round(total_revenue, 2),
        }
        self._cache.set(key, result, ttl=120)
        return result
