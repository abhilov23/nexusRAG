FROM node:22-alpine

RUN corepack enable

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml turbo.json ./
COPY apps/worker/package.json apps/worker/
COPY packages/database/package.json packages/database/
COPY packages/eslint-config/package.json packages/eslint-config/
COPY packages/github/package.json packages/github/
COPY packages/queue/package.json packages/queue/
COPY packages/redis/package.json packages/redis/
COPY packages/storage/package.json packages/storage/
COPY packages/typescript-config/package.json packages/typescript-config/

RUN pnpm install --frozen-lockfile

COPY packages ./packages
COPY apps/worker ./apps/worker

RUN pnpm db:generate && \
    pnpm --filter @repo/github build && \
    pnpm --filter @repo/queue build && \
    pnpm --filter @repo/redis build && \
    pnpm --filter @repo/storage build && \
    pnpm --filter worker build

ENV NODE_ENV=production

# Run via tsx because @repo/database exports TypeScript source (Prisma 7 client.ts).
CMD ["pnpm", "--filter", "worker", "start"]
