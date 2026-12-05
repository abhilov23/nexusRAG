"""Multi-framework RAG evaluation and ablation benchmark suite for NexusRAG."""

from ai_service.evals.dataset import BENCHMARK_CASES, EvalCase
from ai_service.evals.metrics import (
    hit_rate_at_k,
    map_at_k,
    mrr,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
)
from ai_service.evals.runner import run_benchmark

__all__ = [
    "BENCHMARK_CASES",
    "EvalCase",
    "hit_rate_at_k",
    "map_at_k",
    "mrr",
    "ndcg_at_k",
    "precision_at_k",
    "recall_at_k",
    "run_benchmark",
]
