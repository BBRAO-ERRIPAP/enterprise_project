"""
exceptions.py — Domain Exception Hierarchy
==========================================
All application-specific exceptions inherit from AppError so callers
can catch the whole family with a single except clause when needed.

HTTP status mapping lives in the API layer (api/error_handlers.py),
not here — keeping domain exceptions free of HTTP concerns.
"""


class AppError(Exception):
    """Base class for all application exceptions."""
    def __init__(self, message: str, code: str = "APP_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


# ── Authentication / Authorisation ──────────────────────────────────────────

class AuthenticationError(AppError):
    """Raised when credentials are missing or invalid."""
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, "AUTH_ERROR")


class AuthorisationError(AppError):
    """Raised when a user lacks permission for an action."""
    def __init__(self, message: str = "Insufficient permissions") -> None:
        super().__init__(message, "AUTHZ_ERROR")


# ── Resource errors ─────────────────────────────────────────────────────────

class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""
    def __init__(self, resource: str, identifier: str) -> None:
        super().__init__(f"{resource} '{identifier}' not found", "NOT_FOUND")
        self.resource = resource
        self.identifier = identifier


class ConflictError(AppError):
    """Raised when a resource already exists (duplicate)."""
    def __init__(self, message: str) -> None:
        super().__init__(message, "CONFLICT")


# ── Validation ───────────────────────────────────────────────────────────────

class ValidationError(AppError):
    """Raised when input data fails domain validation."""
    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message, "VALIDATION_ERROR")
        self.field = field


# ── Business logic ───────────────────────────────────────────────────────────

class InsufficientStockError(AppError):
    """Raised when an order exceeds available product stock."""
    def __init__(self, product_id: str, requested: int, available: int) -> None:
        super().__init__(
            f"Insufficient stock for product {product_id}: "
            f"requested {requested}, available {available}",
            "INSUFFICIENT_STOCK",
        )
        self.product_id = product_id
        self.requested = requested
        self.available = available


class OrderStateError(AppError):
    """Raised when an order transition is not allowed."""
    def __init__(self, current: str, attempted: str) -> None:
        super().__init__(
            f"Cannot transition order from '{current}' to '{attempted}'",
            "ORDER_STATE_ERROR",
        )


# ── Infrastructure ────────────────────────────────────────────────────────────

class DatabaseError(AppError):
    """Raised when a database operation fails unexpectedly."""
    def __init__(self, message: str) -> None:
        super().__init__(message, "DB_ERROR")


class CacheError(AppError):
    """Raised when a cache operation fails (non-fatal by design)."""
    def __init__(self, message: str) -> None:
        super().__init__(message, "CACHE_ERROR")


class ExternalServiceError(AppError):
    """Raised when an external API or service is unavailable."""
    def __init__(self, service: str, message: str) -> None:
        super().__init__(f"External service '{service}' error: {message}", "EXTERNAL_ERROR")
        self.service = service


class RateLimitError(AppError):
    """Raised when a client exceeds the rate limit."""
    def __init__(self, retry_after: int = 60) -> None:
        super().__init__("Rate limit exceeded", "RATE_LIMIT")
        self.retry_after = retry_after


# ── Multi-tenancy ─────────────────────────────────────────────────────────────

class TenantError(AppError):
    """Raised for tenant isolation violations."""
    def __init__(self, message: str = "Tenant access violation") -> None:
        super().__init__(message, "TENANT_ERROR")
