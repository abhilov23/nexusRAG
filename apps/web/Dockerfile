FROM node:22-alpine AS builder

RUN corepack enable

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml turbo.json ./
COPY apps/web/package.json apps/web/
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

# Build-time placeholders; real credentials are injected at runtime.
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_STANDALONE=true \
    DATABASE_URL=postgresql://postgres:postgres@localhost:5432/nexusrag \
    REDIS_URL=redis://localhost:6379 \
    APP_URL=http://localhost:3000

RUN pnpm db:generate && pnpm --filter web build

FROM node:22-alpine AS runner

WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0

COPY --from=builder /app/apps/web/.next/standalone ./
COPY --from=builder /app/apps/web/.next/static ./apps/web/.next/static
COPY --from=builder /app/apps/web/public ./apps/web/public

EXPOSE 3000

CMD ["sh", "-c", "PORT=${PORT:-3000} node apps/web/server.js"]
