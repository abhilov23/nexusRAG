"""Unit tests for the multi-framework RAG evaluation suite."""

from __future__ import annotations

import math

from ai_service.evals.dataset import BENCHMARK_CASES
from ai_service.evals.metrics import (
    hit_rate_at_k,
    map_at_k,
    mrr,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from ai_service.evals.runner import REPO_ROOT, fixed_window_chunk_files


def test_ir_metrics_exact_calculations() -> None:
    retrieved = ["a.py", "b.py", "c.py", "d.py"]
    expected = ["b.py", "d.py"]

    assert recall_at_k(retrieved, expected, 2) == 0.5
    assert recall_at_k(retrieved, expected, 4) == 1.0
    assert precision_at_k(retrieved, expected, 4) == 0.5
    assert mrr(retrieved, expected) == 0.5
    assert hit_rate_at_k(retrieved, expected, 2) == 1.0
    assert hit_rate_at_k(retrieved, ["missing.py"], 4) == 0.0

    expected_dcg = (1.0 / math.log2(3)) + (1.0 / math.log2(5))
    expected_idcg = (1.0 / math.log2(2)) + (1.0 / math.log2(3))
    assert abs(ndcg_at_k(retrieved, expected, 4) - (expected_dcg / expected_idcg)) < 1e-6
    assert abs(map_at_k(retrieved, expected, 4) - ((0.5 + 0.5) / 2)) < 1e-6


def test_benchmark_dataset_paths_exist_in_repository() -> None:
    assert len(BENCHMARK_CASES) >= 15
    for case in BENCHMARK_CASES:
        assert case.question.strip()
        assert case.expected_paths
        for rel in case.expected_paths:
            assert (REPO_ROOT / rel).is_file(), f"Missing benchmark path: {rel}"


def test_fixed_window_chunker_baseline_produces_overlapping_windows() -> None:
    sample = ("line\n" * 600).encode("utf-8")
    chunks = fixed_window_chunk_files([("src/big.py", sample)], window_chars=500, overlap_chars=100)
    assert len(chunks) > 1
    assert all(c.kind == "window" for c in chunks)
