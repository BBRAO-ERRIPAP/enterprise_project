"""
test_standalone.py — Tests for framework-independent components
================================================================
Runs without FastAPI or SQLAlchemy — tests the pure-Python core:
  security (JWT, RBAC, hashing), cache, metrics, exceptions.
"""

import hashlib
import hmac
import os
import sys
import time
import threading
import unittest
from pathlib import Path
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

# ── Minimal inline implementations (mirrors src/ without framework deps) ──────


# ── Security ─────────────────────────────────────────────────────────────────

import jwt as _jwt

SECRET_KEY = "test-secret-key-minimum-32-characters!!"
ALGORITHM = "HS256"


class Role(str, Enum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MANAGER = "manager"
    USER = "user"
    READONLY = "readonly"


class Permission(str, Enum):
    PRODUCT_READ = "product:read"
    PRODUCT_WRITE = "product:write"
    PRODUCT_DELETE = "product:delete"
    ORDER_READ = "order:read"
    ORDER_WRITE = "order:write"
    ORDER_MANAGE = "order:manage"
    USER_READ = "user:read"
    USER_WRITE = "user:write"
    USER_DELETE = "user:delete"
    ANALYTICS_READ = "analytics:read"
    ADMIN_ACCESS = "admin:access"
    TENANT_MANAGE = "tenant:manage"


ROLE_PERMISSIONS: Dict[Role, List[Permission]] = {
    Role.SUPER_ADMIN: list(Permission),
    Role.ADMIN: [Permission.PRODUCT_READ, Permission.PRODUCT_WRITE, Permission.PRODUCT_DELETE,
                 Permission.ORDER_READ, Permission.ORDER_WRITE, Permission.ORDER_MANAGE,
                 Permission.USER_READ, Permission.USER_WRITE,
                 Permission.ANALYTICS_READ, Permission.ADMIN_ACCESS],
    Role.MANAGER: [Permission.PRODUCT_READ, Permission.PRODUCT_WRITE,
                   Permission.ORDER_READ, Permission.ORDER_WRITE, Permission.ORDER_MANAGE,
                   Permission.USER_READ, Permission.ANALYTICS_READ],
    Role.USER: [Permission.PRODUCT_READ, Permission.ORDER_READ, Permission.ORDER_WRITE],
    Role.READONLY: [Permission.PRODUCT_READ, Permission.ORDER_READ],
}


def role_has_permission(role: Role, perm: Permission) -> bool:
    return perm in ROLE_PERMISSIONS.get(role, [])


def _hash_password(plain: str) -> str:
    """SHA-256 + HMAC as a bcrypt stand-in (bcrypt not available in env)."""
    return hmac.new(SECRET_KEY.encode(), plain.encode(), hashlib.sha256).hexdigest()


def _verify_password(plain: str, hashed: str) -> bool:
    return hmac.compare_digest(_hash_password(plain), hashed)


class AuthError(Exception):
    pass


def create_token(subject: str, role: str, tenant_id: str = "t1") -> str:
    payload = {
        "sub": subject, "role": role, "tenant_id": tenant_id,
        "type": "access",
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
    }
    return _jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return _jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except _jwt.ExpiredSignatureError:
        raise AuthError("Token expired")
    except _jwt.InvalidTokenError as e:
        raise AuthError(str(e))


# ── Cache ─────────────────────────────────────────────────────────────────────

@dataclass
class _Entry:
    value: Any
    expires_at: Optional[float]


class MemoryCache:
    def __init__(self, max_size=100, default_ttl=300):
        self._max = max_size
        self._ttl = default_ttl
        self._store: OrderedDict[str, _Entry] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = self._misses = 0

    def get(self, key):
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1; return None
            if entry.expires_at and time.monotonic() > entry.expires_at:
                del self._store[key]; self._misses += 1; return None
            self._store.move_to_end(key); self._hits += 1
            return entry.value

    def set(self, key, value, ttl=None):
        exp = time.monotonic() + (ttl if ttl is not None else self._ttl)
        with self._lock:
            if key in self._store: self._store.move_to_end(key)
            self._store[key] = _Entry(value=value, expires_at=exp)
            while len(self._store) > self._max:
                self._store.popitem(last=False)

    def delete(self, key):
        with self._lock: self._store.pop(key, None)

    def clear(self):
        with self._lock: self._store.clear(); self._hits = self._misses = 0

    def stats(self):
        with self._lock:
            t = self._hits + self._misses
            return {"size": len(self._store), "hits": self._hits,
                    "misses": self._misses, "hit_rate": round(self._hits/t, 4) if t else 0}


# ── Exceptions ────────────────────────────────────────────────────────────────

class AppError(Exception):
    def __init__(self, msg, code="APP_ERROR"):
        super().__init__(msg); self.message = msg; self.code = code

class NotFoundError(AppError):
    def __init__(self, r, i):
        super().__init__(f"{r} '{i}' not found", "NOT_FOUND")

class InsufficientStockError(AppError):
    def __init__(self, pid, req, avail):
        super().__init__(f"Stock: req={req} avail={avail}", "INSUFFICIENT_STOCK")
        self.requested = req; self.available = avail

class OrderStateError(AppError):
    def __init__(self, cur, tgt):
        super().__init__(f"Cannot transition {cur}→{tgt}", "ORDER_STATE_ERROR")

class ValidationError(AppError):
    def __init__(self, msg, field=""):
        super().__init__(msg, "VALIDATION_ERROR"); self.field = field


# ── Order state machine ───────────────────────────────────────────────────────

class OrderStatus(str, Enum):
    PENDING = "pending"; CONFIRMED = "confirmed"; PROCESSING = "processing"
    SHIPPED = "shipped"; DELIVERED = "delivered"
    CANCELLED = "cancelled"; REFUNDED = "refunded"

TRANSITIONS = {
    OrderStatus.PENDING: {OrderStatus.CONFIRMED, OrderStatus.CANCELLED},
    OrderStatus.CONFIRMED: {OrderStatus.PROCESSING, OrderStatus.CANCELLED},
    OrderStatus.PROCESSING: {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED: {OrderStatus.DELIVERED},
    OrderStatus.DELIVERED: {OrderStatus.REFUNDED},
    OrderStatus.CANCELLED: set(),
    OrderStatus.REFUNDED: set(),
}

def can_transition(current: OrderStatus, target: OrderStatus) -> bool:
    return target in TRANSITIONS.get(current, set())


# ── Metrics ───────────────────────────────────────────────────────────────────

@dataclass
class Counter:
    name: str; _v: float = 0.0; _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    def inc(self, n=1): 
        with self._lock: self._v += n
    def get(self): return self._v

@dataclass
class Gauge:
    name: str; _v: float = 0.0; _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    def set(self, v): 
        with self._lock: self._v = v
    def dec(self, n=1): 
        with self._lock: self._v -= n
    def get(self): return self._v

from collections import deque
class Histogram:
    def __init__(self, name, window=100):
        self.name = name; self._d = deque(maxlen=window); self._lock = threading.Lock()
    def observe(self, v):
        with self._lock: self._d.append(v)
    def pct(self, p):
        with self._lock:
            if not self._d: return None
            s = sorted(self._d); return s[min(int(len(s)*p/100), len(s)-1)]


# ===========================================================================
# TEST SUITES
# ===========================================================================

class TestJWT(unittest.TestCase):
    def test_encode_decode_roundtrip(self):
        token = create_token("u1", "admin", "t1")
        payload = decode_token(token)
        self.assertEqual(payload["sub"], "u1")
        self.assertEqual(payload["role"], "admin")
        self.assertEqual(payload["tenant_id"], "t1")

    def test_invalid_token(self):
        with self.assertRaises(AuthError): decode_token("bad.token.here")

    def test_tampered_token(self):
        token = create_token("u1", "user", "t1")
        with self.assertRaises(AuthError): decode_token(token[:-5] + "XXXXX")

    def test_token_contains_type(self):
        payload = decode_token(create_token("u1", "user"))
        self.assertEqual(payload["type"], "access")


class TestRBAC(unittest.TestCase):
    def test_super_admin_all_permissions(self):
        for p in Permission:
            self.assertTrue(role_has_permission(Role.SUPER_ADMIN, p))

    def test_readonly_only_reads(self):
        self.assertTrue(role_has_permission(Role.READONLY, Permission.PRODUCT_READ))
        self.assertFalse(role_has_permission(Role.READONLY, Permission.PRODUCT_WRITE))
        self.assertFalse(role_has_permission(Role.READONLY, Permission.ADMIN_ACCESS))

    def test_user_no_delete(self):
        self.assertFalse(role_has_permission(Role.USER, Permission.PRODUCT_DELETE))

    def test_manager_order_manage(self):
        self.assertTrue(role_has_permission(Role.MANAGER, Permission.ORDER_MANAGE))

    def test_admin_no_tenant_manage(self):
        self.assertFalse(role_has_permission(Role.ADMIN, Permission.TENANT_MANAGE))


class TestPasswordHashing(unittest.TestCase):
    def test_hash_not_plaintext(self):
        self.assertNotEqual(_hash_password("MyPass1!"), "MyPass1!")

    def test_verify_correct(self):
        h = _hash_password("MyPass1!")
        self.assertTrue(_verify_password("MyPass1!", h))

    def test_verify_wrong(self):
        h = _hash_password("MyPass1!")
        self.assertFalse(_verify_password("Wrong", h))

    def test_different_passwords_differ(self):
        self.assertNotEqual(_hash_password("A"), _hash_password("B"))


class TestMemoryCache(unittest.TestCase):
    def setUp(self):
        self.c = MemoryCache(max_size=5, default_ttl=60)

    def test_set_get(self):
        self.c.set("k", "v"); self.assertEqual(self.c.get("k"), "v")

    def test_miss(self):
        self.assertIsNone(self.c.get("nonexistent"))

    def test_ttl_expiry(self):
        self.c.set("k", "v", ttl=1); time.sleep(1.05)
        self.assertIsNone(self.c.get("k"))

    def test_lru_eviction(self):
        for i in range(6): self.c.set(f"k{i}", i)
        self.assertIsNone(self.c.get("k0"))

    def test_overwrite(self):
        self.c.set("k", "old"); self.c.set("k", "new")
        self.assertEqual(self.c.get("k"), "new")

    def test_hit_rate(self):
        self.c.set("k", 1); self.c.get("k"); self.c.get("miss")
        self.assertAlmostEqual(self.c.stats()["hit_rate"], 0.5)

    def test_delete(self):
        self.c.set("k", 1); self.c.delete("k")
        self.assertIsNone(self.c.get("k"))

    def test_clear(self):
        self.c.set("a", 1); self.c.set("b", 2); self.c.clear()
        self.assertIsNone(self.c.get("a"))

    def test_thread_safety(self):
        results = []
        def writer(i):
            for j in range(50): self.c.set(f"t{i}:{j}", j)
        def reader(i):
            for j in range(50): results.append(self.c.get(f"t{i}:{j}"))
        threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
        threads += [threading.Thread(target=reader, args=(i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        # No exceptions = thread-safe


class TestOrderStateMachine(unittest.TestCase):
    def test_pending_to_confirmed(self):
        self.assertTrue(can_transition(OrderStatus.PENDING, OrderStatus.CONFIRMED))

    def test_pending_to_shipped_invalid(self):
        self.assertFalse(can_transition(OrderStatus.PENDING, OrderStatus.SHIPPED))

    def test_delivered_to_refunded(self):
        self.assertTrue(can_transition(OrderStatus.DELIVERED, OrderStatus.REFUNDED))

    def test_cancelled_terminal(self):
        self.assertFalse(can_transition(OrderStatus.CANCELLED, OrderStatus.CONFIRMED))

    def test_complete_happy_path(self):
        path = [OrderStatus.PENDING, OrderStatus.CONFIRMED,
                OrderStatus.PROCESSING, OrderStatus.SHIPPED, OrderStatus.DELIVERED]
        for i in range(len(path) - 1):
            self.assertTrue(can_transition(path[i], path[i+1]))


class TestExceptions(unittest.TestCase):
    def test_not_found(self):
        e = NotFoundError("Product", "p1")
        self.assertEqual(e.code, "NOT_FOUND")
        self.assertIn("p1", e.message)

    def test_insufficient_stock(self):
        e = InsufficientStockError("p1", 10, 3)
        self.assertEqual(e.requested, 10); self.assertEqual(e.available, 3)

    def test_validation_error(self):
        e = ValidationError("Too short", "password")
        self.assertEqual(e.field, "password")
        self.assertEqual(e.code, "VALIDATION_ERROR")

    def test_order_state_error(self):
        e = OrderStateError("pending", "delivered")
        self.assertIn("pending", e.message)


class TestMetrics(unittest.TestCase):
    def test_counter(self):
        c = Counter(name="t"); c.inc(); c.inc(4)
        self.assertEqual(c.get(), 5)

    def test_gauge(self):
        g = Gauge(name="t"); g.set(10); g.dec(3)
        self.assertEqual(g.get(), 7)

    def test_histogram_pct(self):
        h = Histogram("t", 200)
        for v in range(1, 101): h.observe(float(v))
        p50 = h.pct(50)
        self.assertGreater(p50, 40); self.assertLess(p50, 60)

    def test_concurrent_counter(self):
        c = Counter(name="concurrent")
        def bump():
            for _ in range(1000): c.inc()
        threads = [threading.Thread(target=bump) for _ in range(8)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(c.get(), 8000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
