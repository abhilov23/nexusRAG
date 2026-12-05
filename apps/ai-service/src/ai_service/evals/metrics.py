"""Standard Information Retrieval (IR) metrics for codebase RAG benchmarks."""

from __future__ import annotations

import math
from collections.abc import Sequence


def normalize_path(path: str) -> str:
    return path.strip().lstrip("./").replace("\\", "/")


def unique_paths(paths: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for path in paths:
        norm = normalize_path(path)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        ordered.append(norm)
    return ordered


def _matches(candidate: str, expected: str) -> bool:
    cand = normalize_path(candidate)
    exp = normalize_path(expected)
    if not exp:
        return False
    if exp.endswith("*"):
        return cand.startswith(exp[:-1])
    return cand == exp


def recall_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int) -> float:
    exp = unique_paths(expected)
    if not exp or k <= 0:
        return 0.0
    top = unique_paths(retrieved)[:k]
    matched = sum(1 for target in exp if any(_matches(cand, target) for cand in top))
    return matched / len(exp)


def precision_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int) -> float:
    exp = unique_paths(expected)
    if not exp or k <= 0:
        return 0.0
    top = unique_paths(retrieved)[:k]
    relevant = sum(1 for cand in top if any(_matches(cand, target) for target in exp))
    return relevant / k


def mrr(retrieved: Sequence[str], expected: Sequence[str], k: int | None = None) -> float:
    exp = unique_paths(expected)
    if not exp:
        return 0.0
    top = unique_paths(retrieved)
    if k is not None:
        top = top[:k]
    for rank, cand in enumerate(top, start=1):
        if any(_matches(cand, target) for target in exp):
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int) -> float:
    exp = unique_paths(expected)
    if not exp or k <= 0:
        return 0.0
    top = unique_paths(retrieved)[:k]
    dcg = 0.0
    for idx, cand in enumerate(top):
        if any(_matches(cand, target) for target in exp):
            dcg += 1.0 / math.log2(idx + 2)
    ideal_hits = min(len(exp), k)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_hits))
    return dcg / idcg if idcg > 0 else 0.0


def map_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int) -> float:
    exp = unique_paths(expected)
    if not exp or k <= 0:
        return 0.0
    top = unique_paths(retrieved)[:k]
    hits = 0
    precision_sum = 0.0
    for rank, cand in enumerate(top, start=1):
        if any(_matches(cand, target) for target in exp):
            hits += 1
            precision_sum += hits / rank
    return precision_sum / min(len(exp), k)


def hit_rate_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int) -> float:
    exp = unique_paths(expected)
    if not exp or k <= 0:
        return 0.0
    top = unique_paths(retrieved)[:k]
    return 1.0 if any(_matches(cand, target) for cand in top for target in exp) else 0.0


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((p / 100.0) * len(ordered)) - 1))
    return ordered[idx]
