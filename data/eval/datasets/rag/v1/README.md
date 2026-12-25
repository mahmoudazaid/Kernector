# RAG evaluation corpus v1

Canonical copy of the #102/#106 offline RAG corpus.

| File | Role |
| --- | --- |
| `corpus.json` | Small knowledge documents used by `python -m presentation.cli.evaluate` |
| `dataset_meta.json` | Dataset id, provenance, and pinned `corpus_sha256` |

Prediction inputs and labels live under [`../../../benchmarks/rag/`](../../../benchmarks/rag/).
This dataset does not include ground-truth labels.
