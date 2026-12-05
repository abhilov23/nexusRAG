"""CLI entrypoint for `python -m ai_service.evals`."""

from __future__ import annotations

import argparse
import json

from ai_service.evals.runner import REPO_ROOT, render_markdown_report, run_benchmark


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run NexusRAG multi-framework evaluations.")
    parser.add_argument("--k", type=int, default=10, help="Retrieval cutoff K (default: 10)")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use live embeddings and LLM judge / RAGAS / DeepEval when keys are configured.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write JSON and Markdown benchmark artifacts to benchmarks/.",
    )
    args = parser.parse_args(argv)

    report = run_benchmark(k=args.k, live=args.live)
    markdown = render_markdown_report(report)
    print(markdown)

    if args.write:
        out_dir = REPO_ROOT / "benchmarks"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "latest_eval.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        (out_dir / "EVALUATION_REPORT.md").write_text(markdown + "\n", encoding="utf-8")
        print(f"Wrote benchmark artifacts to {out_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
