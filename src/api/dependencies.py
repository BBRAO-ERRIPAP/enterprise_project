"""
dependencies.py — FastAPI Dependency Injection
==============================================
Reusable dependencies injected into endpoint functions:

  get_db          — database session (unit of work)
  get_cache       — shared cache manager
  get_current_user — decoded JWT → User object
  require_role    — RBAC permission gate
  get_tenant_id   — tenant from request state
"""

from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from src.cache.cache import CacheManager, get_cache
from src.core.exceptions import AuthenticationError, AuthorisationError
from src.core.security import Permission, Role, decode_token, role_has_permission
from src.database.database import get_db
from src.models.models import User
from src.monitoring.logger import get_logger, set_request_context
from src.services.services import AuthService

logger = get_logger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


def get_tenant_id(request: Request) -> str:
    """Return tenant_id from request state (set by TenantMiddleware)."""
    return getattr(request.state, "tenant_id", "default")


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
    cache: CacheManager = Depends(get_cache),
) -> User:
    """
    Decode Bearer JWT and return the corresponding User.

    Raises HTTP 401 if token is missing, expired, or invalid.
    """
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_token(credentials.credentials)
        user_id = payload.get("sub")
        tenant_id = payload.get("tenant_id", "default")
    except AuthenticationError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    # Update log context with authenticated user
    set_request_context(
        request_id=getattr(request.state, "request_id", "-"),
        tenant_id=tenant_id,
        user_id=user_id,
    )
    return user


def require_role(*roles: Role):
    """
    Dependency factory: enforce that the current user has one of the given roles.

    Usage::

        @router.delete("/{id}")
        async def delete(user=Depends(require_role(Role.ADMIN, Role.SUPER_ADMIN))):
            ...
    """
    async def checker(current_user: User = Depends(get_current_user)) -> User:
        if Role(current_user.role.value) not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role.value}' is not authorised for this action",
            )
        return current_user
    return checker


def require_permission(permission: Permission):
    """
    Dependency factory: enforce a specific permission.

    Usage::

        @router.post("/")
        async def create(user=Depends(require_permission(Permission.PRODUCT_WRITE))):
            ...
    """
    async def checker(current_user: User = Depends(get_current_user)) -> User:
        if not role_has_permission(Role(current_user.role.value), permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission '{permission.value}' required",
            )
        return current_user
    return checker
