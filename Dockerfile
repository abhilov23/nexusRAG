# syntax=docker/dockerfile:1.7
# Unified production Dockerfile for the complete NexusRAG platform
# (Next.js web app + TypeScript BullMQ worker + FastAPI AI service + Python worker).
#
# Build:
#   docker build -t nexusrag .
# Run all services in one container (default NEXUSRAG_ROLE=all):
#   docker run --rm -p 3000:3000 -p 8000:8000 --env-file .env nexusrag
# Or run a single role (web | worker | ai-api | ai-worker):
#   docker run --rm -e NEXUSRAG_ROLE=ai-api -p 8000:8000 --env-file .env nexusrag

FROM node:22-bookworm-slim AS node-builder

RUN corepack enable

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml turbo.json ./
COPY apps/web/package.json apps/web/
COPY apps/worker/package.json apps/worker/
COPY packages/database/package.json packages/database/
COPY packages/eslint-config/package.json packages/eslint-config/
COPY packages/github/package.json packages/github/
COPY packages/graph/package.json packages/graph/
COPY packages/queue/package.json packages/queue/
COPY packages/redis/package.json packages/redis/
COPY packages/retrieval/package.json packages/retrieval/
COPY packages/search/package.json packages/search/
COPY packages/storage/package.json packages/storage/
COPY packages/typescript-config/package.json packages/typescript-config/
COPY packages/ui/package.json packages/ui/

RUN pnpm install --frozen-lockfile

COPY packages ./packages
COPY apps/web ./apps/web
COPY apps/worker ./apps/worker

# Build-time placeholders only; real secrets are supplied at runtime.
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_STANDALONE=true \
    DATABASE_URL=postgresql://postgres:postgres@localhost:5432/nexusrag \
    REDIS_URL=redis://localhost:6379 \
    APP_URL=http://localhost:3000

RUN pnpm db:generate && \
    pnpm --filter @repo/github build && \
    pnpm --filter @repo/graph build && \
    pnpm --filter @repo/queue build && \
    pnpm --filter @repo/redis build && \
    pnpm --filter @repo/retrieval build && \
    pnpm --filter @repo/search build && \
    pnpm --filter @repo/storage build && \
    pnpm --filter worker build && \
    pnpm --filter web build

FROM python:3.11-slim-bookworm AS python-builder

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

WORKDIR /app/apps/ai-service

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1

COPY apps/ai-service/pyproject.toml apps/ai-service/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY apps/ai-service/src ./src
RUN uv sync --frozen --no-dev

FROM python:3.11-slim-bookworm AS runtime

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl libatomic1 tini && \
    rm -rf /var/lib/apt/lists/*

# Bring Node.js 22 and pnpm into the Python Bookworm runtime (offline corepack cache).
COPY --from=node-builder /usr/local/bin/node /usr/local/bin/node
COPY --from=node-builder /usr/local/lib/node_modules /usr/local/lib/node_modules
ENV COREPACK_HOME=/usr/local/share/corepack
RUN ln -sf /usr/local/lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack && \
    corepack enable && \
    mkdir -p "$COREPACK_HOME" && \
    corepack prepare pnpm@11.25.0 --activate

WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/apps/ai-service/.venv/bin:${PATH}" \
    PORT=3000 \
    AI_PORT=8000 \
    NEXUSRAG_ROLE=all

# Workspace runtime for worker (tsx), Prisma migrations, and shared packages.
COPY --from=node-builder /app/package.json /app/pnpm-workspace.yaml /app/pnpm-lock.yaml ./
COPY --from=node-builder /app/node_modules ./node_modules
COPY --from=node-builder /app/packages ./packages
COPY --from=node-builder /app/apps/worker ./apps/worker
RUN pnpm --version

# Next.js standalone bundle (isolated under /app/standalone to avoid node_modules collisions).
COPY --from=node-builder /app/apps/web/.next/standalone ./standalone
COPY --from=node-builder /app/apps/web/.next/static ./standalone/apps/web/.next/static
COPY --from=node-builder /app/apps/web/public ./standalone/apps/web/public

# Python AI service virtualenv and source.
COPY --from=python-builder /app/apps/ai-service/.venv ./apps/ai-service/.venv
COPY --from=python-builder /app/apps/ai-service/src ./apps/ai-service/src
COPY --from=python-builder /app/apps/ai-service/pyproject.toml ./apps/ai-service/pyproject.toml

COPY docker/entrypoint.sh /usr/local/bin/nexusrag-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/nexusrag-entrypoint && \
    chmod +x /usr/local/bin/nexusrag-entrypoint && \
    groupadd --system --gid 1001 nexusrag && \
    useradd --system --uid 1001 --gid nexusrag --create-home nexusrag && \
    chown -R nexusrag:nexusrag /app

USER nexusrag

EXPOSE 3000 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
  CMD sh -c 'if [ "$NEXUSRAG_ROLE" = "ai-api" ]; then curl -fsS "http://127.0.0.1:${AI_PORT:-8000}/health"; elif [ "$NEXUSRAG_ROLE" = "web" ] || [ "$NEXUSRAG_ROLE" = "all" ]; then curl -fsS "http://127.0.0.1:${PORT:-3000}/api/status"; else exit 0; fi'

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/nexusrag-entrypoint"]
