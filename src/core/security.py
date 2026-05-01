"""
security.py — Authentication & Authorisation
=============================================
Provides:
  - Password hashing with bcrypt
  - JWT creation / verification (access + refresh tokens)
  - Role-based access control (RBAC) via FastAPI dependency
  - Permission decorator for fine-grained endpoint protection
"""

from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

import bcrypt
import jwt

from src.core.config import settings
from src.core.exceptions import AuthenticationError, AuthorisationError
from src.monitoring.logger import get_logger

logger = get_logger(__name__)

# ── Password hashing ────────────────────────────────────────────────────────
# Uses bcrypt directly (bypassing passlib) to avoid the passlib 1.7.4 /
# bcrypt 4.x incompatibility where passlib's wrap-bug detector sends a
# 73-byte probe that bcrypt 4.x correctly rejects with ValueError.


def hash_password(plain: str) -> str:
    """Return a bcrypt hash of *plain*."""
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """Return True if *plain* matches *hashed*."""
    return bcrypt.checkpw(plain.encode(), hashed.encode())


# ── RBAC roles and permissions ──────────────────────────────────────────────

class Role(str, Enum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MANAGER = "manager"
    USER = "user"
    READONLY = "readonly"


class Permission(str, Enum):
    # Product permissions
    PRODUCT_READ = "product:read"
    PRODUCT_WRITE = "product:write"
    PRODUCT_DELETE = "product:delete"
    # Order permissions
    ORDER_READ = "order:read"
    ORDER_WRITE = "order:write"
    ORDER_MANAGE = "order:manage"
    # User management
    USER_READ = "user:read"
    USER_WRITE = "user:write"
    USER_DELETE = "user:delete"
    # Analytics
    ANALYTICS_READ = "analytics:read"
    # Admin
    ADMIN_ACCESS = "admin:access"
    TENANT_MANAGE = "tenant:manage"


# Role → set of permissions mapping
ROLE_PERMISSIONS: Dict[Role, List[Permission]] = {
    Role.SUPER_ADMIN: list(Permission),   # all permissions
    Role.ADMIN: [
        Permission.PRODUCT_READ, Permission.PRODUCT_WRITE, Permission.PRODUCT_DELETE,
        Permission.ORDER_READ, Permission.ORDER_WRITE, Permission.ORDER_MANAGE,
        Permission.USER_READ, Permission.USER_WRITE,
        Permission.ANALYTICS_READ, Permission.ADMIN_ACCESS,
    ],
    Role.MANAGER: [
        Permission.PRODUCT_READ, Permission.PRODUCT_WRITE,
        Permission.ORDER_READ, Permission.ORDER_WRITE, Permission.ORDER_MANAGE,
        Permission.USER_READ, Permission.ANALYTICS_READ,
    ],
    Role.USER: [
        Permission.PRODUCT_READ,
        Permission.ORDER_READ, Permission.ORDER_WRITE,
    ],
    Role.READONLY: [
        Permission.PRODUCT_READ, Permission.ORDER_READ,
    ],
}


def role_has_permission(role: Role, permission: Permission) -> bool:
    """Return True if *role* grants *permission*."""
    return permission in ROLE_PERMISSIONS.get(role, [])


# ── JWT tokens ───────────────────────────────────────────────────────────────

TokenPayload = Dict[str, Any]


def create_access_token(
    subject: str,
    role: str,
    tenant_id: str = "default",
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Create a signed JWT access token.

    Args:
        subject:   User ID (sub claim).
        role:      User role string.
        tenant_id: Tenant identifier for multi-tenancy.
        extra:     Additional claims merged into the payload.

    Returns:
        Encoded JWT string.
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: TokenPayload = {
        "sub": subject,
        "role": role,
        "tenant_id": tenant_id,
        "type": "access",
        "iat": now,
        "exp": expire,
        **(extra or {}),
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    logger.debug("access_token_created", extra={"sub": subject, "role": role})
    return token


def create_refresh_token(subject: str, tenant_id: str = "default") -> str:
    """Create a longer-lived refresh token."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    payload: TokenPayload = {
        "sub": subject,
        "tenant_id": tenant_id,
        "type": "refresh",
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_token(token: str) -> TokenPayload:
    """
    Decode and verify a JWT token.

    Raises:
        AuthenticationError: If the token is invalid or expired.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise AuthenticationError("Token has expired")
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError(f"Invalid token: {exc}")


# ── Input sanitisation ────────────────────────────────────────────────────────

def sanitise_string(value: str, max_length: int = 255) -> str:
    """
    Strip dangerous characters and enforce length limit.
    Does NOT replace a proper HTML-escaping library for output,
    but prevents the most common injection vectors on input.
    """
    # Remove null bytes and control characters
    cleaned = "".join(c for c in value if ord(c) >= 32 or c in "\t\n\r")
    return cleaned[:max_length].strip()


def constant_time_compare(val1: str, val2: str) -> bool:
    """Compare two strings in constant time to prevent timing attacks."""
    return hmac.compare_digest(val1.encode(), val2.encode())
