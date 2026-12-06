"""Reproducible RAG evaluation & ablation benchmark runner.

Compares:
  1. Chunking strategies:
       - Fixed-size sliding-window character splitter (baseline)
       - Tree-sitter AST code-aware chunking (NexusRAG)
  2. Retrieval strategies (on Tree-sitter AST chunks):
       - Dense vector search (local 384-d subword-TFIDF projection, or live embeddings)
       - BM25 lexical search (code-aware camelCase/snake_case tokenizer)
       - 2-Way Hybrid RRF (Vector + BM25, k=60)
       - 3-Way Hybrid RRF (Vector + BM25 + AST Symbol Graph, k=60)
  3. Evaluation frameworks:
       - IR / BEIR metrics (Recall@5/10, Precision@10, MRR, NDCG@10, MAP@10, HitRate)
       - RAGAS (live when installed+keyed, structural ground-truth offline)
       - DeepEval (live when installed+keyed, structural ground-truth offline)
       - NexusRAG Native LLM Judge (live when --live and LLM_API_KEY configured)
"""

from __future__ import annotations

import hashlib
import math
import os
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient, models

from ai_service.ai import embed as live_embed
from ai_service.config import Settings, get_settings
from ai_service.evals.dataset import BENCHMARK_CASES, EvalCase
from ai_service.evals.frameworks import (
    CaseObservation,
    evaluate_deepeval,
    evaluate_ir,
    evaluate_native_judge,
    evaluate_ragas,
)
from ai_service.graphing import GraphBuild, build_graph
from ai_service.parsing import Chunk, chunk_file, is_ignored_path, language_for
from ai_service.retrieval import (
    RetrievedChunk,
    deduplicate_by_proximity,
    graph_search_in_memory,
    lexical_search,
    prefer_named_symbols,
    reciprocal_rank_fusion,
    tokenize_code,
    vector_search,
)

_PARENTS = Path(__file__).resolve().parents
REPO_ROOT = _PARENTS[5] if len(_PARENTS) > 5 else _PARENTS[-1]
SKIP_DIRS = {
    "node_modules",
    ".git",
    ".next",
    ".venv",
    "dist",
    "generated",
    ".turbo",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "benchmarks",
}
LOCAL_VECTOR_DIM = 384


def _local_subword_embed(text: str, dim: int = LOCAL_VECTOR_DIM) -> list[float]:
    """Deterministic local 384-d feature-hashed subword+trigram embedding.

    Used in offline benchmark runs so vector search carries real lexical/subword
    similarity without requiring external API keys.
    """
    vec = [0.0] * dim
    tokens = tokenize_code(text)
    features: list[str] = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append(f"3g:{tok[i : i + 3]}")
    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 1.5 if not feat.startswith("3g:") else 0.5
        vec[bucket] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def load_repository_files(root: Path = REPO_ROOT) -> list[tuple[str, bytes]]:
    files: list[tuple[str, bytes]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in SKIP_DIRS]
        for filename in sorted(filenames):
            path = Path(dirpath) / filename
            rel = path.relative_to(root).as_posix()
            if is_ignored_path(rel) or language_for(rel) is None:
                continue
            try:
                files.append((rel, path.read_bytes()))
            except OSError:
                continue
    return files


def fixed_window_chunk_files(
    files: list[tuple[str, bytes]],
    *,
    window_chars: int = 1200,
    overlap_chars: int = 200,
) -> list[Chunk]:
    """Naive fixed-size sliding-window character chunker baseline."""
    chunks: list[Chunk] = []
    step = max(200, window_chars - overlap_chars)
    for path, raw in files:
        language = language_for(path) or "text"
        text = raw.decode("utf-8", errors="replace")
        if not text.strip():
            continue
        for start in range(0, len(text), step):
            segment = text[start : start + window_chars]
            if not segment.strip():
                continue
            start_line = text[:start].count("\n") + 1
            end_line = start_line + segment.count("\n")
            chunks.append(
                Chunk(
                    path=path,
                    language=language,
                    content=segment,
                    start_line=start_line,
                    end_line=end_line,
                    symbol=None,
                    kind="window",
                    imports=(),
                )
            )
            if start + window_chars >= len(text):
                break
    return chunks


def ast_chunk_files(files: list[tuple[str, bytes]]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path, raw in files:
        parsed = chunk_file(path, raw)
        if not parsed.error:
            chunks.extend(parsed.chunks)
    return chunks


def _chunk_payload(chunk: Chunk, repository_id: str = "nexusrag") -> dict[str, Any]:
    return {
        "repositoryId": repository_id,
        "commitSha": "eval-head",
        "path": chunk.path,
        "language": chunk.language,
        "symbol": chunk.symbol,
        "kind": chunk.kind,
        "startLine": chunk.start_line,
        "endLine": chunk.end_line,
        "content": chunk.content,
        "imports": list(chunk.imports),
    }


def _build_qdrant_index(
    chunks: list[Chunk],
    *,
    collection: str,
    settings: Settings,
    live: bool,
) -> tuple[QdrantClient, int]:
    client = QdrantClient(":memory:")
    use_live_embed = bool(live and settings.resolved_embedding_api_key)
    dim = settings.embedding_dimensions if use_live_embed else LOCAL_VECTOR_DIM

    client.create_collection(
        collection_name=collection,
        vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
    )

    if use_live_embed:
        vectors: list[list[float]] = []
        batch_size = settings.embedding_batch_size
        for i in range(0, len(chunks), batch_size):
            batch = chunks[i : i + batch_size]
            vectors.extend(live_embed([c.to_embedding_text() for c in batch], settings))
    else:
        vectors = [_local_subword_embed(c.to_embedding_text(), dim) for c in chunks]

    points = [
        models.PointStruct(
            id=idx + 1,
            vector=vec,
            payload=_chunk_payload(chunk),
        )
        for idx, (chunk, vec) in enumerate(zip(chunks, vectors, strict=True))
    ]
    for i in range(0, len(points), 256):
        client.upsert(collection_name=collection, points=points[i : i + 256], wait=True)
    return client, dim


def _run_strategy(
    *,
    strategy: str,
    cases: Sequence[EvalCase],
    qdrant: QdrantClient,
    collection: str,
    dim: int,
    chunks_by_repo: dict[str, list[dict[str, Any]]],
    graph_by_repo: dict[str, GraphBuild],
    settings: Settings,
    live_embed_enabled: bool,
    k: int = 10,
) -> list[CaseObservation]:
    observations: list[CaseObservation] = []
    repo_ids = ["nexusrag"]

    for case in cases:
        t0 = time.perf_counter()
        vec_hits: list[tuple[RetrievedChunk, float]] = []
        lex_hits: list[tuple[RetrievedChunk, float]] = []
        gr_hits: list[tuple[RetrievedChunk, float]] = []

        if strategy in ("dense_vector", "hybrid_2way_rrf", "hybrid_3way_rrf"):
            q_vec = (
                live_embed([case.question], settings)[0]
                if live_embed_enabled
                else _local_subword_embed(case.question, dim)
            )
            vec_hits = vector_search(qdrant, collection, q_vec, repo_ids, limit=60)

        if strategy in ("bm25_lexical", "hybrid_2way_rrf", "hybrid_3way_rrf"):
            lex_hits = lexical_search(chunks_by_repo, case.question, repo_ids, limit=60)

        if strategy == "hybrid_3way_rrf":
            seeds = [c for c, _ in vec_hits[:6]] + [c for c, _ in lex_hits[:6]]
            gr_hits = graph_search_in_memory(
                graph_by_repo, chunks_by_repo, case.question, seeds, repo_ids, limit=40
            )

        ranked: dict[str, list[tuple[RetrievedChunk, float]]] = {}
        if vec_hits:
            ranked["vector"] = vec_hits
        if lex_hits:
            ranked["lexical"] = lex_hits
        if gr_hits:
            ranked["graph"] = gr_hits

        fused = reciprocal_rank_fusion(ranked, weights={"graph": 0.35})
        deduped = prefer_named_symbols(deduplicate_by_proximity(fused))[:k]
        elapsed_ms = (time.perf_counter() - t0) * 1000

        observations.append(
            CaseObservation(
                case=case,
                retrieved_paths=[c.path for c in deduped],
                retrieved_symbols=[c.symbol for c in deduped],
                contexts=[c.content for c in deduped],
                latency_ms=elapsed_ms,
            )
        )
    return observations


def run_benchmark(
    *,
    root: Path = REPO_ROOT,
    cases: Sequence[EvalCase] = BENCHMARK_CASES,
    k: int = 10,
    live: bool = False,
) -> dict[str, Any]:
    """Run the full chunking + retrieval + multi-framework evaluation suite."""
    settings = get_settings()
    live_embed_enabled = bool(live and settings.resolved_embedding_api_key)

    files = load_repository_files(root)

    t_chunk = time.perf_counter()
    ast_chunks = ast_chunk_files(files)
    ast_chunk_ms = round((time.perf_counter() - t_chunk) * 1000, 2)

    fixed_chunks = fixed_window_chunk_files(files)
    graph = build_graph(ast_chunks, "nexusrag", "eval-head")

    ast_payloads = {"nexusrag": [_chunk_payload(c) for c in ast_chunks]}
    fixed_payloads = {"nexusrag": [_chunk_payload(c) for c in fixed_chunks]}
    graph_by_repo = {"nexusrag": graph}

    ast_qdrant, ast_dim = _build_qdrant_index(
        ast_chunks, collection="eval_ast", settings=settings, live=live_embed_enabled
    )
    fixed_qdrant, fixed_dim = _build_qdrant_index(
        fixed_chunks, collection="eval_fixed", settings=settings, live=live_embed_enabled
    )

    configs: list[
        tuple[str, str, QdrantClient, str, int, dict[str, list[dict[str, Any]]]]
    ] = [
        (
            "fixed_window_hybrid_2way",
            "hybrid_2way_rrf",
            fixed_qdrant,
            "eval_fixed",
            fixed_dim,
            fixed_payloads,
        ),
        (
            "ast_dense_vector",
            "dense_vector",
            ast_qdrant,
            "eval_ast",
            ast_dim,
            ast_payloads,
        ),
        (
            "ast_bm25_lexical",
            "bm25_lexical",
            ast_qdrant,
            "eval_ast",
            ast_dim,
            ast_payloads,
        ),
        (
            "ast_hybrid_2way_rrf",
            "hybrid_2way_rrf",
            ast_qdrant,
            "eval_ast",
            ast_dim,
            ast_payloads,
        ),
        (
            "ast_hybrid_3way_rrf_graph",
            "hybrid_3way_rrf",
            ast_qdrant,
            "eval_ast",
            ast_dim,
            ast_payloads,
        ),
    ]

    strategies: dict[str, Any] = {}
    best_observations: list[CaseObservation] = []

    for label, strategy, client, collection, dim, payloads in configs:
        obs = _run_strategy(
            strategy=strategy,
            cases=cases,
            qdrant=client,
            collection=collection,
            dim=dim,
            chunks_by_repo=payloads,
            graph_by_repo=graph_by_repo,
            settings=settings,
            live_embed_enabled=live_embed_enabled,
            k=k,
        )
        strategies[label] = evaluate_ir(obs, k=k)
        if label == "ast_hybrid_3way_rrf_graph":
            best_observations = obs

    frameworks = {
        "ir_beir": evaluate_ir(best_observations, k=k),
        "ragas": evaluate_ragas(best_observations, settings, k=k, live=live),
        "deepeval": evaluate_deepeval(best_observations, settings, k=k, live=live),
        "native_judge": evaluate_native_judge(best_observations, settings, live=live),
    }

    return {
        "corpus": {
            "files": len(files),
            "ast_chunks": len(ast_chunks),
            "fixed_chunks": len(fixed_chunks),
            "ast_parse_ms": ast_chunk_ms,
            "graph_nodes": len(graph.nodes),
            "graph_edges": len(graph.edges),
            "benchmark_queries": len(cases),
            "embedding_mode": "live-openai" if live_embed_enabled else "offline-384d-subword-tfidf",
        },
        "strategies": strategies,
        "frameworks": frameworks,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    c = report["corpus"]
    lines = [
        "# NexusRAG Multi-Framework Evaluation Report",
        "",
        "## Corpus & Index Profile",
        "",
        f"- **Source files indexed**: {c['files']}",
        f"- **Tree-sitter AST chunks**: {c['ast_chunks']} (parsed in {c['ast_parse_ms']} ms)",
        f"- **Fixed-window baseline chunks**: {c['fixed_chunks']}",
        f"- **Code graph**: {c['graph_nodes']} symbol nodes, {c['graph_edges']} relationships",
        f"- **Benchmark queries**: {c['benchmark_queries']} ground-truth codebase questions",
        f"- **Embedding backend**: `{c['embedding_mode']}`",
        "",
        "## Chunking & Retrieval Ablation (IR / BEIR Metrics @ K=10)",
        "",
        (
            "| Strategy | Recall@5 | Recall@10 | Precision@10 | "
            "MRR@10 | NDCG@10 | MAP@10 | Hit@5 | p50 (ms) |"
        ),
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    labels = {
        "fixed_window_hybrid_2way": "Fixed-Window + 2-Way RRF",
        "ast_dense_vector": "Tree-sitter AST + Dense Vector",
        "ast_bm25_lexical": "Tree-sitter AST + BM25 Lexical",
        "ast_hybrid_2way_rrf": "Tree-sitter AST + 2-Way RRF",
        "ast_hybrid_3way_rrf_graph": "**NexusRAG (AST + 3-Way RRF + Graph)**",
    }
    for key, row in report["strategies"].items():
        lines.append(
            f"| {labels.get(key, key)} | {row['recall_at_5']:.3f} | {row['recall_at_10']:.3f} | "
            f"{row['precision_at_10']:.3f} | {row['mrr_at_10']:.3f} | {row['ndcg_at_10']:.3f} | "
            f"{row['map_at_10']:.3f} | {row['hit_rate_at_5']:.3f} | {row['p50_latency_ms']:.2f} |"
        )

    lines.extend(["", "## Multi-Framework Evaluation Summary (NexusRAG 3-Way Hybrid)", ""])
    fw = report["frameworks"]
    ir = fw["ir_beir"]
    ragas = fw["ragas"]
    deepeval = fw["deepeval"]
    judge = fw["native_judge"]

    lines.extend(
        [
            "| Framework | Mode | Key Metrics |",
            "| --- | --- | --- |",
            (
                f"| **IR / BEIR** | `{ir['mode']}` | Recall@10={ir['recall_at_10']:.3f}, "
                f"MRR={ir['mrr_at_10']:.3f}, NDCG@10={ir['ndcg_at_10']:.3f}, "
                f"Symbol Recall={ir['symbol_recall_at_10']:.3f} |"
            ),
            (
                f"| **RAGAS** | `{ragas['mode']}` | "
                f"Context Precision={ragas.get('context_precision', 0):.3f}, "
                f"Context Recall={ragas.get('context_recall', 0):.3f}, "
                f"Symbol Grounding="
                f"{ragas.get('symbol_grounding_coverage', ragas.get('faithfulness', 0)):.3f} |"
            ),
            (
                f"| **DeepEval** | `{deepeval['mode']}` | "
                f"Contextual Precision={deepeval.get('contextual_precision', 0):.3f}, "
                f"Contextual Recall={deepeval.get('contextual_recall', 0):.3f}, "
                f"Top-1 Hit={deepeval.get('top1_hit_accuracy', 0):.3f} |"
            ),
            (
                f"| **NexusRAG Native Judge** | `{judge['mode']}` | "
                f"Faithfulness={judge['faithfulness']}, Relevance={judge['relevance']} |"
            ),
            "",
        ]
    )
    return "\n".join(lines)
