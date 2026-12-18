# syntax=docker/dockerfile:1
# Multi-stage build for Valinor FinOps Reaper adhering to PSS Restricted

# Stage 1: Build & packaging
FROM python:3.12-alpine AS builder

WORKDIR /build

COPY pyproject.toml .
COPY src ./src

RUN pip install --no-cache-dir --prefix=/install .

# Stage 2: Minimal runtime image
FROM python:3.12-alpine

# Set execution flags: unbuffered stdout, no bytecode creation on read-only rootfs
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/usr/local/bin:$PATH"

# Security hardening: upgrade packages and set dedicated non-root user and group (UID 10001, GID 10001)
RUN apk --no-cache upgrade && \
    addgroup -g 10001 -S reaper && \
    adduser -u 10001 -S -G reaper -s /sbin/nologin reaper

# Copy pre-built package from builder
COPY --from=builder /install /usr/local

# Dedicated empty temporary directory for runtime use with read-only root filesystem
WORKDIR /tmp
VOLUME ["/tmp"]

USER 10001:10001

ENTRYPOINT ["python", "-m", "reaper.cli"]
