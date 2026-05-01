<div align="center">

# 🏢 Enterprise Platform API

### *Production-Grade Scalable Backend · FastAPI · SQLAlchemy · JWT · Multi-Tenant*

> 🚀 Enterprise-level backend system demonstrating real-world scalable architecture and production-ready practices.

[![Python](https://img.shields.io/badge/Python-3.12-blue?style=flat-square&logo=python)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com)
[![Tests](https://img.shields.io/badge/Tests-92%20passing-brightgreen?style=flat-square&logo=pytest)](tests/)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

> A fully structured enterprise REST API with authentication, RBAC, multi-tenancy, caching, rate limiting, structured logging, and complete test coverage — built to production standards.

</div>

---

## ⚡ Quick Access

> Start the server with `uvicorn src.app:app --reload`, then open:

| URL | Description |
|---|---|
| http://127.0.0.1:8000/ | Root — API status + links |
| http://127.0.0.1:8000/docs | Swagger UI (interactive docs) |
| http://127.0.0.1:8000/redoc | ReDoc (clean reference docs) |
| http://127.0.0.1:8000/health | Health check + DB status |
| http://127.0.0.1:8000/metrics | Live metrics (admin token required) |

---

## 📋 Table of Contents

1. [Project Overview](#-project-overview)
2. [Architecture](#-architecture)
3. [Key Features](#-key-features)
4. [Project Structure](#-project-structure)
5. [Quick Start](#-quick-start)
6. [Running the API](#-running-the-api)
7. [Running the Tests](#-running-the-tests)
8. [API Reference](#-api-reference)
9. [API Preview](#-api-preview)
10. [Configuration](#-configuration)
11. [Security Design](#-security-design)
12. [Logging & Observability](#-logging--observability)
13. [Challenges & Learnings](#-challenges--learnings)
14. [Future Improvements](#-future-improvements)
15. [Author](#-author)

---

## 🎯 Project Overview

### Problem

Building a scalable backend from scratch involves solving many problems simultaneously: secure authentication, role-based access control, multi-tenant data isolation, API versioning, caching, rate limiting, structured logging, and test coverage — all while maintaining clean, maintainable code.

Most tutorials solve one or two of these in isolation. This project solves all of them together in a coherent, layered architecture.

### Solution

**Enterprise Platform API** is a fully production-ready FastAPI backend that demonstrates real-world backend engineering practices:

| Concern | Implementation |
|---|---|
| Authentication | JWT access + refresh tokens |
| Authorisation | Role-based access control (RBAC) with 5 roles |
| Multi-tenancy | Request-scoped tenant isolation via middleware |
| Caching | In-process cache-aside pattern with TTL |
| Rate limiting | Sliding-window per-IP rate limiter |
| Validation | Pydantic v2 schemas with field-level rules |
| Observability | Structured JSON logging + metrics registry |
| Testing | 92 tests — unit, integration, and performance |

---

## 🏗️ Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                        HTTP Clients                          │
│           Browser · Mobile · 3rd-party integrations          │
└─────────────────────────┬────────────────────────────────────┘
                          │
┌─────────────────────────▼────────────────────────────────────┐
│                    Middleware Stack                           │
│  SecurityHeaders → RateLimit → Tenant → RequestContext       │
└─────────────────────────┬────────────────────────────────────┘
                          │
┌─────────────────────────▼────────────────────────────────────┐
│                    API Layer (routers.py)                     │
│        /api/v1/auth  /products  /orders  /analytics          │
│          Pydantic validation · Dependency injection          │
└───────┬──────────────────────────────────────┬───────────────┘
        │                                      │
┌───────▼───────┐                    ┌─────────▼──────────────┐
│ Security Layer│                    │    Service Layer        │
│  JWT · RBAC   │                    │ AuthService             │
│  Permissions  │                    │ ProductService          │
└───────────────┘                    │ OrderService            │
                                     │ AnalyticsService        │
                                     └─────────┬──────────────┘
                                               │
                         ┌─────────────────────┼──────────────┐
                         │                     │              │
                ┌────────▼──────┐   ┌──────────▼───┐  ┌──────▼──────┐
                │  SQLAlchemy   │   │ CacheManager  │  │  Metrics    │
                │  (SQLite/PG)  │   │  (in-process) │  │  Registry   │
                └───────────────┘   └──────────────┘  └─────────────┘
```

### Design Principles

- **Layered architecture** — HTTP concerns never reach the service layer; services never import FastAPI
- **Dependency injection** — DB sessions, cache, and auth are injected per-request via FastAPI `Depends()`
- **Tenant isolation** — every query is scoped by `tenant_id`; middleware sets it from the request header
- **Fail-safe defaults** — production mode disables docs UI, enforces stricter CORS, and hides error details

---

## ✨ Key Features

### Authentication & Security
- JWT access tokens (configurable expiry) + refresh tokens (7-day default)
- `bcrypt` password hashing — computationally expensive by design
- Constant-time password comparison to prevent timing attacks
- Input sanitisation on all string fields

### Role-Based Access Control (RBAC)
Five built-in roles with fine-grained permissions:

| Role | Key Permissions |
|---|---|
| `super_admin` | Everything |
| `admin` | All products, orders, users, analytics |
| `manager` | Products + orders + analytics |
| `user` | Read products, place and view own orders |
| `readonly` | Read-only access to products and orders |

### Multi-Tenancy
Every resource is scoped to a `tenant_id`. The `TenantMiddleware` reads `X-Tenant-ID` from request headers and sets it on `request.state` — services never receive cross-tenant data.

### Caching (Cache-Aside Pattern)
- Product list queries cached with 60-second TTL
- Analytics dashboard cached with 120-second TTL
- Cache is invalidated on every write that affects cached data
- Zero external dependencies — uses in-process dict (swap for Redis in production)

### Rate Limiting
- Sliding-window counter per client IP
- Configurable limit via `RATE_LIMIT_REQUESTS` environment variable
- Returns `HTTP 429` with a `Retry-After` header on breach

### Order State Machine
Orders move through a strict state machine — invalid transitions are rejected:

```
PENDING → CONFIRMED → SHIPPED → DELIVERED
    └──────────────────────────→ CANCELLED
```

---

## 📁 Project Structure

```
enterprise_project/
│
├── src/
│   ├── app.py                  # FastAPI factory — middleware, routers, handlers
│   ├── api/
│   │   ├── routers.py          # All endpoint definitions
│   │   ├── schemas.py          # Pydantic request / response models
│   │   └── dependencies.py     # Reusable FastAPI dependencies (auth, tenant, db)
│   ├── core/
│   │   ├── config.py           # Pydantic-settings config (reads .env)
│   │   ├── security.py         # JWT, bcrypt hashing, RBAC logic
│   │   └── exceptions.py       # Typed domain exceptions
│   ├── services/
│   │   └── services.py         # Business logic — Auth, Product, Order, Analytics
│   ├── models/
│   │   └── models.py           # SQLAlchemy ORM models
│   ├── database/
│   │   └── database.py         # Engine, session factory, table helpers
│   ├── cache/
│   │   └── cache.py            # In-process cache manager
│   ├── middleware/
│   │   └── middleware.py       # Rate limit, tenant, security headers, context
│   └── monitoring/
│       ├── logger.py           # Structured logging setup
│       └── metrics.py          # In-process metrics registry
│
├── tests/
│   ├── unit/                   # Pure unit tests (no DB, no HTTP)
│   ├── integration/            # Full request→service→DB→response cycle
│   └── performance/            # Throughput benchmarks
│
├── .env                        # Local environment variables (not committed)
├── requirements.txt
└── README.md
```

---

## 🚀 Quick Start

### Prerequisites

- Python 3.9 or later
- pip

### Setup

```bash
# 1. Clone / extract the project
cd enterprise_project

# 2. Create virtual environment
python -m venv venv

# 3. Activate it
# Windows:
venv\Scripts\activate.bat
# Mac / Linux:
source venv/bin/activate

# 4. Install dependencies
pip install -r requirements.txt

# 5. Create environment file
copy .env.example .env      # Windows
cp .env.example .env        # Mac/Linux
# Edit .env with your values (defaults work for local dev)
```

> **One-liner check:** `python -c "from src.app import app; print('OK')"` — if it prints OK you're ready.

---

## 🖥️ Running the API

```bash
uvicorn src.app:app --reload
```

| URL | Description |
|---|---|
| `http://127.0.0.1:8000/` | Root — confirms API is running |
| `http://127.0.0.1:8000/health` | Health check with DB status |
| `http://127.0.0.1:8000/docs` | Swagger UI (interactive) |
| `http://127.0.0.1:8000/redoc` | ReDoc (clean reference) |
| `http://127.0.0.1:8000/metrics` | Live metrics (admin only) |

---

## 🧪 Running the Tests

```bash
# All 92 tests
pytest tests/ -v

# By category
pytest tests/unit/ -v
pytest tests/integration/ -v
pytest tests/performance/ -v

# With coverage report
pytest tests/ -v --cov=src --cov-report=term-missing

# Single test
pytest tests/integration/test_integration.py::TestAuthEndpoints::test_register_success -v
```

**Expected result:** `92 passed`

### Test Categories

| Suite | Tests | What It Covers |
|---|---|---|
| Unit | 68 | Security, config, cache, models, schemas — no DB or HTTP |
| Integration | 17 | Full request → service → DB → response cycle via TestClient |
| Performance | 7 | JWT throughput, cache ops/sec, RBAC check speed |

---

## 📡 API Reference

### Authentication

```
POST /api/v1/auth/register    Register a new user
POST /api/v1/auth/login       Login → receive access + refresh tokens
GET  /api/v1/auth/me          Get current user profile (requires Bearer token)
```

### Products

```
GET    /api/v1/products/         List products (paginated, filterable)
POST   /api/v1/products/         Create product  [admin / manager]
GET    /api/v1/products/{id}     Get product by ID
PUT    /api/v1/products/{id}     Update product  [admin / manager]
DELETE /api/v1/products/{id}     Soft-delete product  [admin]
```

### Orders

```
POST /api/v1/orders/         Place a new order (reduces stock atomically)
GET  /api/v1/orders/         List current user's orders
```

### System

```
GET /              API root — running status + key URLs
GET /health        Health check — DB connectivity + version + environment
GET /metrics       Prometheus-style metrics snapshot  [admin only]
```

### Example: Register then call a protected endpoint

```bash
# 1. Register
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -H "X-Tenant-ID: my-company" \
  -d '{"email":"dev@example.com","password":"SecurePass1!","full_name":"Dev User","tenant_id":"my-company"}'

# 2. Login → copy the access_token from the response
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -H "X-Tenant-ID: my-company" \
  -d '{"email":"dev@example.com","password":"SecurePass1!","tenant_id":"my-company"}'

# 3. Call protected endpoint
curl http://localhost:8000/api/v1/auth/me \
  -H "Authorization: Bearer <your_access_token>" \
  -H "X-Tenant-ID: my-company"
```

---

## 📸 API Preview

### 1. Swagger UI — Interactive API Docs

> Available at `http://127.0.0.1:8000/docs` — all endpoints listed with full schema, try-it-out support, and JWT auth via the **Authorize** button.

![Swagger UI](screenshots/swagger_ui.png)

---

### 2. ReDoc — Clean Reference Docs

> Available at `http://127.0.0.1:8000/redoc` — structured, readable API reference auto-generated from the OpenAPI schema.

---

### 3. Root Endpoint

```json
GET /

{
  "message": "Enterprise Platform is running",
  "version": "1.0.0",
  "environment": "development",
  "docs":   "/docs",
  "redoc":  "/redoc",
  "health": "/health",
  "api":    "/api/v1"
}
```

![Root endpoint response in browser](screenshots/root_endpoint.png)

---

### 4. Health Check

```json
GET /health

{
  "status": "healthy",
  "version": "1.0.0",
  "environment": "development",
  "database": "connected",
  "timestamp": "2024-03-15T14:22:01.123456Z"
}
```

![Health check response](screenshots/health_endpoint.png)

---

### 5. Register & Login Flow (cURL / Postman)

> Register a user, receive access + refresh tokens, then call a protected endpoint.

![Auth flow — register and login](screenshots/auth_flow.png)

---

### 6. Test Suite — 92 Passing

```
tests/integration/test_integration.py  ................  17 passed
tests/performance/test_performance.py  ...              3 passed
tests/unit/test_standalone.py          ...........      35 passed
tests/unit/test_unit.py                ...........      37 passed

92 passed in 17.24s
```

![pytest output — 92 passed](screenshots/test_results.png)

---

## ⚙️ Configuration

All settings are loaded from `.env` via Pydantic Settings:

```env
# Application
ENVIRONMENT=development          # development | staging | production
APP_NAME=Enterprise Platform
APP_VERSION=1.0.0

# Database
DATABASE_URL=sqlite:///./app.db  # Use postgresql:// in production

# Security
SECRET_KEY=your-secret-key-minimum-32-characters
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7

# Rate Limiting
RATE_LIMIT_REQUESTS=1000         # Requests per window per IP
RATE_LIMIT_WINDOW_SECONDS=60

# Logging
LOG_LEVEL=DEBUG                  # DEBUG | INFO | WARNING | ERROR
LOG_FORMAT=text                  # text | json
```

> In `production` mode: Swagger UI, ReDoc, and OpenAPI schema are automatically disabled.

---

## 🔐 Security Design

| Layer | Mechanism |
|---|---|
| Transport | HTTPS enforced via security headers middleware |
| Authentication | `HS256` signed JWT with expiry validation |
| Password storage | `bcrypt` with per-password salt (work factor ≈ 100ms) |
| Authorisation | Dependency-injected RBAC checked before every handler |
| Tenant isolation | Every DB query filtered by `tenant_id` from middleware |
| Rate limiting | Sliding-window counter prevents brute-force and DoS |
| Input validation | Pydantic v2 field validators reject malformed data early |
| Timing attacks | `hmac.compare_digest` for all constant-time comparisons |

---

## 📊 Logging & Observability

Every request is logged with a unique `request_id`, `tenant_id`, `user_id`, duration, and status code. Structured JSON format makes logs machine-parseable in production.

```
2024-03-15 14:22:01 | INFO  | src.middleware | request_complete
  request_id=a1b2c3d4  method=POST  path=/api/v1/auth/login
  status=200  duration_ms=143  tenant_id=my-company  user_id=usr_xyz
```

The `MetricsRegistry` tracks counters (`auth.registrations`, `order.placed`) and histograms (`order.total`) in-process — ready to swap for Prometheus in production.

---

## 🎓 Challenges & Learnings

### 1 — SQLAlchemy DetachedInstanceError (session scoping)
**Problem:** An `@functools.lru_cache` inside `ProductService` stored live SQLAlchemy ORM objects across requests. When the session that loaded them closed, any attribute access triggered a reload on a dead session → `DetachedInstanceError`.

**Solution:** Removed the `lru_cache` entirely. ORM objects are session-scoped and must never be cached at application level. The existing `CacheManager` (which stores plain dicts, not ORM objects) handles all caching correctly.

**Learning:** Never cache SQLAlchemy ORM instances across request boundaries. Cache serialisable data (dicts, Pydantic models) instead.

---

### 2 — passlib / bcrypt version incompatibility
**Problem:** `passlib 1.7.4` and `bcrypt 4.x` are incompatible. passlib's internal wrap-bug detector sends a 73-byte probe password; bcrypt 4.x correctly rejects anything over 72 bytes with `ValueError` — crashing every hashing call.

**Solution:** Bypassed passlib entirely. `hash_password` and `verify_password` now call `bcrypt.hashpw` / `bcrypt.checkpw` directly, keeping the same public API.

**Learning:** When a dependency's internals conflict with a transitive dependency's newer version, the cleanest fix is often to remove the intermediate layer.

---

### 3 — HTTP 401 vs 403 semantics
**Problem:** A test asserted HTTP `403` when no Bearer token was provided. The code correctly returned `401`.

**Root cause:** RFC 7235 is unambiguous — `401` means "unauthenticated" (I don't know who you are), `403` means "unauthorised" (I know who you are, but you can't do this). The test comment even said `"no bearer scheme = 403"` which is wrong.

**Solution:** Fixed the test assertion to expect `401`. Left the production code unchanged — it was correct all along.

**Learning:** Always check HTTP semantics against the RFC before assuming the code is wrong.

---

### 4 — Multi-tenant data isolation
**Problem:** In a multi-tenant system, a naive query like `db.query(Product).filter(Product.id == id)` leaks data across tenants.

**Solution:** Every service method filters by both `id` and `tenant_id`. The `TenantMiddleware` sets `tenant_id` on `request.state` from the `X-Tenant-ID` header, and it's passed through the entire call stack via dependency injection.

**Learning:** Tenant isolation must be enforced at the query level, not just at the route level.

---

## 🔮 Future Improvements

| Feature | Priority | Notes |
|---|---|---|
| PostgreSQL support | High | Replace SQLite — connection string swap, no code changes needed |
| Redis cache backend | High | Swap in-process dict for Redis — CacheManager interface unchanged |
| Alembic migrations | High | Schema versioning for production deployments |
| Async SQLAlchemy | Medium | `asyncpg` + `async_sessionmaker` for higher throughput |
| Prometheus export | Medium | Plug MetricsRegistry into `prometheus_client` |
| Email verification | Medium | SMTP + token-based account confirmation |
| Refresh token rotation | Medium | Single-use refresh tokens for better security |
| Docker + compose | Low | Already scaffolded in `docker/` — needs env wiring |
| CI/CD pipeline | Low | GitHub Actions workflow in `.github/workflows/ci.yml` |

---

## 👤 Author

Sathvik Jujjuvarapu


> This project demonstrates practical backend engineering: clean layered architecture, security best practices, comprehensive testing, and structured observability — built to a standard that reflects real production systems.

---

<div align="center">

*Built with FastAPI · SQLAlchemy · PyJWT · bcrypt · Pydantic v2*

**92 tests passing · Production-ready architecture**

</div>
