# Packaging scaffold only. Current application intentionally refuses APP_ENV=production until access controls are implemented.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=production DATABASE_PATH=/var/data/harborlight.db COOKIE_SECURE=true AUTH_DISABLED=false AI_MODE=local
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 app && mkdir -p /var/data && chown -R app:app /app /var/data
COPY --chown=app:app . .
USER app
EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
