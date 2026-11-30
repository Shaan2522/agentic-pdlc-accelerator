# HVE Assurance - full stack image: React build served by FastAPI.
# docker compose --env-file <file> up -d --build   (see README "Run with Docker")

# ---- 1. build the React app
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- 2. Python API (serves web/dist)
FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HVE_ROOT=/app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml requirements.txt README.md ./
COPY src/ src/
RUN pip install -r requirements.txt && pip install --no-deps .
COPY data/ data/
COPY scripts/ scripts/
COPY eval/ eval/
COPY --from=web /web/dist web/dist
# sample repository with git history + fresh JUnit results (build/ is not copied from the host)
RUN python scripts/build_sample_repo.py --all
RUN mkdir -p build/hve_workspace && useradd --create-home --uid 10001 hve && chown -R hve /app
USER hve
EXPOSE 8000
ENV HVE_HOST=0.0.0.0 HVE_PORT=8000
HEALTHCHECK --interval=10s --timeout=5s --retries=12 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["hve-assurance", "serve"]
