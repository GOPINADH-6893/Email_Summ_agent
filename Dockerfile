# Stage 1: Build React Frontend
FROM node:20-slim AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Lightweight FastAPI + LangGraph + Pandas Runtime (Render 512MB friendly via pgvector)
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    VECTOR_BACKEND=pgvector

WORKDIR /app/backend

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir -e .

COPY --from=frontend-builder /build/frontend/dist /app/frontend/dist

RUN mkdir -p /app/backend/data/raw_files && chmod -R 777 /app/backend/data

EXPOSE 10000

CMD ["sh", "-c", "python -m app.db.bootstrap && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
