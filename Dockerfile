FROM node:20-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_PUBLIC_DEMO=true
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    VTF_DATA_DIR=/app/data/sample \
    VTF_EXPERIMENTS_DIR=/tmp/vtf-experiments \
    VTF_PUBLIC_DEMO=true
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend/vtf /app/backend/vtf
COPY data/sample/dataset.jsonl data/sample/failures.json data/sample/pairs.json \
     data/sample/results.json data/sample/summary.json data/sample/validation.json /app/data/sample/
COPY data/sample/images/ /app/data/sample/images/
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist
WORKDIR /app/backend
CMD ["sh", "-c", "uvicorn vtf.api:app --host 0.0.0.0 --port ${PORT:-10000}"]
