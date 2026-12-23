FROM node:22-slim AS page
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=page /app/frontend/dist /app/frontend/dist
# Only used on hosts without a permanent disk (see backend/litestream.yml).
COPY --from=litestream/litestream:0.5.21 /usr/local/bin/litestream /usr/local/bin/litestream
ENV REQUIRE_LOGIN=1 DAILY_MESSAGE_LIMIT=100 DATABASE_PATH=/data/travel_agent.db BACKUP_DIR=/data/backups PYTHONUNBUFFERED=1
RUN mkdir -p /data
# One process only: the login and busy checks are kept in memory.
# The host's proxy handles HTTPS, so its headers say whether the visitor's connection is secure.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
