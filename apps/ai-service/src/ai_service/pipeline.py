"""Index a snapshot into every store: vectors, lexical, and graph.

Order matters. Vectors are written first because they are the only store whose
absence makes the repository unsearchable; lexical and graph failures are logged
and skipped, leaving a weaker -- but working -- index rather than a job stuck in
FAILED.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field

from qdrant_client import QdrantClient

from ai_service.config import Settings
from ai_service.graphing import GraphAccumulator, GraphBuild, build_graph, summarise
from ai_service.parsing import Chunk, chunk_file, is_ignored_path
from ai_service.storage.lexical import INDEX_NAME
from ai_service.storage.lexical import delete_repository as delete_lexical
from ai_service.storage.lexical import ensure_index as ensure_lexical_index
from ai_service.storage.lexical import index_chunks as index_lexical
from ai_service.storage.vectors import delete_repository, ensure_collection, index_chunks

logger = logging.getLogger(__name__)


@dataclass
class IndexResult:
    repository_id: str
    commit_sha: str
    files_seen: int = 0
    files_parsed: int = 0
    files_skipped: int = 0
    chunks: int = 0
    vectors: int = 0
    lexical: int = 0
    graph: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    # Dominant chunk language, measured from what was actually indexed.
    primary_language: str | None = None

    def summary(self) -> str:
        return (
            f"{self.files_parsed}/{self.files_seen} files parsed, "
            f"{self.chunks} chunks, {self.vectors} vectors, "
            f"{self.lexical} lexical, graph {self.graph}"
        )


def chunk_snapshot(
    files: Iterable[tuple[str, bytes]], *, max_file_bytes: int = 2 * 1024 * 1024
) -> tuple[list[Chunk], IndexResult]:
    """Chunk every source file in a snapshot."""
    result = IndexResult(repository_id="", commit_sha="")
    chunks: list[Chunk] = []

    for path, data in files:
        result.files_seen += 1

        if is_ignored_path(path):
            result.files_skipped += 1
            continue
        if len(data) > max_file_bytes:
            result.files_skipped += 1
            continue

        parsed = chunk_file(path, data)
        if parsed.error:
            result.files_skipped += 1
            continue

        result.files_parsed += 1
        chunks.extend(parsed.chunks)

    result.chunks = len(chunks)
    return chunks, result


def index_repository(
    *,
    client: QdrantClient,
    collection: str,
    repository_id: str,
    commit_sha: str,
    files: Iterable[tuple[str, bytes]],
    settings: Settings | None = None,
    batch_size: int = 64,
    graph_sink: GraphAccumulator | None = None,
) -> IndexResult:
    """Chunk and index a snapshot incrementally across configured stores.

    Files are streamed one at a time and flushed in bounded batches so peak
    memory does not scale with repository size. Old vectors and lexical docs
    are cleared once before the first batch (or after streaming if empty).
    """
    result = IndexResult(repository_id=repository_id, commit_sha=commit_sha)
    effective_batch = max(1, batch_size)
    max_file_bytes = settings.max_file_bytes if settings is not None else 2 * 1024 * 1024
    language_counts: Counter[str] = Counter()

    pending: list[Chunk] = []
    vectors_prepared = False
    search = None
    search_checked = False
    search_cleared = False

    def prepare_search() -> None:
        nonlocal search, search_checked, search_cleared
        if search_checked or settings is None or not settings.elasticsearch_url:
            return
        search_checked = True
        try:
            from ai_service.storage.lexical import build_client

            candidate = build_client(settings)
            ensure_lexical_index(candidate, INDEX_NAME)
            delete_lexical(candidate, repository_id)
            search = candidate
            search_cleared = True
        except Exception as error:  # noqa: BLE001
            result.errors.append(f"lexical: {error}")
            logger.warning("lexical indexing failed for %s: %s", repository_id, error)

    def flush(batch: list[Chunk]) -> None:
        nonlocal vectors_prepared, search
        if not batch:
            return
        if not vectors_prepared:
            if settings is not None:
                ensure_collection(client, collection, settings.embedding_dimensions)
            delete_repository(client, collection, repository_id)
            vectors_prepared = True

        result.vectors += index_chunks(
            client,
            collection=collection,
            repository_id=repository_id,
            commit_sha=commit_sha,
            chunks=batch,
            settings=settings,
            batch_size=effective_batch,
            ensure=False,
        )

        prepare_search()
        if search is not None:
            try:
                result.lexical += index_lexical(
                    search,
                    batch,
                    repository_id,
                    commit_sha,
                    batch_size=effective_batch,
                    ensure=False,
                    refresh=False,
                )
            except Exception as error:  # noqa: BLE001
                result.errors.append(f"lexical: {error}")
                logger.warning("lexical indexing failed for %s: %s", repository_id, error)
                if hasattr(search, "close"):
                    search.close()
                search = None

    try:
        for path, data in files:
            result.files_seen += 1

            if is_ignored_path(path):
                result.files_skipped += 1
                continue
            if len(data) > max_file_bytes:
                result.files_skipped += 1
                continue

            parsed = chunk_file(path, data)
            if parsed.error:
                result.files_skipped += 1
                continue

            result.files_parsed += 1
            for chunk in parsed.chunks:
                result.chunks += 1
                if chunk.language:
                    language_counts[chunk.language] += 1
                if graph_sink is not None:
                    graph_sink.add_chunk(chunk)
                pending.append(chunk)
                while len(pending) >= effective_batch:
                    flush(pending[:effective_batch])
                    del pending[:effective_batch]

        if pending:
            flush(pending)
            pending.clear()

        if language_counts:
            result.primary_language = language_counts.most_common(1)[0][0]

        if not vectors_prepared:
            delete_repository(client, collection, repository_id)
            if settings is not None and not search_cleared:
                try:
                    from ai_service.storage.lexical import build_client

                    empty_search = build_client(settings)
                    try:
                        delete_lexical(empty_search, repository_id)
                    finally:
                        if hasattr(empty_search, "close"):
                            empty_search.close()
                except Exception as error:  # noqa: BLE001
                    logger.warning("could not clear lexical documents: %s", error)
            logger.info("[index] %s produced no chunks; cleared previous vectors", repository_id)
            return result

        if search is not None and result.lexical > 0 and hasattr(search, "indices"):
            try:
                search.indices.refresh(index=INDEX_NAME)
            except Exception as error:  # noqa: BLE001
                logger.warning("lexical refresh failed for %s: %s", repository_id, error)
    finally:
        if search is not None and hasattr(search, "close"):
            with suppress(Exception):
                search.close()

    return result


def build_subgraph(
    *, repository_id: str, commit_sha: str, files: Iterable[tuple[str, bytes]]
) -> GraphBuild:
    """Derive the symbol graph for a snapshot."""
    chunks, _ = chunk_snapshot(files)
    return build_graph(chunks, repository_id, commit_sha)


def index_graph(
    *, settings: Settings, build: GraphBuild, repository_id: str, result: IndexResult
) -> None:
    """Persist the subgraph, recording the outcome on the result."""
    from ai_service.storage.graph_store import build_driver, write_subgraph

    try:
        driver = build_driver(settings)
        try:
            if write_subgraph(driver, build, repository_id):
                result.graph = summarise(build)
            else:
                result.errors.append("graph: write returned false")
        finally:
            driver.close()
    except Exception as error:  # noqa: BLE001
        result.errors.append(f"graph: {error}")
        logger.warning("graph indexing failed for %s: %s", repository_id, error)