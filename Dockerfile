# Production image. Supply managed PostgreSQL and all required secrets at runtime.
# The container intentionally has no embedded database or default credentials.
FROM python:3.12-slim
ARG HARBORLIGHT_BUILD_SHA=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=production COOKIE_SECURE=true AUTH_DISABLED=false MFA_REQUIRED_FOR_ADMINS=true SEED_DEMO_DATA=false DEMO_PREVIEW_ENABLED=false PILOT_SHOWCASE_ENABLED=true AI_MODE=local HARBORLIGHT_BUILD_SHA=${HARBORLIGHT_BUILD_SHA}
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 app && mkdir -p /var/data && chown -R app:app /app /var/data
COPY --chown=app:app . .
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "scripts/container_healthcheck.py"]
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
