# Changelog

All notable changes to this project will be documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).
This project adheres to [Semantic Versioning](https://semver.org/).

---

## [1.0.0] — 2026-04-28

### Added
- FastAPI application with full RESTful API (auth, products, orders, analytics)
- JWT authentication with access + refresh token rotation
- Role-based access control (RBAC) with 5 roles and 14 granular permissions
- Multi-tenant architecture with row-level data isolation
- Two-level caching: L1 `lru_cache` + L2 `MemoryCache` (LRU + TTL)
- Order state machine with validated transitions
- Pessimistic locking on stock updates (prevents overselling)
- Structured JSON logging with ContextVar request context
- Runtime metrics (counters, gauges, histograms) with `/metrics` endpoint
- Request middleware: timing, tenant resolution, rate limiting, security headers
- Docker multi-stage build (builder + slim runtime)
- Docker Compose stack (app, postgres, redis, nginx, prometheus, grafana)
- Kubernetes manifests with HPA (2–20 replicas), liveness/readiness probes
- GitHub Actions CI/CD: lint → unit → integration → performance → docker → deploy
- 60+ tests across unit, integration, and performance suites

### Security
- bcrypt password hashing
- JWT with configurable expiry (30 min access, 7 day refresh)
- OWASP security headers on every response
- Rate limiting (100 req/60 s per IP, configurable)
- Input validation via Pydantic with custom validators
- Non-root Docker user (UID 1001)
- Read-only root filesystem in Kubernetes pod spec

---

## [0.1.0] — Initial scaffolding

- Project structure and dependency setup
