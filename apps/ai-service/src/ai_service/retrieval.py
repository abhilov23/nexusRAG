"""Retrieval service: Qdrant vector search + Elasticsearch BM25 + Neo4j code graph + RRF fusion.

Mirrors packages/retrieval on the TypeScript side. Both sides share the same
Reciprocal Rank Fusion constant (k=60), proximity deduplication, and named-symbol
tie-breaking rules so rankings never drift apart.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from qdrant_client import QdrantClient

from ai_service.config import Settings
from ai_service.graphing import GraphBuild

logger = logging.getLogger(__name__)

# Matches RRF_K in packages/retrieval/src/types.ts.
RRF_K = 60

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "where",
        "when", "which", "how", "does", "do", "is", "are", "was", "were", "can",
        "could", "would", "should", "into", "about", "using", "used", "have",
        "has", "had", "explain", "trace", "show", "find", "happens", "called",
        "between", "files", "code", "work", "works",
    }
)


@dataclass
class RetrievedChunk:
    repository_id: str
    commit_sha: str
    path: str
    language: str
    symbol: str | None
    kind: str
    start_line: int
    end_line: int
    content: str
    score: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)


@dataclass
class RetrievalOutcome:
    """Chunks plus the counters and timings the trace view needs.

    The counters are deliberately measured inside the retriever: reconstructing
    them from the returned chunks would hide the hits that fusion dropped.
    """

    chunks: list[RetrievedChunk]
    vector_hits: int = 0
    lexical_hits: int = 0
    graph_hits: int = 0
    fused: int = 0
    deduped: int = 0
    vector_ms: float = 0.0
    lexical_ms: float = 0.0
    graph_ms: float = 0.0
    fusion_ms: float = 0.0


def tokenize_code(text: str) -> list[str]:
    """Tokenize code/query text, splitting camelCase and snake_case identifiers."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        lower = raw.lower()
        if len(lower) > 1:
            tokens.append(lower)
        camel_parts = _CAMEL_SPLIT_RE.sub(" ", raw).split()
        for part in camel_parts:
            for sub in part.split("_"):
                sub_lower = sub.lower()
                if len(sub_lower) > 1 and sub_lower != lower:
                    tokens.append(sub_lower)
    return tokens


def extract_query_identifiers(question: str) -> list[str]:
    """Extract likely symbol/path terms from a natural-language or code query."""
    candidates: list[str] = []
    seen: set[str] = set()
    for raw in _TOKEN_RE.findall(question):
        lower = raw.lower()
        if len(raw) < 2 or lower in _STOPWORDS:
            continue
        if lower not in seen:
            seen.add(lower)
            candidates.append(raw)
        for part in _CAMEL_SPLIT_RE.sub(" ", raw).split():
            for sub in part.split("_"):
                sub_lower = sub.lower()
                if len(sub_lower) >= 3 and sub_lower not in _STOPWORDS and sub_lower not in seen:
                    seen.add(sub_lower)
                    candidates.append(sub)
    return candidates


def reciprocal_rank_fusion(
    ranked: dict[str, list[tuple[RetrievedChunk, float]]],
    k: int = RRF_K,
    weights: dict[str, float] | None = None,
) -> list[RetrievedChunk]:
    """Fuse ranked lists by position rather than by score.

    A cosine similarity, BM25 score, and graph proximity score are not on a
    common scale; combining them by value would let whichever produces larger
    numbers dominate. Rank positions are commensurable, so RRF needs no normalisation.
    """
    merged: dict[tuple, RetrievedChunk] = {}

    for retriever, hits in ranked.items():
        weight = (weights or {}).get(retriever, 1.0)
        for rank, (chunk, _score) in enumerate(hits, start=1):
            contribution = weight / (k + rank)
            key = (
                chunk.repository_id,
                chunk.commit_sha,
                chunk.path,
                chunk.start_line,
                chunk.symbol or "",
            )
            if key in merged:
                existing = merged[key]
                existing.ranks[retriever] = rank
                existing.score += contribution
                continue

            merged[key] = RetrievedChunk(
                repository_id=chunk.repository_id,
                commit_sha=chunk.commit_sha,
                path=chunk.path,
                language=chunk.language,
                symbol=chunk.symbol,
                kind=chunk.kind,
                start_line=chunk.start_line,
                end_line=chunk.end_line,
                content=chunk.content,
                score=contribution,
                ranks={retriever: rank},
            )

    return sorted(merged.values(), key=lambda c: (-c.score, c.path))


def deduplicate_by_proximity(
    results: list[RetrievedChunk], tolerance_lines: int = 3
) -> list[RetrievedChunk]:
    """Collapse overlapping chunks at adjacent line offsets in the same file."""
    by_file: dict[tuple[str, str], list[RetrievedChunk]] = {}
    kept: list[RetrievedChunk] = []

    for chunk in results:
        file_key = (chunk.repository_id, chunk.path)
        siblings = by_file.setdefault(file_key, [])
        if any(abs(other.start_line - chunk.start_line) <= tolerance_lines for other in siblings):
            continue
        siblings.append(chunk)
        kept.append(chunk)

    return kept


def prefer_named_symbols(results: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Nudge named symbols above anonymous blocks without inverting real score gaps."""
    if not results:
        return results
    bonus = results[0].score * 0.02
    adjusted = [
        RetrievedChunk(
            repository_id=c.repository_id,
            commit_sha=c.commit_sha,
            path=c.path,
            language=c.language,
            symbol=c.symbol,
            kind=c.kind,
            start_line=c.start_line,
            end_line=c.end_line,
            content=c.content,
            score=c.score + (bonus if c.symbol else 0.0),
            ranks=dict(c.ranks),
        )
        for c in results
    ]
    return sorted(adjusted, key=lambda c: (-c.score, c.path))


def _from_payload(payload: dict[str, Any]) -> RetrievedChunk:
    return RetrievedChunk(
        repository_id=str(payload.get("repositoryId", "")),
        commit_sha=str(payload.get("commitSha", "")),
        path=str(payload.get("path", "")),
        language=str(payload.get("language", "")),
        symbol=payload.get("symbol"),
        kind=str(payload.get("kind", "block")),
        start_line=int(payload.get("startLine", 0)),
        end_line=int(payload.get("endLine", 0)),
        content=str(payload.get("content", "")),
    )


def vector_search(
    client: QdrantClient,
    collection: str,
    vector: list[float],
    repository_ids: list[str],
    limit: int = 60,
) -> list[tuple[RetrievedChunk, float]]:
    from qdrant_client import models

    if not repository_ids or not client.collection_exists(collection):
        return []

    points = client.query_points(
        collection_name=collection,
        query=vector,
        limit=limit,
        query_filter=models.Filter(
            must=[
                models.FieldCondition(
                    key="repositoryId",
                    match=models.MatchAny(any=repository_ids),
                )
            ]
        ),
        with_payload=True,
    ).points

    return [(_from_payload(p.payload or {}), float(p.score)) for p in points]


def lexical_search_es(
    settings: Settings,
    query: str,
    repository_ids: list[str],
    limit: int = 60,
) -> list[tuple[RetrievedChunk, float]]:
    """Run real BM25 multi_match search against Elasticsearch."""
    from ai_service.storage.lexical import build_client, search_chunks

    client = build_client(settings)
    try:
        hits = search_chunks(client, query, repository_ids, limit=limit)
    finally:
        if hasattr(client, "close"):
            client.close()
    return [(_from_payload(source), score) for source, score in hits]


def lexical_search(
    chunks_by_repo: dict[str, list[dict[str, Any]]],
    query: str,
    repository_ids: list[str],
    limit: int = 60,
) -> list[tuple[RetrievedChunk, float]]:
    """In-memory BM25 over already-indexed chunks with code-aware tokenization.

    Used when Elasticsearch is unconfigured/unreachable or during offline evals.
    """
    terms = tokenize_code(query)
    if not terms:
        return []
    unique_terms = list(dict.fromkeys(terms))

    documents: list[tuple[dict[str, Any], int, dict[str, int]]] = []
    for repository_id in repository_ids:
        for payload in chunks_by_repo.get(repository_id, []):
            path_text = str(payload.get("path", ""))
            symbol_text = str(payload.get("symbol") or "")
            content_text = str(payload.get("content", ""))
            # Weight symbol and path tokens higher than body occurrences.
            doc_tokens = (
                tokenize_code(symbol_text) * 3
                + tokenize_code(path_text) * 2
                + tokenize_code(content_text)
            )
            if not doc_tokens:
                continue
            counts: dict[str, int] = defaultdict(int)
            for tok in doc_tokens:
                counts[tok] += 1
            terms_found = {t: counts[t] for t in unique_terms if counts.get(t, 0) > 0}
            if terms_found:
                documents.append((payload, len(doc_tokens), terms_found))

    if not documents:
        return []

    k1, b = 1.5, 0.75
    avg_length = sum(length for _, length, _ in documents) / len(documents) or 1.0

    scored: list[tuple[RetrievedChunk, float]] = []
    for payload, length, terms_found in documents:
        score = 0.0
        for term, frequency in terms_found.items():
            containing = sum(1 for _, _, tf in documents if term in tf)
            idf = math.log(1 + (len(documents) - containing + 0.5) / (containing + 0.5))
            norm = frequency * (k1 + 1) / (
                frequency + k1 * (1 - b + (b * length) / avg_length)
            )
            score += idf * norm
        scored.append((_from_payload(payload), score))

    scored.sort(key=lambda item: -item[1])
    return scored[:limit]


_GENERIC_SYMBOLS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "main", "init", "index", "run", "test"}
)


def graph_search_in_memory(
    graph_by_repo: dict[str, GraphBuild],
    chunks_by_repo: dict[str, list[dict[str, Any]]],
    query: str,
    seed_chunks: list[RetrievedChunk],
    repository_ids: list[str],
    limit: int = 20,
) -> list[tuple[RetrievedChunk, float]]:
    """Expand exact query identifiers and top retrieved symbols across the code graph."""
    raw_terms = [
        t.lower()
        for t in extract_query_identifiers(query)
        if len(t) >= 4 and t.lower() not in _GENERIC_SYMBOLS
    ]
    # Prefer specific/code-shaped identifiers first.
    terms = sorted(set(raw_terms), key=lambda t: (-len(t), t))[:10]
    seed_symbols = {
        chunk.symbol.lower()
        for chunk in seed_chunks[:4]
        if chunk.symbol
        and len(chunk.symbol) >= 4
        and chunk.symbol.lower() not in _GENERIC_SYMBOLS
    }
    if not terms and not seed_symbols:
        return []

    chunk_lookup: dict[tuple[str, str, str], dict[str, Any]] = {}
    for repo_id in repository_ids:
        for payload in chunks_by_repo.get(repo_id, []):
            sym = str(payload.get("symbol") or payload.get("path") or "")
            key = (repo_id, str(payload.get("path", "")), sym)
            chunk_lookup.setdefault(key, payload)

    scores: dict[tuple[str, str, str], float] = defaultdict(float)

    for repo_id in repository_ids:
        build = graph_by_repo.get(repo_id)
        if not build:
            continue

        adj: dict[str, list[tuple[str, str]]] = defaultdict(list)
        node_by_key = {node.key: node for node in build.nodes}
        for edge in build.edges:
            adj[edge.from_key].append((edge.to_key, edge.type))
            adj[edge.to_key].append((edge.from_key, edge.type))

        for node in build.nodes:
            if node.kind == "FILE":
                continue
            name_lower = node.name.lower()
            if name_lower in _GENERIC_SYMBOLS:
                continue
            name_tokens = set(tokenize_code(node.name))
            exact_query_match = name_lower in terms
            token_overlap = len(name_tokens & set(terms))
            seed_match = name_lower in seed_symbols

            if not (exact_query_match or token_overlap > 0 or seed_match):
                continue

            if exact_query_match:
                base_score = 3.0
            elif token_overlap:
                base_score = 1.5 * token_overlap
            else:
                base_score = 0.9
            scores[(repo_id, node.path, node.name)] += base_score

            # Expand 1-hop structural neighbors (callers, callees, imported definitions).
            for neighbor_key, edge_type in adj.get(node.key, []):
                neighbor = node_by_key.get(neighbor_key)
                if neighbor is None or neighbor.kind == "FILE":
                    continue
                edge_weight = 1.0 if edge_type in ("IMPORTS", "CALLS") else 0.5
                scores[(repo_id, neighbor.path, neighbor.name)] += base_score * 0.4 * edge_weight

    ranked: list[tuple[RetrievedChunk, float]] = []
    for key, score in sorted(scores.items(), key=lambda kv: -kv[1]):
        payload = chunk_lookup.get(key)
        if payload is None:
            continue
        ranked.append((_from_payload(payload), score))
        if len(ranked) >= limit:
            break
    return ranked


def graph_search_neo4j(
    settings: Settings,
    client: QdrantClient,
    collection: str,
    query: str,
    seed_chunks: list[RetrievedChunk],
    repository_ids: list[str],
    limit: int = 40,
) -> list[tuple[RetrievedChunk, float]]:
    """Expand seed symbols via Neo4j traversal and hydrate chunks from Qdrant."""
    from qdrant_client import models

    from ai_service.storage.graph_store import build_driver, search_related_symbols

    if not settings.neo4j_uri or not repository_ids:
        return []

    seed_names = extract_query_identifiers(query)
    for chunk in seed_chunks[:6]:
        if chunk.symbol and chunk.symbol not in seed_names:
            seed_names.append(chunk.symbol)
    if not seed_names:
        return []

    driver = build_driver(settings)
    try:
        rows = search_related_symbols(
            driver, repository_ids, seed_names, max_depth=2, limit=limit
        )
    finally:
        driver.close()

    if not rows or not client.collection_exists(collection):
        return []

    # Hydrate chunk contents from Qdrant using the paths returned by Neo4j.
    target_paths = list({str(r["path"]) for r in rows if r.get("path")})[:limit]
    if not target_paths:
        return []

    points, _ = client.scroll(
        collection_name=collection,
        scroll_filter=models.Filter(
            must=[
                models.FieldCondition(
                    key="repositoryId",
                    match=models.MatchAny(any=repository_ids),
                ),
                models.FieldCondition(
                    key="path",
                    match=models.MatchAny(any=target_paths),
                ),
            ]
        ),
        limit=limit * 2,
        with_payload=True,
        with_vectors=False,
    )

    by_path_symbol: dict[tuple[str, str, str], dict[str, Any]] = {}
    by_path: dict[tuple[str, str], dict[str, Any]] = {}
    for p in points:
        payload = p.payload or {}
        repo = str(payload.get("repositoryId", ""))
        path = str(payload.get("path", ""))
        sym = str(payload.get("symbol") or "")
        by_path_symbol.setdefault((repo, path, sym), payload)
        by_path.setdefault((repo, path), payload)

    hits: list[tuple[RetrievedChunk, float]] = []
    seen: set[tuple[str, str, int]] = set()
    for row in rows:
        repo = str(row.get("repositoryId", ""))
        path = str(row.get("path", ""))
        name = str(row.get("name", ""))
        depth = int(row.get("depth") or 0)
        payload = by_path_symbol.get((repo, path, name)) or by_path.get((repo, path))
        if not payload:
            continue
        chunk = _from_payload(payload)
        dedup_key = (chunk.repository_id, chunk.path, chunk.start_line)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        hits.append((chunk, 1.0 / (1.0 + depth)))
        if len(hits) >= limit:
            break
    return hits


def hybrid_retrieve_with_stats(
    *,
    settings: Settings,
    question: str,
    repository_ids: list[str],
    embedding: list[float],
    client: QdrantClient,
    chunks_by_repo: dict[str, list[dict[str, Any]]] | None = None,
    graph_by_repo: dict[str, GraphBuild] | None = None,
    limit: int = 12,
) -> RetrievalOutcome:
    """Vector + lexical + graph, RRF-fused, deduplicated, with trace counters."""
    vector_hits: list[tuple[RetrievedChunk, float]] = []
    vector_started = time.perf_counter()
    try:
        vector_hits = vector_search(
            client,
            settings.qdrant_collection,
            embedding,
            repository_ids,
        )
    except Exception as error:  # noqa: BLE001 - degrade rather than fail the question
        logger.warning("vector search unavailable: %s", error)
    vector_ms = (time.perf_counter() - vector_started) * 1000

    lexical_hits: list[tuple[RetrievedChunk, float]] = []
    lexical_started = time.perf_counter()
    if settings.elasticsearch_url:
        try:
            lexical_hits = lexical_search_es(settings, question, repository_ids)
        except Exception as error:  # noqa: BLE001
            logger.warning("elasticsearch search unavailable: %s", error)
    if not lexical_hits and chunks_by_repo:
        try:
            lexical_hits = lexical_search(chunks_by_repo, question, repository_ids)
        except Exception as error:  # noqa: BLE001
            logger.warning("in-memory lexical search unavailable: %s", error)
    lexical_ms = (time.perf_counter() - lexical_started) * 1000

    graph_hits: list[tuple[RetrievedChunk, float]] = []
    graph_started = time.perf_counter()
    seed_chunks = [c for c, _ in vector_hits[:6]] + [c for c, _ in lexical_hits[:6]]
    if graph_by_repo and chunks_by_repo:
        try:
            graph_hits = graph_search_in_memory(
                graph_by_repo,
                chunks_by_repo,
                question,
                seed_chunks,
                repository_ids,
            )
        except Exception as error:  # noqa: BLE001
            logger.warning("in-memory graph search unavailable: %s", error)
    elif settings.neo4j_uri:
        try:
            graph_hits = graph_search_neo4j(
                settings,
                client,
                settings.qdrant_collection,
                question,
                seed_chunks,
                repository_ids,
            )
        except Exception as error:  # noqa: BLE001
            logger.warning("neo4j graph search unavailable: %s", error)
    graph_ms = (time.perf_counter() - graph_started) * 1000

    fusion_started = time.perf_counter()
    ranked_lists: dict[str, list[tuple[RetrievedChunk, float]]] = {}
    if vector_hits:
        ranked_lists["vector"] = vector_hits
    if lexical_hits:
        ranked_lists["lexical"] = lexical_hits
    if graph_hits:
        ranked_lists["graph"] = graph_hits

    fused = reciprocal_rank_fusion(ranked_lists, weights={"graph": 0.35})
    deduped = prefer_named_symbols(deduplicate_by_proximity(fused))
    fusion_ms = (time.perf_counter() - fusion_started) * 1000

    return RetrievalOutcome(
        chunks=deduped[:limit],
        vector_hits=len(vector_hits),
        lexical_hits=len(lexical_hits),
        graph_hits=len(graph_hits),
        fused=len(fused),
        deduped=len(deduped),
        vector_ms=round(vector_ms, 2),
        lexical_ms=round(lexical_ms, 2),
        graph_ms=round(graph_ms, 2),
        fusion_ms=round(fusion_ms, 2),
    )


def hybrid_retrieve(
    *,
    settings: Settings,
    question: str,
    repository_ids: list[str],
    embedding: list[float],
    client: QdrantClient,
    chunks_by_repo: dict[str, list[dict[str, Any]]] | None = None,
    graph_by_repo: dict[str, GraphBuild] | None = None,
    limit: int = 12,
) -> list[RetrievedChunk]:
    """Backwards-compatible wrapper returning only the ranked chunks."""
    return hybrid_retrieve_with_stats(
        settings=settings,
        question=question,
        repository_ids=repository_ids,
        embedding=embedding,
        client=client,
        chunks_by_repo=chunks_by_repo,
        graph_by_repo=graph_by_repo,
        limit=limit,
    ).chunks
