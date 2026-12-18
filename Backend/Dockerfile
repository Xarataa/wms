# syntax=docker/dockerfile:1
#
# The WMS API. Mirrors deploy/wms.service: gunicorn, three sync workers.
#
# Debian rather than Alpine because WeasyPrint (the PDF library, doc 02) binds
# to Pango and Cairo through the system's C libraries. Alpine ships musl, and
# WeasyPrint's wheels expect glibc — the build succeeds and PDF rendering fails
# at runtime, which is the worst of both.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

# WeasyPrint's runtime dependencies, plus fonts. The Noto set carries Georgian
# glyphs; without it every Georgian character in a printed pick list renders as
# an empty box, and nothing in the logs says why.
#
# `postgresql-client` in the list below is not WeasyPrint's. It is `pg_dump`,
# which `manage.py backup_database` runs against PostgreSQL — the client tools
# only, since the server has its own container. Left out, the nightly backup
# fails at 02:00 on a missing binary: the worst hour and the least informative
# place to discover a packaging decision.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libharfbuzz0b \
        libcairo2 \
        libgdk-pixbuf-2.0-0 \
        libffi8 \
        shared-mime-info \
        fonts-dejavu-core \
        fonts-noto-core \
        postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# The virtualenv lives at /opt/venv, outside /app, on purpose: compose mounts
# the source over /app so edits show up without a rebuild, and a venv inside
# would be hidden by that mount.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY . .

EXPOSE 8000
