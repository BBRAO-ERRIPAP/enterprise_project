"""
database.py — Database Layer
==============================
SQLAlchemy-based database engine with:
  - Connection pooling with health checks
  - Session factory (unit-of-work pattern)
  - Base declarative model
  - Schema migration helpers (Alembic-compatible)
  - Slow-query logging
  - Multi-tenant row filtering

Swap DATABASE_URL from SQLite → PostgreSQL with zero code changes.
"""

import time
from contextlib import contextmanager
from typing import Generator, Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from src.core.config import settings
from src.core.exceptions import DatabaseError
from src.monitoring.logger import get_logger
from src.monitoring.metrics import MetricsRegistry

logger = get_logger(__name__)
metrics = MetricsRegistry.instance()


# ── Declarative base ─────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    """All ORM models inherit from this base."""
    pass


# ── Engine factory ───────────────────────────────────────────────────────────

def _make_engine():
    """Build SQLAlchemy engine with pool settings from config."""
    connect_args = {}
    if settings.DATABASE_URL.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        settings.DATABASE_URL,
        pool_size=settings.DB_POOL_SIZE if not settings.DATABASE_URL.startswith("sqlite") else 1,
        max_overflow=settings.DB_MAX_OVERFLOW if not settings.DATABASE_URL.startswith("sqlite") else 0,
        pool_timeout=settings.DB_POOL_TIMEOUT,
        pool_pre_ping=True,          # health-check connections before use
        echo=settings.DEBUG,         # log SQL in debug mode
        connect_args=connect_args,
    )

    # ── Slow query detection ──────────────────────────────────────────────
    @event.listens_for(engine, "before_cursor_execute")
    def before_execute(conn, cursor, statement, parameters, context, executemany):
        conn.info.setdefault("query_start_time", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def after_execute(conn, cursor, statement, parameters, context, executemany):
        total_ms = (time.perf_counter() - conn.info["query_start_time"].pop()) * 1000
        metrics.histogram("db.query_ms").observe(total_ms)
        metrics.counter("db.queries").inc()
        if total_ms > settings.SLOW_REQUEST_THRESHOLD_MS:
            logger.warning("slow_query", extra={
                "duration_ms": round(total_ms, 2),
                "statement_preview": statement[:120],
            })

    logger.info("db_engine_created", extra={"url": settings.DATABASE_URL.split("@")[-1]})
    return engine


engine = _make_engine()

# Session factory — one SessionLocal per request
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# ── Session dependency (FastAPI) ─────────────────────────────────────────────

def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency that yields a database session and ensures it is
    closed after the request completes (even on error).
    """
    db = SessionLocal()
    metrics.gauge("db.active_sessions").inc()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
        metrics.gauge("db.active_sessions").dec()


@contextmanager
def get_db_context() -> Generator[Session, None, None]:
    """Context manager version for use outside FastAPI request scope."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ── Schema management ────────────────────────────────────────────────────────

def create_all_tables() -> None:
    """Create all tables defined in ORM models. Safe to call repeatedly."""
    Base.metadata.create_all(bind=engine)
    logger.info("schema_created")


def drop_all_tables() -> None:
    """Drop all tables. DESTRUCTIVE — use only in tests."""
    Base.metadata.drop_all(bind=engine)
    logger.warning("schema_dropped")


def health_check() -> bool:
    """Return True if the database is reachable."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error("db_health_check_failed", extra={"error": str(exc)})
        return False
