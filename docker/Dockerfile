# ── Stage 1: Builder ─────────────────────────────────────────────────────────
# Install dependencies in an isolated layer so the final image
# doesn't carry pip, wheel, or build tools.
FROM python:3.11-slim AS builder

WORKDIR /build

# Install OS-level build dependencies (needed for bcrypt, psycopg2)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt


# ── Stage 2: Production Runtime ───────────────────────────────────────────────
FROM python:3.11-slim AS runtime

LABEL maintainer="platform-team@enterprise.com"
LABEL version="1.0.0"
LABEL description="Enterprise-Grade Scalable Application Platform"

# Security: run as non-root user
RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --no-create-home appuser

WORKDIR /app

# Copy pre-built wheels from builder stage — no pip/build tools in final image
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links=/wheels /wheels/* \
    && rm -rf /wheels

# Copy application source
COPY src/ ./src/
COPY scripts/ ./scripts/

# Create directories for runtime data
RUN mkdir -p /app/logs /app/data && chown -R appuser:appgroup /app

USER appuser

# Expose API and metrics ports
EXPOSE 8000 9090

# Health check used by Docker and Kubernetes liveness probe
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" \
    || exit 1

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    ENVIRONMENT=production

# Gunicorn with Uvicorn workers for production
# --workers: (2 × CPU cores) + 1 is a common starting point
CMD ["python", "-m", "uvicorn", "src.app:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "4", \
     "--loop", "uvloop", \
     "--access-log", \
     "--log-level", "warning"]
