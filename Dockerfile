# syntax=docker/dockerfile:1
FROM python:3.14.10-slim-bookworm AS dependencies

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/* \
    && python -m venv "$VIRTUAL_ENV" \
    && python -m pip install --upgrade "pip>=26.2,<27"

COPY requirements/ /build/requirements/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r /build/requirements/prod.txt

FROM python:3.14.10-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=config.settings \
    LOG_TO_STDOUT=True

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 spas \
    && useradd --uid 10001 --gid spas --no-create-home spas

COPY --from=dependencies /opt/venv /opt/venv
WORKDIR /app
COPY --chown=spas:spas manage.py pyproject.toml version.py ./
COPY --chown=spas:spas config/ config/
COPY --chown=spas:spas control_plane/ control_plane/
COPY --chown=spas:spas tenants/ tenants/
COPY --chown=spas:spas src/ src/
COPY --chown=spas:spas templates/ templates/
COPY --chown=spas:spas static/ static/
COPY docker/healthcheck.py docker/gunicorn.conf.py /opt/spas/
RUN mkdir -p media private_media staticfiles logs \
    && chown spas:spas media private_media staticfiles logs

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "/opt/spas/healthcheck.py"]

FROM runtime AS development
USER root
COPY requirements/ requirements/
RUN apt-get update \
    && apt-get install -y --no-install-recommends make git \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements/dev.txt
COPY tests/ tests/
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]

# Keep production last: an unqualified docker build produces the production image.
FROM runtime AS production
ENV DEBUG=False
USER spas
CMD ["gunicorn", "--config", "/opt/spas/gunicorn.conf.py", "config.wsgi:application"]
