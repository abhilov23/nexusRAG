<img width="2800" height="560" alt="nexusrag-hero-banner" src="https://github.com/user-attachments/assets/4ffb93d7-9040-4011-b45c-6dacd0b4b39f" />

# NexusRAG

> **Code-aware repository intelligence: Tree-sitter AST indexing, 3-way hybrid retrieval (Qdrant + Elasticsearch + Neo4j), cited RAG answers, persistent chat threads, and multi-framework evaluation.**

[![Watch Video Tutorial](https://img.shields.io/badge/YouTube-Project_Walkthrough_%26_Tutorial-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://youtu.be/KYyYkucNmIg)
[![Live App](https://img.shields.io/badge/Live_Demo-nexus.abhilov.me-09090b?style=for-the-badge&logo=vercel&logoColor=white)](https://nexus.abhilov.me)
[![EC2 Deployment Guide](https://img.shields.io/badge/Deploy-AWS_EC2_%2B_Vercel-232F3E?style=for-the-badge&logo=amazonaws&logoColor=white)](deploy/ec2/README.md)

Large repositories overflow LLM context windows and drown naive text chunkers in noise. NexusRAG parses repositories along **Tree-sitter syntax boundaries**, builds a **symbol dependency graph**, and combines **vector search, BM25 lexical search, and graph traversal** via **Reciprocal Rank Fusion (RRF)** before an LLM ever sees a question. Every answer is constrained to retrieved `<source>` blocks with line-level citations, full retrieval trace telemetry, persistent multi-thread chat history, and benchmarked quality metrics.

```text
"Where is authentication implemented and how are sessions hashed?"
"What depends on UserService or calls validateAccessToken?"
"Trace a request from POST /api/ask through hybrid retrieval to PostgreSQL."
```

---

## Video Walkthrough & Tutorial

[![NexusRAG Project Walkthrough & Tutorial](https://img.youtube.com/vi/KYyYkucNmIg/maxresdefault.jpg)](https://youtu.be/KYyYkucNmIg)

> **Watch the full walkthrough on YouTube:** [https://youtu.be/KYyYkucNmIg](https://youtu.be/KYyYkucNmIg)
>
> Covers repository onboarding via GitHub, two-stage streaming ingestion, Tree-sitter AST chunking, Neo4j dependency graph exploration, hybrid RRF codebase chat with file/line citations, and the RAG evaluation dashboard.

---

## Key Engineering Highlights

- **Polyglot Queue-Decoupled Pipeline**: Next.js 16 + BullMQ (TypeScript) handles GitHub validation, streaming archive ingestion, and object storage; FastAPI + Python handles Tree-sitter AST parsing, embeddings, indexing, 3-way hybrid retrieval, and LLM judging—bridged asynchronously via Redis BullMQ (`ai_service/bullmq/protocol.py` + `packages/queue`).
- **AST-Aware Parsing & Code Graph**: Parses 50+ languages via `tree-sitter-language-pack`, attaching file imports and symbol metadata to each chunk while extracting `CALLS`, `IMPORTS`, and `CONTAINS` edges into Neo4j.
- **3-Way Hybrid Retrieval + RRF (`k = 60`)**: Combines Qdrant cosine search, Elasticsearch BM25 (`code_shingles` camelCase/snake_case analyzer), and Neo4j multi-hop symbol expansion, followed by proximity deduplication and token-budgeted context packing (`tiktoken`).
- **Multi-Framework RAG Evaluation & Observability**: Evaluated across **IR / BEIR metrics** (`Recall@K`, `Precision@K`, `MRR`, `NDCG@K`, `MAP@K`), **RAGAS**, **DeepEval**, and a **built-in LLM faithfulness/relevance judge**, paired with an interactive `/evaluations` dashboard and per-query Trace Drawer.
- **Production Edge Hardening**: Origin/`Sec-Fetch-Site` CSRF enforcement, Redis fixed-window per-IP & per-account rate limiting, `Idempotency-Key` replay, 256-bit SHA-256-hashed Redis sessions, SSRF host allowlisting, archive path-traversal sanitization, and strict CSP/HSTS headers.

---

## System Architecture

```mermaid
flowchart TB
    subgraph Client["Web Client (Next.js App Router)"]
        UI["Workspace / Chat / Graph / Evaluations UI"]
    end

    subgraph Edge["Next.js Application & Edge API"]
        API["Route Handlers (/api/repositories, /api/ask, /api/graph, /api/evaluations)"]
        PG[("PostgreSQL + Prisma")]
        Redis[("Redis (Sessions, Rate Limits, BullMQ)")]
    end

    subgraph Ingestion["Stage 1: TypeScript Ingestion Worker"]
        W1["BullMQ Worker (apps/worker)"]
        GH["GitHub Archive Stream"]
        S3[("Cloudflare R2 / MinIO S3")]
    end

    subgraph Intelligence["Stage 2: Python AI Service (apps/ai-service)"]
        PyW["Python BullMQ Consumer"]
        TS["Tree-sitter AST Chunker + Graph Builder"]
        FastAPI["FastAPI (/ask, /judge, /health, /ready)"]
        Qdrant[("Qdrant (Vectors)")]
        ES[("Elasticsearch (BM25 + code_shingles)")]
        Neo4j[("Neo4j (Symbol Graph)")]
        LLM["OpenAI-Compatible Chat & Embeddings"]
    end

    UI -->|"Authenticated + CSRF-checked"| API
    API --> PG
    API --> Redis
    API -->|"1. Enqueue ingest job"| Redis
    Redis -->|"2. Consume ingest"| W1
    W1 -->|"Stream tar.gz (512 MB cap)"| GH
    W1 -->|"Upload snapshot"| S3
    W1 -->|"3. Enqueue indexing job"| Redis
    Redis -->|"4. Consume indexing"| PyW
    PyW -->|"Stream tar.gz"| S3
    PyW --> TS
    TS --> Qdrant
    TS --> ES
    TS --> Neo4j
    PyW -->|"5. Bearer-signed completion callback"| API
    API -->|"POST /ask & /judge"| FastAPI
    FastAPI --> Qdrant
    FastAPI --> ES
    FastAPI --> Neo4j
    FastAPI --> LLM
```

---

## Pipelines

### 1. Two-Stage Resumable Ingestion

Submitting a repository passes through a five-state lifecycle (`QUEUED → DOWNLOADING → UPLOADING → INDEXING → READY`, or `FAILED` after exponential-backoff retries). Keeping TypeScript archive fetching and Python indexing on separate BullMQ queues ensures workers never race for jobs and failed indexing retries directly from object storage without re-cloning GitHub.

```mermaid
sequenceDiagram
    actor Dev
    participant Web as "Next.js API"
    participant DB as "PostgreSQL"
    participant Queue as "Redis BullMQ"
    participant Worker as "TS Worker"
    participant GitHub as "GitHub"
    participant Store as "R2 / MinIO"
    participant AI as "Python Indexer"
    participant Stores as "Qdrant + ES + Neo4j"

    Dev->>Web: Submit GitHub repository URL
    Web->>GitHub: Validate URL & fetch HEAD commit SHA
    Web->>DB: Upsert repository (QUEUED)
    Web->>Queue: Enqueue repository-ingestion job
    Queue-->>Worker: Deliver job
    Worker->>DB: status = DOWNLOADING
    Worker->>GitHub: Stream commit tar.gz (size-capped)
    Worker->>DB: status = UPLOADING
    Worker->>Store: Upload snapshot archive
    Worker->>DB: status = INDEXING
    Worker->>Queue: Enqueue repository-indexing job
    Queue-->>AI: Deliver indexing job
    AI->>Store: Stream tar.gz + sanitize paths
    AI->>AI: Tree-sitter AST parse + graph inference
    AI->>Stores: Upsert vectors, BM25 docs, symbol graph
    AI->>Web: POST /api/internal/indexing-complete
    Web->>DB: status = READY
```

### 2. 3-Way Hybrid Retrieval & Grounded Answering

Cosine similarity, BM25 scores, and graph proximity are on incomparable scales. NexusRAG fuses all three candidate streams by **rank position** (`RRF, k = 60`), applies proximity deduplication (`tolerance = 3` lines) and named-symbol tie-breaking, packs chunks inside a `tiktoken` budget, and records full retrieval traces in PostgreSQL (`QueryLog`).

```mermaid
flowchart LR
    Q["Developer Question"] --> E["Embed Query"]
    Q --> Ident["Extract Code Identifiers"]
    E --> Vec["Qdrant Vector Search"]
    Q --> Lex["Elasticsearch BM25 (code_shingles)"]
    Vec --> Seeds["Top Seed Symbols"]
    Lex --> Seeds
    Ident --> Graph["Neo4j Multi-Hop Graph Search"]
    Seeds --> Graph
    Vec --> RRF["Reciprocal Rank Fusion (k=60)"]
    Lex --> RRF
    Graph --> RRF
    RRF --> Dedup["Proximity Dedup + Symbol Tie-Break"]
    Dedup --> Budget["Tiktoken Budget Packer"]
    Budget --> Prompt["Cited Source Prompt"]
    Prompt --> LLM["Chat Model"]
    LLM --> Ans["Grounded Answer + Trace + Judge"]
```

---

## Multi-Framework Evaluation & Benchmarks

NexusRAG includes a reproducible benchmark suite (`pnpm ai:eval` / `uv run --project apps/ai-service python -m ai_service.evals --write`) evaluated against **16 ground-truth codebase QA queries** spanning **205 source files** in this repository (`872` Tree-sitter AST chunks vs `1,300` fixed-window baseline chunks, `872` symbol nodes, and `4,681` graph relationships, using the offline `384-d` subword-TFIDF vector baseline; `--live` swaps in live OpenAI-compatible embeddings, RAGAS, DeepEval, and NexusRAG's LLM judge).

```mermaid
flowchart LR
    Corpus["205 Repository Files"] --> Fixed["Fixed-Window Chunker (1300 chunks)"]
    Corpus --> AST["Tree-sitter AST Chunker (872 chunks)"]
    AST --> Graph["Code Graph (872 nodes, 4681 edges)"]
    Fixed --> Eval["16 Ground-Truth QA Queries"]
    AST --> Eval
    Graph --> Eval
    Eval --> IR["IR / BEIR (Recall, MRR, NDCG, MAP)"]
    Eval --> RAGAS["RAGAS (Context Precision/Recall)"]
    Eval --> DeepEval["DeepEval (Contextual Precision/Recall)"]
    Eval --> Judge["NexusRAG Native LLM Judge"]
```

### Chunking & Retrieval Ablation (`K = 10`)

Measured on this repository via `benchmarks/EVALUATION_REPORT.md` and `benchmarks/latest_eval.json`:

| Strategy | Chunks | Recall@5 | Recall@10 | MRR@10 | NDCG@10 | MAP@10 | Symbol Recall@10 | Hit@5 | p50 Latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed-Window (1200c) + 2-Way RRF | 1,300 | 0.938 | 0.938 | 0.635 | 0.697 | 0.589 | 0.000 | 1.000 | 375.32 ms |
| Tree-sitter AST + Dense Vector | 872 | 0.729 | 0.854 | 0.729 | 0.709 | 0.627 | 0.490 | 0.812 | 16.87 ms |
| Tree-sitter AST + BM25 Lexical | 872 | 0.812 | 0.906 | 0.811 | 0.788 | 0.716 | 0.771 | 0.938 | 194.67 ms |
| Tree-sitter AST + 2-Way RRF | 872 | **0.938** | **0.938** | **0.830** | **0.816** | **0.748** | 0.583 | **1.000** | 215.87 ms |
| **NexusRAG (AST + 3-Way RRF + Graph)** | 872 | 0.875 | **0.938** | 0.792 | 0.798 | 0.729 | **0.740** | 0.938 | 218.88 ms |

**Key Takeaways:**
- **AST vs. Fixed-Window**: Tree-sitter AST chunking cuts chunk count by **32.9%** (`872` vs `1,300`), lowers p50 retrieval latency by **42.5%** (`215.87 ms` vs `375.32 ms`), and improves **MRR@10 by +30.7%** (`0.635 → 0.830`) and **NDCG@10 by +17.1%** (`0.697 → 0.816`).
- **Hybrid Fusion vs. Single Signal**: 2-Way RRF beats Dense-only (`+13.9%` MRR@10, `+18.8%` Hit@5) and BM25-only (`+12.6%` Recall@5).
- **Graph Expansion Impact**: Adding Neo4j 3-Way graph traversal boosts **Symbol Recall@10 by +26.8%** (`0.583 → 0.740`) over 2-Way RRF while achieving **93.8% Context Recall** and **91.7% Symbol Grounding Coverage** by pulling in callers, callees, and imported definitions across modules.

### Multi-Framework Evaluation Summary (3-Way Hybrid)

| Framework | Mode | Measured Results |
| --- | --- | --- |
| **IR / BEIR** | `exact-ground-truth` | Recall@10 = `0.938`, MRR = `0.792`, NDCG@10 = `0.798`, Hit@10 = `1.000`, Symbol Recall = `0.740` |
| **RAGAS** | `structural-ground-truth` | Context Precision = `0.771`, Context Recall = `0.938`, Symbol Grounding = `0.917` |
| **DeepEval** | `structural-ground-truth` | Contextual Precision = `0.771`, Contextual Recall = `0.938`, Top-1 Hit = `0.688` |
| **NexusRAG Native Judge** | `live-llm` (when keyed) | Scores `faithfulness` & `relevance` (`0.0–1.0`) per query in `/evaluations` |

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend & Edge API | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS, D3 Force |
| AI & Retrieval Service | FastAPI, Python 3.11+, `uv`, `tiktoken` |
| Monorepo & Build | pnpm workspaces + Turborepo |
| Relational Store | PostgreSQL 16 + Prisma ORM |
| Cache, Sessions & Queue | Redis 7 + BullMQ (Node producer + custom Python Lua consumer) |
| AST Code Parsing | `tree-sitter` + `tree-sitter-language-pack` (50+ extensions) |
| Vector Search | Qdrant (cosine distance, verified keyword payload indexes) |
| Lexical Search | Elasticsearch 8 (`code_shingles` `word_delimiter_graph` + BM25) |
| Code Graph | Neo4j 5 (`Symbol` nodes, `CALLS` / `IMPORTS` / `CONTAINS` edges) |
| Object Storage | Cloudflare R2 or MinIO / S3-compatible storage |
| CI & Quality | GitHub Actions (ESLint, `tsc`, `ruff`, `pytest`, `node --test`, `next build`) |

---

## Repository Layout

```text
nexusrag/
├── apps/
│   ├── web/                # Next.js app: workspace, chat, code graph, evaluations UI & API
│   ├── worker/             # BullMQ TypeScript worker: streaming GitHub archives -> R2/S3
│   └── ai-service/         # FastAPI + Python queue consumer: Tree-sitter, Qdrant, ES, Neo4j, evals
├── packages/
│   ├── database/           # Prisma schema, migrations, shared root .env loader
│   ├── redis/              # Shared Redis client & blocking worker options
│   ├── queue/              # BullMQ queue names, job shapes, deterministic job IDs
│   ├── github/             # SSRF-hardened GitHub URL & commit archive validation
│   ├── storage/            # S3 / Cloudflare R2 / MinIO archive upload & deletion
│   ├── retrieval/          # Hybrid retrieval, RRF, and token-budgeted context (TS)
│   ├── search/             # Elasticsearch client & code_analyzer mapping
│   ├── graph/              # Neo4j driver, schema constraints, impact & snapshot queries
│   ├── ui/                 # Shared design tokens
│   ├── eslint-config/      # Shared ESLint flat configs
│   └── typescript-config/  # Shared tsconfig presets
├── benchmarks/             # Reproducible evaluation reports (latest_eval.json, EVALUATION_REPORT.md)
├── deploy/ec2/             # Production AWS EC2 t3.small stack (Compose, Caddyfile, guide)
├── docker/                 # Unified container entrypoint
├── scripts/                # Environment doctor (pnpm doctor / pnpm env:check)
├── Dockerfile              # Unified multi-stage container build
├── docker-compose.yml      # Local Postgres, Redis, Qdrant, Elasticsearch, Neo4j, MinIO
├── render.yaml             # Optional Render multi-service blueprint
└── .github/workflows/      # CI checks (ci.yml) + GHCR/EC2 auto-deploy (deploy-ec2.yml)
```

---

## Getting Started

### 1. Prerequisites

- Node.js 22+ and `pnpm`
- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- Docker & Docker Compose (or managed PostgreSQL, Redis, Qdrant, Elasticsearch, Neo4j, R2/S3)

### 2. Start Local Infrastructure (or Full Stack)

```bash
# Infrastructure only (PostgreSQL, Redis, Qdrant, Elasticsearch, Neo4j, MinIO):
docker compose up -d

# Or run the entire NexusRAG stack in Docker (infra + unified app container):
docker compose --profile full up -d --build

# Or run split app containers (web + worker + ai-api + ai-worker + infra):
docker compose --profile app up -d --build
```

You can also build and run the unified [Dockerfile](Dockerfile) standalone:

```bash
docker build -t nexusrag .
docker run --rm -p 3000:3000 -p 8000:8000 --env-file .env -e RUN_MIGRATIONS=true nexusrag
```

### 3. Install & Configure

```bash
pnpm install
pnpm ai:install
cp .env.example .env
```

Verify every configured credential and service connection with the built-in environment doctor:

```bash
pnpm env:check
```

### 4. Initialize Database & Run

```bash
pnpm db:generate
pnpm db:migrate

pnpm dev          # Next.js web app (:3000) + TypeScript ingestion worker
pnpm dev:ai       # FastAPI AI service (:8000)
pnpm ai:worker    # Python indexing queue consumer
```

---

## Deploying Online

NexusRAG runs in production with **Vercel** serving the Next.js frontend and edge APIs alongside a single **AWS EC2 `t3.small` (2 vCPU / 2 GiB RAM)** instance running the FastAPI AI service, workers, Elasticsearch, Redis, and Caddy (or all services on Render/Railway via [render.yaml](render.yaml)).

```mermaid
flowchart LR
    Users["Developers"] --> Web["Next.js Web + API (Vercel)"]
    Web --> PG[("Neon PostgreSQL")]
    Web -->|"RESP + Auth :6379"| Redis[("Redis 7 Alpine (EC2, 64m cap)")]
    Web -->|"HTTP/HTTPS + INTERNAL_API_KEY"| Caddy["Caddy Proxy :80/:443 (EC2)"]

    subgraph EC2["AWS EC2 t3.small (2 vCPU / 2 GiB RAM)"]
        Caddy --> Backend["FastAPI AI Service (384m cap)"]
        Redis --> TSWorker["TS Ingestion Worker (192m cap)"]
        Redis --> PyWorker["Python AI Worker (320m cap)"]
        Backend --> ES[("Elasticsearch 8.15 (1024m cap / 512m heap)")]
        PyWorker --> ES
    end

    TSWorker --> R2[("Cloudflare R2 / S3")]
    PyWorker --> R2
    PyWorker --> Qdrant[("Qdrant Cloud Free")]
    PyWorker --> Neo4j[("Neo4j AuraDB Free")]
    Backend --> Qdrant
    Backend --> Neo4j
    PyWorker -->|"APP_URL + Bearer INTERNAL_API_KEY"| Web
```

### Required Production Wiring

1. **Web (`apps/web` — Vercel or `apps/web/Dockerfile`)**:
   - Set `APP_URL=https://your-web-domain.com` (and update your GitHub OAuth callback URL to `${APP_URL}/api/auth/github/callback`).
   - Set `AI_SERVICE_URL=https://your-ai-service-domain.com` (trailing slashes are normalized; `BACKEND_URL` is also accepted).
   - Set `INTERNAL_API_KEY` (generate a 256-bit hex secret) so all Next.js ↔ AI-service calls carry `Authorization: Bearer <INTERNAL_API_KEY>`.
   - Run `pnpm db:deploy` once against production PostgreSQL to apply Prisma migrations.
2. **AI Service & Workers (`apps/ai-service/Dockerfile`, `apps/worker/Dockerfile`, or `render.yaml`)**:
   - Deploy `nexusrag-ai` (web service, health check `/health`), `nexusrag-ai-worker` (`uv run ai-service`), and `nexusrag-worker` (`node apps/worker/dist/index.js`) with the shared environment variables (`DATABASE_URL`, `REDIS_URL`, `QDRANT_*`, `ELASTICSEARCH_*`, `NEO4J_*`, `R2_*`/`S3_*`, `LLM_*`, `EMBEDDING_*`, `APP_URL`, `INTERNAL_API_KEY`).
   - When `INTERNAL_API_KEY` is set, `/ask`, `/judge`, `DELETE /repositories/{id}`, and `/api/internal/indexing-complete` all require Bearer authentication while `/health`, `/ready`, and `/api/status` remain open for platform health probes.
3. **AWS EC2 `t3.small` (2 vCPU / 2 GiB RAM) Production Deployment**:
   - See [deploy/ec2/README.md](deploy/ec2/README.md) for the single-EC2 stack (`FastAPI` + `ai-worker` + `worker` + private `Elasticsearch` + low-memory `Redis 7` + `Caddy`) paired with Vercel, Neon PostgreSQL, Qdrant Cloud Free, Neo4j AuraDB Free, and Cloudflare R2, plus automated GitHub Actions CI/CD via [deploy-ec2.yml](.github/workflows/deploy-ec2.yml).

---

## Scripts, Testing & CI

| Command | Purpose |
| --- | --- |
| `pnpm lint` / `pnpm check-types` | ESLint (`--max-warnings 0`) and TypeScript across all workspaces |
| `pnpm test` | Unit tests across `@repo/github`, `@repo/retrieval`, and `web` |
| `pnpm ai:lint` / `pnpm ai:test` | Python `ruff check` and `pytest` suite (`apps/ai-service`) |
| `pnpm ai:eval` | Run the multi-framework RAG ablation & evaluation suite (`--write` saves reports) |
| `pnpm test:ingestion` | Live archive streaming & Redis queue stats integration checks |
| `pnpm env:check` | Validate `.env` and probe Postgres, Redis, S3/R2, Qdrant, ES, Neo4j, AI service |
| `pnpm build` | Full Turborepo + Next.js production build |

---

## Security Architecture

- **CSRF Defense**: Origin validation with `Sec-Fetch-Site` and `Referer` fallbacks on all state-changing routes, paired with `SameSite=Lax`.
- **Session & Credential Hardening**: Argon2id password hashing, 256-bit session tokens hashed with SHA-256 at rest in Redis (`httpOnly`), and timing-safe token comparisons (`crypto.timingSafeEqual` / `hmac.compare_digest`).
- **Rate Limiting & Idempotency**: Redis fixed-window rate limits per IP and per account; `Idempotency-Key` response caching on repository ingestion.
- **SSRF & Archive Isolation**: Strict `github.com` HTTPS-only URL parser rejecting traversal/reserved routes, streaming byte-cap enforcement (`512 MB`), and archive member path sanitization before parsing.
- **Tenant Ownership**: `/api/ask`, `/api/graph`, `/api/repositories`, and `/api/evaluations/*` always resolve repository access from the authenticated session in PostgreSQL—never trusting caller-supplied ownership.

---

## License

MIT
