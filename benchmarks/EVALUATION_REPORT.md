# NexusRAG Multi-Framework Evaluation Report

## Corpus & Index Profile

- **Source files indexed**: 205
- **Tree-sitter AST chunks**: 872 (parsed in 413.96 ms)
- **Fixed-window baseline chunks**: 1300
- **Code graph**: 872 symbol nodes, 4681 relationships
- **Benchmark queries**: 16 ground-truth codebase questions
- **Embedding backend**: `offline-384d-subword-tfidf`

## Chunking & Retrieval Ablation (IR / BEIR Metrics @ K=10)

| Strategy | Recall@5 | Recall@10 | Precision@10 | MRR@10 | NDCG@10 | MAP@10 | Hit@5 | p50 (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed-Window + 2-Way RRF | 0.938 | 0.938 | 0.138 | 0.635 | 0.697 | 0.589 | 1.000 | 375.32 |
| Tree-sitter AST + Dense Vector | 0.729 | 0.854 | 0.119 | 0.729 | 0.709 | 0.627 | 0.812 | 16.87 |
| Tree-sitter AST + BM25 Lexical | 0.812 | 0.906 | 0.131 | 0.811 | 0.788 | 0.716 | 0.938 | 194.67 |
| Tree-sitter AST + 2-Way RRF | 0.938 | 0.938 | 0.138 | 0.830 | 0.816 | 0.748 | 1.000 | 215.87 |
| **NexusRAG (AST + 3-Way RRF + Graph)** | 0.875 | 0.938 | 0.138 | 0.792 | 0.798 | 0.729 | 0.938 | 218.88 |

## Multi-Framework Evaluation Summary (NexusRAG 3-Way Hybrid)

| Framework | Mode | Key Metrics |
| --- | --- | --- |
| **IR / BEIR** | `exact-ground-truth` | Recall@10=0.938, MRR=0.792, NDCG@10=0.798, Symbol Recall=0.740 |
| **RAGAS** | `structural-ground-truth` | Context Precision=0.771, Context Recall=0.938, Symbol Grounding=0.917 |
| **DeepEval** | `structural-ground-truth` | Contextual Precision=0.771, Contextual Recall=0.938, Top-1 Hit=0.688 |
| **NexusRAG Native Judge** | `skipped (offline mode)` | Faithfulness=None, Relevance=None |

