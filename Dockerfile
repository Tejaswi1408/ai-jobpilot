FROM node:22-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN groupadd -r jobpilot && useradd -r -g jobpilot jobpilot && mkdir /app/data && chown jobpilot:jobpilot /app/data
COPY alembic.ini .
COPY migrations migrations
COPY backend backend
COPY --from=frontend /build/dist frontend/dist
USER jobpilot
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
