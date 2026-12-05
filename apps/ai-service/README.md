# NexusRAG AI Service

The code-understanding, retrieval, and evaluation service for NexusRAG. It owns Tree-sitter AST parsing, code-aware chunking, embeddings, Qdrant vector indexing, Elasticsearch BM25 indexing, Neo4j symbol-graph construction, 3-way hybrid retrieval, grounded answering, and LLM-as-a-judge evaluation.

```mermaid
flowchart LR
    Queue["Redis BullMQ (repository-indexing)"] --> Worker["ai-service worker"]
    Store[("R2 / S3 Archive")] --> Worker
    Worker --> TreeSitter["Tree-sitter AST Chunker"]
    TreeSitter --> Qdrant[("Qdrant Vectors")]
    TreeSitter --> ES[("Elasticsearch BM25")]
    TreeSitter --> Neo4j[("Neo4j Symbol Graph")]

    Web["Next.js /api/ask"] --> FastAPI["FastAPI (:8000)"]
    FastAPI --> Qdrant
    FastAPI --> ES
    FastAPI --> Neo4j
    FastAPI --> LLM["OpenAI-compatible LLM"]
```

## Endpoints (`src/ai_service/main.py`)

- `GET /health` — liveness probe (never touches external stores)
- `GET /ready` — readiness probe reporting Redis BullMQ queue stats
- `POST /ask` — 3-way hybrid retrieval (Qdrant + Elasticsearch + Neo4j) with RRF (`k=60`), token-budgeted context construction, and cited LLM answer generation
- `POST /judge` — model-judged `faithfulness` and `relevance` scoring with JSON recovery
- `DELETE /repositories/{repository_id}` — best-effort cleanup across Qdrant, Elasticsearch, and Neo4j

## Running

```bash
# from the repo root
pnpm ai:install     # uv sync
pnpm ai:test        # pytest
pnpm ai:lint        # ruff check
pnpm ai:eval        # multi-framework evaluation & ablation suite
pnpm dev:ai         # FastAPI on :8000
pnpm ai:worker      # BullMQ queue consumer
```

Configuration is loaded from the monorepo-root `.env` via `src/ai_service/config.py`.

## Layout

```text
src/ai_service/
├── main.py              # FastAPI: /health, /ready, /ask, /judge, /repositories/{id}
├── worker.py            # BullMQ queue consumer + indexing-complete callback
├── config.py            # Pydantic settings reading root .env
├── ai.py                # OpenAI-compatible chat + batched embeddings (+ deterministic fallback)
├── pipeline.py          # Snapshot -> AST chunks -> Qdrant + ES + Neo4j
├── retrieval.py         # 3-way hybrid retrieval, RRF (k=60), proximity dedup, symbol preference
├── answering.py         # Token-budgeted prompt builder, cited answers, LLM judge
├── bullmq/
│   ├── protocol.py      # Atomic Lua scripts for BullMQ Redis wire format
│   └── consumer.py      # BullQueue reserve / complete / fail with exponential backoff
├── parsing/
│   ├── languages.py     # 50+ extensions -> Tree-sitter grammars + path filtering
│   └── chunker.py       # Code-aware AST chunking with import metadata
├── graphing/
│   └── core.py          # Symbol nodes and CALLS / IMPORTS / CONTAINS inference
├── evals/
│   ├── dataset.py       # 16-query ground-truth codebase QA benchmark
│   ├── metrics.py       # Recall@K, Precision@K, MRR, NDCG@K, MAP@K, HitRate@K
│   ├── frameworks.py    # IR/BEIR, RAGAS, DeepEval, and Native Judge adapters
│   └── runner.py        # Chunking & retrieval ablation runner
└── storage/
    ├── snapshots.py     # Streaming tar.gz reader with path-traversal protection
    ├── vectors.py       # Qdrant collection + keyword payload index verification
    ├── lexical.py       # Elasticsearch code_analyzer (code_shingles) + multi_match BM25
    └── graph_store.py   # Batched Neo4j MERGE + multi-hop symbol traversal
```
