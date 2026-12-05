"""Curated ground-truth codebase QA benchmark targeting the NexusRAG repository."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EvalCase:
    id: str
    category: str
    question: str
    expected_paths: tuple[str, ...]
    expected_symbols: tuple[str, ...] = ()


BENCHMARK_CASES: tuple[EvalCase, ...] = (
    EvalCase(
        id="auth-session",
        category="security",
        question="How are user sessions created and hashed at rest in Redis?",
        expected_paths=("apps/web/lib/auth/session.ts", "apps/web/app/api/auth/login/route.ts"),
        expected_symbols=("createSession",),
    ),
    EvalCase(
        id="csrf-origin",
        category="security",
        question=(
            "Where does rejectCrossOrigin enforce CSRF protection "
            "using Origin and Sec-Fetch-Site?"
        ),
        expected_paths=("apps/web/lib/security/csrf.ts",),
        expected_symbols=("rejectCrossOrigin", "checkCsrf"),
    ),
    EvalCase(
        id="rate-limit",
        category="security",
        question="How does Redis fixed-window checkRateLimit throttle login and ask routes?",
        expected_paths=("apps/web/lib/security/rate-limit.ts",),
        expected_symbols=("checkRateLimit", "RATE_LIMITS"),
    ),
    EvalCase(
        id="ssrf-github-url",
        category="ingestion",
        question="How is parseGitHubRepositoryUrl hardened against SSRF and invalid archive paths?",
        expected_paths=("packages/github/src/url.ts",),
        expected_symbols=("parseGitHubRepositoryUrl", "buildArchiveUrl"),
    ),
    EvalCase(
        id="streaming-download-cap",
        category="ingestion",
        question=(
            "How does downloadArchive enforce MAX_ARCHIVE_BYTES "
            "when content-length is missing?"
        ),
        expected_paths=("apps/worker/src/download.ts", "apps/worker/src/ingest.ts"),
        expected_symbols=("downloadArchive", "ingestRepository"),
    ),
    EvalCase(
        id="bullmq-python-protocol",
        category="queue",
        question=(
            "How does the Python BullQueue consumer atomically reserve "
            "and fail jobs in Redis?"
        ),
        expected_paths=(
            "apps/ai-service/src/ai_service/bullmq/protocol.py",
            "apps/ai-service/src/ai_service/bullmq/consumer.py",
        ),
        expected_symbols=("BullQueue", "QueueKeys"),
    ),
    EvalCase(
        id="treesitter-chunker",
        category="parsing",
        question=(
            "How does chunk_file split source code along Tree-sitter definitions "
            "and handle oversized blocks?"
        ),
        expected_paths=("apps/ai-service/src/ai_service/parsing/chunker.py",),
        expected_symbols=("chunk_file", "_split_oversized"),
    ),
    EvalCase(
        id="qdrant-payload-indexes",
        category="vectors",
        question=(
            "Why and how does ensure_payload_indexes create keyword indexes "
            "on repositoryId in Qdrant?"
        ),
        expected_paths=("apps/ai-service/src/ai_service/storage/vectors.py",),
        expected_symbols=("ensure_payload_indexes", "ensure_collection"),
    ),
    EvalCase(
        id="elasticsearch-code-analyzer",
        category="lexical",
        question=(
            "How does code_shingles in INDEX_SETTINGS tokenize camelCase "
            "and snake_case identifiers?"
        ),
        expected_paths=(
            "apps/ai-service/src/ai_service/storage/lexical.py",
            "packages/search/src/client.ts",
        ),
        expected_symbols=("search_chunks", "index_chunks"),
    ),
    EvalCase(
        id="neo4j-graph-traversal",
        category="graph",
        question=(
            "How are CALLS and IMPORTS edges built and traversed in Neo4j "
            "for symbol dependents?"
        ),
        expected_paths=(
            "apps/ai-service/src/ai_service/graphing/core.py",
            "apps/ai-service/src/ai_service/storage/graph_store.py",
            "packages/graph/src/schema.ts",
        ),
        expected_symbols=("build_graph", "search_related_symbols", "findDependents"),
    ),
    EvalCase(
        id="rrf-hybrid-fusion",
        category="retrieval",
        question=(
            "How does reciprocal_rank_fusion combine vector, lexical, and graph hits "
            "and deduplicate overlapping chunks?"
        ),
        expected_paths=(
            "apps/ai-service/src/ai_service/retrieval.py",
            "packages/retrieval/src/fusion.ts",
        ),
        expected_symbols=("reciprocal_rank_fusion", "deduplicate_by_proximity"),
    ),
    EvalCase(
        id="grounded-answering-judge",
        category="rag",
        question=(
            "How does generate_answer enforce citations and how does _parse_judge_json "
            "recover truncated scores?"
        ),
        expected_paths=("apps/ai-service/src/ai_service/answering.py",),
        expected_symbols=("generate_answer", "_parse_judge_json", "judge_answer"),
    ),
    EvalCase(
        id="ask-proxy-telemetry",
        category="api",
        question=(
            "How does POST /api/ask enforce repository ownership and persist "
            "QueryLog telemetry?"
        ),
        expected_paths=("apps/web/app/api/ask/route.ts",),
        expected_symbols=("POST", "buildTrace", "recordQuery"),
    ),
    EvalCase(
        id="evaluation-metrics",
        category="evaluations",
        question="How are document-level Recall@K, Precision@K, MRR, and NDCG@K computed?",
        expected_paths=("apps/web/lib/evaluations/metrics.ts",),
        expected_symbols=("computeRetrievalMetrics", "computeNdcgAtK"),
    ),
    EvalCase(
        id="archive-path-traversal",
        category="security",
        question=(
            "How does _clean_path strip GitHub tarball root directories "
            "while blocking path traversal?"
        ),
        expected_paths=("apps/ai-service/src/ai_service/storage/snapshots.py",),
        expected_symbols=("_clean_path", "iter_archive_files"),
    ),
    EvalCase(
        id="indexing-completion-callback",
        category="pipeline",
        question=(
            "How does report_completion notify /api/internal/indexing-complete "
            "to transition a repo from INDEXING to READY?"
        ),
        expected_paths=(
            "apps/ai-service/src/ai_service/worker.py",
            "apps/web/app/api/internal/indexing-complete/route.ts",
        ),
        expected_symbols=("report_completion", "POST"),
    ),
)
