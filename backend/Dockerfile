# syntax=docker/dockerfile:1

# Both stages share one base image so the virtualenv's interpreter path is valid
# in the runtime stage — a venv built against a different python layout copies
# across looking fine and fails on the first import.
FROM python:3.12-slim-bookworm AS build

COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies resolve in their own layer, keyed on the lockfile alone, so
# editing a service module doesn't reinstall SQLAlchemy.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project


FROM python:3.12-slim-bookworm AS runtime

ARG SOURCE_REVISION=working-tree
ARG RELEASE_VERSION=unreleased
LABEL org.opencontainers.image.source="https://github.com/DeusMaximus/serialbox" \
      org.opencontainers.image.revision=$SOURCE_REVISION \
      org.opencontainers.image.version=$RELEASE_VERSION

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

# Unprivileged: nothing here writes to disk. Photo storage (M7) will need a
# volume owned by this uid.
RUN useradd --create-home --uid 10001 serialbox

WORKDIR /app

COPY --from=build --chown=serialbox:serialbox /app/.venv /app/.venv
# Source is copied rather than pip-installed: alembic wants alembic.ini and the
# versions directory on disk next to the app, not inside site-packages.
COPY --chown=serialbox:serialbox app ./app
COPY --chown=serialbox:serialbox alembic ./alembic
COPY --chown=serialbox:serialbox alembic.ini ./alembic.ini

USER serialbox

EXPOSE 8000

# Config arrives as real environment variables; app/config.py finds no .env file
# in here and falls through to them (.dockerignore keeps one from sneaking in).
#
# --no-proxy-headers is load-bearing (design notes upstream §5.6, proxy trust): uvicorn's
# default middleware rewrites request.client from X-Forwarded-For for any peer
# on its trust list, and request.client is the raw socket peer that /readyz's
# `internal` check reads. The app resolves the forwarded address itself, from
# TRUSTED_PROXIES, into a separate key (app/ingress.py).
# Pin one worker explicitly: WEB_CONCURRENCY can override uvicorn's default. The
# in-process global login failure budget requires one worker; adding workers requires
# a shared store first (design notes upstream §5.6, T8). app.launch refuses a count
# above one (#216), so the pin is what keeps a WEB_CONCURRENCY in .env from refusing
# this command's start.
#
# app.launch runs uvicorn's command line with these arguments, after refusing any
# UVICORN_* variable in the environment (#217): uvicorn would read each option this
# command does not pass from one, and Compose hands this service the whole .env.
CMD ["python", "-m", "app.launch", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--workers", "1"]
