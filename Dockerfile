FROM node:24-bookworm-slim AS ui
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY service/ service/
COPY tests/ tests/
COPY docs/openapi.json docs/openapi.json
COPY --from=ui /build/static static
USER 65532:65532
EXPOSE 8080
CMD ["python","-m","uvicorn","service.main:app","--host","0.0.0.0","--port","8080","--no-access-log"]
