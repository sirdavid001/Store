# Sirdavid Multi-Store on Cloudflare Containers: Django under gunicorn on port 8080.
# The Worker in cloudflare/ starts this image and forwards every request to it.

# 1. Build the React storefront (frontend/) with the same steps Vercel ran.
FROM node:24-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2. The Django app.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
COPY --from=frontend /build/frontend/dist frontend/dist

# The built storefront becomes templates/react_storefront.html plus static/frontend-assets/,
# then every static file is collected into staticfiles/ (served by WhiteNoise and app.py).
RUN python scripts/prepare_frontend_bundle.py \
    && python manage.py collectstatic --noinput \
    && rm -f db.sqlite3

RUN useradd --create-home --uid 10001 app && chown -R app:app /app
USER app

EXPOSE 8080

# app.py wraps Django: /_health answers even when Django fails to load (a missing setting, say).
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "4", "--timeout", "120", "--graceful-timeout", "20", "--access-logfile", "-", "--error-logfile", "-", "app:app"]
