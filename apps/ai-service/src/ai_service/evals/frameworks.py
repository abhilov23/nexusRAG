"""Multi-framework RAG evaluation adapters (IR/BEIR, RAGAS, DeepEval, Native Judge).

Each adapter supports live framework execution when the optional dependency and
LLM credentials are configured, plus deterministic structural metrics offline so
retrieval and grounding regressions are caught in CI with zero API spend.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from typing import Any

from ai_service.config import Settings
from ai_service.evals.dataset import EvalCase
from ai_service.evals.metrics import (
    hit_rate_at_k,
    map_at_k,
    mrr,
    ndcg_at_k,
    normalize_path,
    percentile,
    precision_at_k,
    recall_at_k,
    unique_paths,
)


@dataclass
class CaseObservation:
    case: EvalCase
    retrieved_paths: list[str]
    retrieved_symbols: list[str | None]
    contexts: list[str]
    latency_ms: float
    answer: str = ""


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def evaluate_ir(observations: list[CaseObservation], k: int = 10) -> dict[str, Any]:
    """Standard IR / BEIR metrics across all benchmark queries."""
    recalls_5 = [recall_at_k(o.retrieved_paths, o.case.expected_paths, 5) for o in observations]
    recalls_k = [recall_at_k(o.retrieved_paths, o.case.expected_paths, k) for o in observations]
    precisions_k = [
        precision_at_k(o.retrieved_paths, o.case.expected_paths, k) for o in observations
    ]
    mrrs = [mrr(o.retrieved_paths, o.case.expected_paths, k) for o in observations]
    ndcgs = [ndcg_at_k(o.retrieved_paths, o.case.expected_paths, k) for o in observations]
    maps = [map_at_k(o.retrieved_paths, o.case.expected_paths, k) for o in observations]
    hits_5 = [hit_rate_at_k(o.retrieved_paths, o.case.expected_paths, 5) for o in observations]
    hits_k = [hit_rate_at_k(o.retrieved_paths, o.case.expected_paths, k) for o in observations]
    latencies = [o.latency_ms for o in observations]

    symbol_hits = []
    for obs in observations:
        if not obs.case.expected_symbols:
            continue
        found = {s for s in obs.retrieved_symbols[:k] if s}
        matched = sum(1 for target in obs.case.expected_symbols if target in found)
        symbol_hits.append(matched / len(obs.case.expected_symbols))

    return {
        "framework": "IR / BEIR Metrics",
        "mode": "exact-ground-truth",
        "k": k,
        "queries": len(observations),
        "recall_at_5": round(_mean(recalls_5), 4),
        "recall_at_10": round(_mean(recalls_k), 4),
        "precision_at_10": round(_mean(precisions_k), 4),
        "mrr_at_10": round(_mean(mrrs), 4),
        "ndcg_at_10": round(_mean(ndcgs), 4),
        "map_at_10": round(_mean(maps), 4),
        "hit_rate_at_5": round(_mean(hits_5), 4),
        "hit_rate_at_10": round(_mean(hits_k), 4),
        "symbol_recall_at_10": round(_mean(symbol_hits), 4),
        "p50_latency_ms": round(percentile(latencies, 50), 2),
        "p95_latency_ms": round(percentile(latencies, 95), 2),
    }


def _rank_weighted_context_precision(obs: CaseObservation, k: int) -> float:
    """RAGAS-style average precision@rank over retrieved contexts."""
    exp = set(unique_paths(obs.case.expected_paths))
    top = unique_paths(obs.retrieved_paths)[:k]
    if not exp or not top:
        return 0.0
    hits = 0
    weighted = 0.0
    for rank, path in enumerate(top, start=1):
        if path in exp:
            hits += 1
            weighted += hits / rank
    return weighted / hits if hits > 0 else 0.0


def evaluate_ragas(
    observations: list[CaseObservation],
    settings: Settings,
    *,
    k: int = 10,
    live: bool = False,
) -> dict[str, Any]:
    """Evaluate using RAGAS when installed + live, else deterministic structural metrics."""
    has_ragas = importlib.util.find_spec("ragas") is not None
    has_key = bool(settings.resolved_llm_api_key)

    if live and has_ragas and has_key:
        try:
            from ragas import EvaluationDataset, SingleTurnSample, evaluate
            from ragas.metrics import ContextRecall, Faithfulness, LLMContextPrecisionWithReference

            samples = [
                SingleTurnSample(
                    user_input=obs.case.question,
                    retrieved_contexts=obs.contexts[:k],
                    response=obs.answer or f"Grounded in {', '.join(obs.retrieved_paths[:3])}",
                    reference=", ".join(obs.case.expected_paths),
                )
                for obs in observations
            ]
            result = evaluate(
                dataset=EvaluationDataset(samples=samples),
                metrics=[
                    LLMContextPrecisionWithReference(),
                    ContextRecall(),
                    Faithfulness(),
                ],
            )
            scores = result.to_pandas().mean(numeric_only=True).to_dict()
            return {
                "framework": "RAGAS",
                "mode": "live-llm",
                "installed": True,
                "context_precision": round(float(scores.get("context_precision", 0.0)), 4),
                "context_recall": round(float(scores.get("context_recall", 0.0)), 4),
                "faithfulness": round(float(scores.get("faithfulness", 0.0)), 4),
            }
        except Exception as error:  # noqa: BLE001
            return {
                "framework": "RAGAS",
                "mode": "live-error-fallback",
                "installed": True,
                "error": str(error),
                **_offline_ragas_metrics(observations, k),
            }

    return {
        "framework": "RAGAS",
        "mode": "structural-ground-truth",
        "installed": has_ragas,
        **_offline_ragas_metrics(observations, k),
    }


def _offline_ragas_metrics(observations: list[CaseObservation], k: int) -> dict[str, Any]:
    ctx_prec = [_rank_weighted_context_precision(obs, k) for obs in observations]
    ctx_rec = [recall_at_k(obs.retrieved_paths, obs.case.expected_paths, k) for obs in observations]
    # Symbol coverage measures whether the chunks actually contain the target symbols.
    sym_cov = []
    for obs in observations:
        joined = "\n".join(obs.contexts[:k])
        if not obs.case.expected_symbols:
            continue
        matched = sum(1 for s in obs.case.expected_symbols if s in joined)
        sym_cov.append(matched / len(obs.case.expected_symbols))
    return {
        "context_precision": round(_mean(ctx_prec), 4),
        "context_recall": round(_mean(ctx_rec), 4),
        "symbol_grounding_coverage": round(_mean(sym_cov), 4),
    }


def evaluate_deepeval(
    observations: list[CaseObservation],
    settings: Settings,
    *,
    k: int = 10,
    live: bool = False,
) -> dict[str, Any]:
    """Evaluate using DeepEval when installed + live, else deterministic structural metrics."""
    has_deepeval = importlib.util.find_spec("deepeval") is not None
    has_key = bool(settings.resolved_llm_api_key)

    if live and has_deepeval and has_key:
        try:
            from deepeval.metrics import ContextualPrecisionMetric, ContextualRecallMetric
            from deepeval.test_case import LLMTestCase

            prec_scores: list[float] = []
            rec_scores: list[float] = []
            prec_metric = ContextualPrecisionMetric()
            rec_metric = ContextualRecallMetric()
            for obs in observations:
                tc = LLMTestCase(
                    input=obs.case.question,
                    actual_output=obs.answer or ", ".join(obs.retrieved_paths[:3]),
                    expected_output=", ".join(obs.case.expected_paths),
                    retrieval_context=obs.contexts[:k],
                )
                prec_metric.measure(tc)
                rec_metric.measure(tc)
                if prec_metric.score is not None:
                    prec_scores.append(float(prec_metric.score))
                if rec_metric.score is not None:
                    rec_scores.append(float(rec_metric.score))
            return {
                "framework": "DeepEval",
                "mode": "live-llm",
                "installed": True,
                "contextual_precision": round(_mean(prec_scores), 4),
                "contextual_recall": round(_mean(rec_scores), 4),
            }
        except Exception as error:  # noqa: BLE001
            return {
                "framework": "DeepEval",
                "mode": "live-error-fallback",
                "installed": True,
                "error": str(error),
                **_offline_deepeval_metrics(observations, k),
            }

    return {
        "framework": "DeepEval",
        "mode": "structural-ground-truth",
        "installed": has_deepeval,
        **_offline_deepeval_metrics(observations, k),
    }


def _offline_deepeval_metrics(observations: list[CaseObservation], k: int) -> dict[str, Any]:
    contextual_precision = [_rank_weighted_context_precision(obs, k) for obs in observations]
    contextual_recall = [
        recall_at_k(obs.retrieved_paths, obs.case.expected_paths, k) for obs in observations
    ]
    top1_precision = [
        1.0
        if obs.retrieved_paths
        and normalize_path(obs.retrieved_paths[0])
        in set(unique_paths(obs.case.expected_paths))
        else 0.0
        for obs in observations
    ]
    return {
        "contextual_precision": round(_mean(contextual_precision), 4),
        "contextual_recall": round(_mean(contextual_recall), 4),
        "top1_hit_accuracy": round(_mean(top1_precision), 4),
    }


def evaluate_native_judge(
    observations: list[CaseObservation],
    settings: Settings,
    *,
    live: bool = False,
) -> dict[str, Any]:
    """Run NexusRAG's built-in LLM faithfulness/relevance judge when live + keyed."""
    key = settings.resolved_llm_api_key
    if not live or not key or key.strip() in ("", "...", "changeme"):
        return {
            "framework": "NexusRAG Native Judge",
            "mode": "skipped (no LLM_API_KEY)" if not key else "skipped (offline mode)",
            "judged": 0,
            "faithfulness": None,
            "relevance": None,
        }

    from ai_service.answering import Source, generate_answer, judge_answer

    faith_scores: list[float] = []
    rel_scores: list[float] = []
    for obs in observations:
        sources = [
            Source(
                index=i + 1,
                repository_id="nexusrag",
                path=obs.retrieved_paths[i],
                start_line=1,
                end_line=max(1, ctx.count("\n") + 1),
                symbol=obs.retrieved_symbols[i],
                language="code",
            )
            for i, ctx in enumerate(obs.contexts[:8])
        ]
        payloads = [{"content": ctx} for ctx in obs.contexts[:8]]
        answer = generate_answer(obs.case.question, sources, payloads, settings)
        context_block = "\n\n".join(
            f"{s.open_tag()}\n{c['content']}\n</source>"
            for s, c in zip(sources, payloads, strict=True)
        )
        judged = judge_answer(obs.case.question, answer.text, context_block, settings)
        faith_scores.append(judged.faithfulness)
        rel_scores.append(judged.relevance)

    return {
        "framework": "NexusRAG Native Judge",
        "mode": "live-llm",
        "judged": len(faith_scores),
        "faithfulness": round(_mean(faith_scores), 4),
        "relevance": round(_mean(rel_scores), 4),
    }
