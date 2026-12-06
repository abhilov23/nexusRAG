"""Symbol nodes and inferred relationships, derived from chunked source.

Edges are inferred from identifier usage rather than a full compiler front end: a
symbol that mentions another symbol's name is treated as calling it. That
over-approximates, which is the safe direction -- a spurious edge costs a little
noise, while a missed one means "what depends on X" silently omits a real caller.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from ai_service.parsing import Chunk


@dataclass(frozen=True)
class GraphNode:
    repository_id: str
    commit_sha: str
    key: str
    name: str
    kind: str
    path: str
    language: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class GraphEdge:
    from_key: str
    to_key: str
    type: str


@dataclass
class GraphBuild:
    nodes: list[GraphNode] = field(default_factory=list)
    edges: list[GraphEdge] = field(default_factory=list)


_DECLARATION = re.compile(
    r"\b(?:def|class|function|func|fn|interface|type|struct|enum|impl|module|const|let|var)\s+([A-Za-z_$][\w$]*)"
)

_CALL = re.compile(r"\b([A-Za-z_$][\w$]*)\s*[\(\.\:]")

# Words that look like calls but never are.
_STOPWORDS = frozenset(
    {
        "if", "for", "while", "switch", "catch", "return", "function", "def",
        "class", "new", "typeof", "await", "async", "print", "console", "super",
        "this", "self", "and", "or", "not", "in", "is", "with", "as", "from",
        "import", "lambda", "yield", "assert", "raise", "throw", "try", "else",
        "elif", "except", "finally", "match", "case", "do", "then", "end",
    }
)


def symbol_key(repository_id: str, path: str, symbol: str) -> str:
    return f"{repository_id}:{path}:{symbol}"


@dataclass(frozen=True)
class _ChunkSignal:
    symbol: str
    imports: tuple[str, ...]
    declarations: tuple[str, ...]
    calls: tuple[str, ...]


class GraphAccumulator:
    """Incremental graph builder that discards raw chunk source as chunks stream in."""

    def __init__(self, repository_id: str, commit_sha: str) -> None:
        self._repository_id = repository_id
        self._commit_sha = commit_sha
        self._nodes: list[GraphNode] = []
        self._names: dict[str, GraphNode] = {}
        self._signals: list[_ChunkSignal] = []

    def add_chunk(self, chunk: Chunk) -> None:
        node = GraphNode(
            repository_id=self._repository_id,
            commit_sha=self._commit_sha,
            key=symbol_key(self._repository_id, chunk.path, chunk.symbol or chunk.path),
            name=chunk.symbol or chunk.path,
            kind=chunk.kind if chunk.symbol else "FILE",
            path=chunk.path,
            language=chunk.language,
            start_line=chunk.start_line,
            end_line=chunk.end_line,
        )
        self._nodes.append(node)
        self._names.setdefault(node.name, node)

        if not chunk.symbol:
            return

        imported = tuple(
            name
            for statement in chunk.imports
            for name in re.findall(r"[A-Za-z_$][\w$]*", statement)
        )
        declarations = tuple(_DECLARATION.findall(chunk.content))
        calls = tuple(
            called for called in set(_CALL.findall(chunk.content)) if called not in _STOPWORDS
        )
        if imported or declarations or calls:
            self._signals.append(
                _ChunkSignal(
                    symbol=chunk.symbol,
                    imports=imported,
                    declarations=declarations,
                    calls=calls,
                )
            )

    def build(self) -> GraphBuild:
        build = GraphBuild(nodes=list(self._nodes))
        seen_edges: set[tuple[str, str, str]] = set()

        def add_edge(source: GraphNode, target_name: str, kind: str) -> None:
            target = self._names.get(target_name)
            if target is None or target.key == source.key:
                return
            signature = (source.key, target.key, kind)
            if signature in seen_edges:
                return
            seen_edges.add(signature)
            build.edges.append(GraphEdge(source.key, target.key, kind))

        for signal in self._signals:
            source = self._names.get(signal.symbol)
            if source is None:
                continue
            for name in signal.imports:
                add_edge(source, name, "IMPORTS")
            for declared in signal.declarations:
                add_edge(source, declared, "CONTAINS")
            for called in signal.calls:
                add_edge(source, called, "CALLS")

        return build


def build_graph(chunks: list[Chunk], repository_id: str, commit_sha: str) -> GraphBuild:
    """Build nodes and edges from chunked source."""
    acc = GraphAccumulator(repository_id, commit_sha)
    for chunk in chunks:
        acc.add_chunk(chunk)
    return acc.build()


def summarise(build: GraphBuild) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for edge in build.edges:
        counts[edge.type] += 1
    return {"nodes": len(build.nodes), "edges": len(build.edges), **dict(counts)}