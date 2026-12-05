"""3-way hybrid retrieval, code-aware tokenization, graph expansion, and prompt budgeting."""

from __future__ import annotations

from qdrant_client import QdrantClient

from ai_service.answering import Source, build_prompt
from ai_service.config import Settings
from ai_service.graphing import build_graph
from ai_service.parsing import chunk_file
from ai_service.pipeline import index_repository
from ai_service.retrieval import (
    RetrievedChunk,
    deduplicate_by_proximity,
    extract_query_identifiers,
    hybrid_retrieve_with_stats,
    lexical_search,
    prefer_named_symbols,
    tokenize_code,
)


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        EMBEDDING_DIMENSIONS=32,
        OPENAI_API_KEY=None,
        LLM_API_KEY=None,
        EMBEDDING_API_KEY=None,
    )


def test_tokenize_code_splits_camel_and_snake_case() -> None:
    tokens = tokenize_code("validateAccessToken and verify_jwt_signature")
    assert "validateaccesstoken" in tokens
    assert "validate" in tokens
    assert "access" in tokens
    assert "token" in tokens
    assert "verify" in tokens
    assert "jwt" in tokens
    assert "signature" in tokens


def test_extract_query_identifiers_filters_prose_stopwords() -> None:
    ids = extract_query_identifiers("What depends on AuthService and validateToken?")
    assert "AuthService" in ids
    assert "validateToken" in ids
    assert "What" not in ids
    assert "what" not in [i.lower() for i in ids]


def test_lexical_search_matches_camel_case_parts() -> None:
    chunks_by_repo = {
        "repo-1": [
            {
                "repositoryId": "repo-1",
                "commitSha": "abc",
                "path": "src/auth/jwt.ts",
                "language": "typescript",
                "symbol": "validateAccessToken",
                "kind": "function_declaration",
                "startLine": 10,
                "endLine": 25,
                "content": "export function validateAccessToken(jwt: string) { return true; }",
            },
            {
                "repositoryId": "repo-1",
                "commitSha": "abc",
                "path": "src/db/pool.ts",
                "language": "typescript",
                "symbol": "connectPool",
                "kind": "function_declaration",
                "startLine": 1,
                "endLine": 12,
                "content": "export function connectPool() { return null; }",
            },
        ]
    }
    hits = lexical_search(chunks_by_repo, "access token", ["repo-1"])
    assert hits
    assert hits[0][0].path == "src/auth/jwt.ts"


def test_three_way_hybrid_uses_graph_neighbors() -> None:
    source = b"""
def verify_session(token):
    return check_signature(token)

def check_signature(raw):
    return raw.startswith("ok:")

def handle_login(req):
    return verify_session(req)
"""
    parsed = chunk_file("src/auth.py", source)
    chunks = parsed.chunks
    build = build_graph(chunks, "repo-1", "abc123")

    client = QdrantClient(":memory:")
    index_repository(
        client=client,
        collection="code_chunks",
        repository_id="repo-1",
        commit_sha="abc123",
        files=[("src/auth.py", source)],
        settings=_settings(),
    )

    chunks_by_repo = {
        "repo-1": [
            {
                "repositoryId": "repo-1",
                "commitSha": "abc123",
                "path": c.path,
                "language": c.language,
                "symbol": c.symbol,
                "kind": c.kind,
                "startLine": c.start_line,
                "endLine": c.end_line,
                "content": c.content,
            }
            for c in chunks
        ]
    }

    outcome = hybrid_retrieve_with_stats(
        settings=_settings(),
        question="What calls verify_session?",
        repository_ids=["repo-1"],
        embedding=[0.0] * 32,
        client=client,
        chunks_by_repo=chunks_by_repo,
        graph_by_repo={"repo-1": build},
        limit=5,
    )

    assert outcome.graph_hits > 0
    symbols = {c.symbol for c in outcome.chunks}
    assert "verify_session" in symbols
    assert "handle_login" in symbols


def test_deduplicate_by_proximity_and_prefer_named_symbols() -> None:
    anon = RetrievedChunk("r", "c", "a.ts", "ts", None, "file", 10, 20, "x", score=1.0)
    near_dup = RetrievedChunk("r", "c", "a.ts", "ts", "fn", "fn", 12, 22, "x", score=0.9)
    named_tie = RetrievedChunk("r", "c", "b.ts", "ts", "helper", "fn", 40, 50, "y", score=0.999)

    deduped = deduplicate_by_proximity([anon, near_dup, named_tie], tolerance_lines=3)
    assert len(deduped) == 2

    ranked = prefer_named_symbols(deduped)
    assert ranked[0].path == "b.ts"


def test_build_prompt_respects_token_budget() -> None:
    sources = [
        Source(1, "r", "small.py", 1, 5, "small", "python"),
        Source(2, "r", "huge.py", 1, 5000, "huge", "python"),
    ]
    chunks = [
        {"content": "def small(): return 1"},
        {"content": "x = 1\n" * 5000},
    ]
    prompt = build_prompt("Explain small", sources, chunks, max_context_tokens=300)
    assert "small.py" in prompt
    assert "huge.py" not in prompt
