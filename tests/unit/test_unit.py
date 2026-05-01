"""
test_unit.py — Unit Tests
===========================
Tests individual components in isolation using mocks.
No real DB, no network, no HTTP.
"""

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Set test env before importing settings-dependent modules
import os
os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["SECRET_KEY"] = "test-secret-key-minimum-32-chars!!"
os.environ["LOG_FORMAT"] = "text"

from src.cache.cache import CacheManager, MemoryCache, NullCache
from src.core.exceptions import (
    AuthenticationError,
    ConflictError,
    InsufficientStockError,
    NotFoundError,
    OrderStateError,
    ValidationError,
)
from src.core.security import (
    Role,
    Permission,
    create_access_token,
    decode_token,
    hash_password,
    role_has_permission,
    verify_password,
)
from src.models.models import Order, OrderStatus, Product, ProductStatus
from src.monitoring.metrics import Counter, Gauge, Histogram, MetricsRegistry


# ===========================================================================
# Security tests
# ===========================================================================

class TestPasswordHashing(unittest.TestCase):

    def test_hash_is_not_plaintext(self):
        h = hash_password("MyPass1!")
        self.assertNotEqual(h, "MyPass1!")

    def test_verify_correct_password(self):
        h = hash_password("MyPass1!")
        self.assertTrue(verify_password("MyPass1!", h))

    def test_verify_wrong_password(self):
        h = hash_password("MyPass1!")
        self.assertFalse(verify_password("WrongPass", h))


class TestJWT(unittest.TestCase):

    def test_encode_decode_roundtrip(self):
        token = create_access_token("user-123", "admin", "tenant-1")
        payload = decode_token(token)
        self.assertEqual(payload["sub"], "user-123")
        self.assertEqual(payload["role"], "admin")
        self.assertEqual(payload["tenant_id"], "tenant-1")

    def test_invalid_token_raises(self):
        with self.assertRaises(AuthenticationError):
            decode_token("not.a.valid.token")

    def test_tampered_token_raises(self):
        token = create_access_token("user-1", "user", "t1")
        tampered = token[:-5] + "XXXXX"
        with self.assertRaises(AuthenticationError):
            decode_token(tampered)


class TestRBAC(unittest.TestCase):

    def test_super_admin_has_all_permissions(self):
        for perm in Permission:
            self.assertTrue(role_has_permission(Role.SUPER_ADMIN, perm))

    def test_readonly_limited_permissions(self):
        self.assertTrue(role_has_permission(Role.READONLY, Permission.PRODUCT_READ))
        self.assertFalse(role_has_permission(Role.READONLY, Permission.PRODUCT_WRITE))
        self.assertFalse(role_has_permission(Role.READONLY, Permission.ADMIN_ACCESS))

    def test_user_cannot_delete_products(self):
        self.assertFalse(role_has_permission(Role.USER, Permission.PRODUCT_DELETE))

    def test_manager_can_manage_orders(self):
        self.assertTrue(role_has_permission(Role.MANAGER, Permission.ORDER_MANAGE))


# ===========================================================================
# Cache tests
# ===========================================================================

class TestMemoryCache(unittest.TestCase):

    def setUp(self):
        self.cache = MemoryCache(max_size=5, default_ttl=60)

    def test_set_and_get(self):
        self.cache.set("k1", "hello")
        self.assertEqual(self.cache.get("k1"), "hello")

    def test_miss_returns_none(self):
        self.assertIsNone(self.cache.get("nonexistent"))

    def test_ttl_expiry(self):
        self.cache.set("k2", "value", ttl=1)
        time.sleep(1.05)
        self.assertIsNone(self.cache.get("k2"))

    def test_lru_eviction(self):
        for i in range(6):
            self.cache.set(f"key{i}", i)
        self.assertIsNone(self.cache.get("key0"))

    def test_hit_rate(self):
        self.cache.set("x", 1)
        self.cache.get("x")
        self.cache.get("miss")
        stats = self.cache.stats()
        self.assertAlmostEqual(stats["hit_rate"], 0.5)

    def test_overwrite(self):
        self.cache.set("k", "old")
        self.cache.set("k", "new")
        self.assertEqual(self.cache.get("k"), "new")


class TestCacheManager(unittest.TestCase):

    def setUp(self):
        self.manager = CacheManager(MemoryCache(max_size=100, default_ttl=60))

    def test_invalidate_prefix(self):
        self.manager.set("pfx:a", 1)
        self.manager.set("pfx:b", 2)
        self.manager.set("other:c", 3)
        self.manager.invalidate_prefix("pfx:")
        self.assertIsNone(self.manager.get("pfx:a"))
        self.assertIsNone(self.manager.get("pfx:b"))
        self.assertIsNotNone(self.manager.get("other:c"))


# ===========================================================================
# Domain model tests
# ===========================================================================

class TestProductModel(unittest.TestCase):

    def _product(self, stock=10, price=9.99, status=ProductStatus.ACTIVE):
        p = Product()
        p.id = "prod-1"
        p.stock = stock
        p.price = price
        p.status = status
        p.tenant_id = "t1"
        return p

    def test_available_with_stock(self):
        self.assertTrue(self._product(stock=5).is_available)

    def test_not_available_no_stock(self):
        self.assertFalse(self._product(stock=0).is_available)

    def test_not_available_inactive(self):
        self.assertFalse(self._product(status=ProductStatus.INACTIVE).is_available)

    def test_margin(self):
        p = self._product()
        p.cost = 4.99
        self.assertAlmostEqual(p.margin, 5.0)


class TestOrderStateMachine(unittest.TestCase):

    def _order(self, status: OrderStatus) -> Order:
        o = Order()
        o.status = status
        o.items = []
        return o

    def test_pending_to_confirmed(self):
        self.assertTrue(self._order(OrderStatus.PENDING).can_transition_to(OrderStatus.CONFIRMED))

    def test_pending_to_shipped_invalid(self):
        self.assertFalse(self._order(OrderStatus.PENDING).can_transition_to(OrderStatus.SHIPPED))

    def test_delivered_to_refunded(self):
        self.assertTrue(self._order(OrderStatus.DELIVERED).can_transition_to(OrderStatus.REFUNDED))

    def test_cancelled_is_terminal(self):
        self.assertFalse(self._order(OrderStatus.CANCELLED).can_transition_to(OrderStatus.CONFIRMED))


# ===========================================================================
# Exception hierarchy tests
# ===========================================================================

class TestExceptions(unittest.TestCase):

    def test_not_found_error(self):
        exc = NotFoundError("Product", "prod-1")
        self.assertEqual(exc.code, "NOT_FOUND")
        self.assertIn("prod-1", exc.message)

    def test_insufficient_stock(self):
        exc = InsufficientStockError("p1", 10, 3)
        self.assertEqual(exc.code, "INSUFFICIENT_STOCK")
        self.assertIn("10", exc.message)
        self.assertIn("3", exc.message)

    def test_order_state_error(self):
        exc = OrderStateError("pending", "delivered")
        self.assertIn("pending", exc.message)

    def test_validation_error(self):
        exc = ValidationError("Too short", "password")
        self.assertEqual(exc.field, "password")
        self.assertEqual(exc.code, "VALIDATION_ERROR")


# ===========================================================================
# Metrics tests
# ===========================================================================

class TestMetrics(unittest.TestCase):

    def test_counter(self):
        c = Counter(name="test")
        c.inc()
        c.inc(4)
        self.assertEqual(c.get(), 5)

    def test_gauge(self):
        g = Gauge(name="test")
        g.set(10)
        g.dec(3)
        self.assertEqual(g.get(), 7)

    def test_histogram_percentile(self):
        h = Histogram(name="test", window=200)
        for v in range(1, 101):
            h.observe(float(v))
        self.assertGreater(h._pct(50), 40)
        self.assertLess(h._pct(50), 60)
        self.assertGreater(h._pct(99), 90)

    def test_registry_singleton(self):
        r1 = MetricsRegistry.instance()
        r2 = MetricsRegistry.instance()
        self.assertIs(r1, r2)


# ===========================================================================
# Pydantic schema validation tests
# ===========================================================================

class TestSchemas(unittest.TestCase):

    def test_register_password_too_short(self):
        from pydantic import ValidationError as PydanticValidationError
        from src.api.schemas import RegisterRequest
        with self.assertRaises(PydanticValidationError):
            RegisterRequest(email="a@b.com", password="Short1", full_name="Test")

    def test_register_no_uppercase(self):
        from pydantic import ValidationError as PydanticValidationError
        from src.api.schemas import RegisterRequest
        with self.assertRaises(PydanticValidationError):
            RegisterRequest(email="a@b.com", password="lowercase1", full_name="Test")

    def test_product_price_must_be_positive(self):
        from pydantic import ValidationError as PydanticValidationError
        from src.api.schemas import ProductCreate
        with self.assertRaises(PydanticValidationError):
            ProductCreate(sku="S1", name="Test", price=-1.0)

    def test_order_requires_items(self):
        from pydantic import ValidationError as PydanticValidationError
        from src.api.schemas import OrderCreate
        with self.assertRaises(PydanticValidationError):
            OrderCreate(items=[])


if __name__ == "__main__":
    unittest.main(verbosity=2)
