# syntax=docker/dockerfile:1
# Multi-stage build for Valinor Keycloak Grant HTTP service adhering to PSS Restricted

# Stage 1: Build & packaging
FROM python:3.12-alpine AS builder

WORKDIR /build

COPY pyproject.toml README.md grant.py keycloak_http.py server.py ./

RUN pip install --no-cache-dir --prefix=/install .

# Stage 2: Minimal runtime image
FROM python:3.12-alpine

# Set execution flags: unbuffered stdout, no bytecode creation on read-only rootfs
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/usr/local/bin:$PATH"

# Security hardening: upgrade packages and set dedicated non-root user and group (UID 10001, GID 10001)
RUN apk --no-cache upgrade && \
    addgroup -g 10001 -S keycloak-grant && \
    adduser -u 10001 -S -G keycloak-grant -s /sbin/nologin keycloak-grant

# Copy pre-built package from builder
COPY --from=builder /install /usr/local

# Dedicated empty temporary directory for runtime use with read-only root filesystem
WORKDIR /tmp
VOLUME ["/tmp"]

EXPOSE 8080

USER 10001:10001

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2)"

ENTRYPOINT ["python", "-m", "server"]
