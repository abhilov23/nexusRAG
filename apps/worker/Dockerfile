FROM node:22-alpine

RUN apk add --no-cache tini && corepack enable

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
COPY apps/worker ./apps/worker

RUN DATABASE_URL="postgresql://postgres:postgres@localhost:5432/nexusrag" pnpm db:generate && \
    pnpm --filter @repo/github build && \
    pnpm --filter @repo/queue build && \
    pnpm --filter @repo/redis build && \
    pnpm --filter @repo/storage build && \
    pnpm --filter worker build

ENV NODE_ENV=production \
    NODE_OPTIONS="--max-old-space-size=128"

WORKDIR /app/apps/worker

STOPSIGNAL SIGTERM

ENTRYPOINT ["/sbin/tini", "--"]

# Run via tsx directly so @repo/database exports work without an extra pnpm wrapper process.
CMD ["./node_modules/.bin/tsx", "src/index.ts"]
