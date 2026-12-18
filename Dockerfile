# SPDX-License-Identifier: AGPL-3.0-only
# Ancient Nerds Map - API Dockerfile
# Multi-stage build for optimized production image

# =============================================================================
# Stage 1: Builder
# =============================================================================
FROM python:3.11-slim AS builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install Python dependencies (API-only, not full dev/pipeline requirements)
COPY requirements-api.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements-api.txt && \
    pip install --no-cache-dir --no-deps fastembed==0.9.0

# =============================================================================
# Stage 2: Production
# =============================================================================
FROM python:3.11-slim AS production

WORKDIR /app

# Install runtime dependencies only. The upgrade pulls Debian security fixes
# the base image has not republished yet — trivy blocks the deploy on fixable
# HIGH/CRITICAL CVEs (first hit: util-linux CVE-2026-53615, fixed in
# 2.41.5-0+deb13u1 while python:3.11-slim still shipped 2.41-5).
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Create non-root user for security
RUN groupadd --gid 1000 appgroup && \
    useradd --uid 1000 --gid appgroup --shell /bin/bash --create-home appuser

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Strip the installer toolchain from the runtime image: nothing imports
# pip/setuptools/wheel at runtime (verified 2026-08-05: only comments and
# never-imported benchmark scripts reference pkg_resources), and their
# vendored sub-packages (wheel 0.45.1, jaraco.context 5.3.0, msgpack 1.1.2)
# carry HIGH CVEs that the Trivy CI gate blocks on.
RUN /opt/venv/bin/pip uninstall -y pip setuptools wheel && \
    /usr/local/bin/python -m pip uninstall -y setuptools wheel pip

# Copy application code
COPY api/ ./api/
COPY pipeline/ ./pipeline/
COPY data/boundaries/countries.geojson ./data/boundaries/
COPY scripts/ ./scripts/
# Copy Seshat polity data (used by Lyra agent for empire knowledge)
COPY ancient-nerds-map/src/data/seshat/ ./ancient-nerds-map/src/data/seshat/
# Copy optional asset directories (may not exist in all environments)
COPY font[s]/ ./fonts/
COPY log[o]/ ./logo/

# Set ownership
RUN chown -R appuser:appgroup /app

# Switch to non-root user
USER appuser

# Build hash (passed via --build-arg or docker compose)
ARG BUILD_HASH=unknown
ENV BUILD_HASH=${BUILD_HASH}

# Environment configuration
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8000/ || exit 1

# Run with uvicorn
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
