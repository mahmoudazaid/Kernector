# Legacy Langfuse / LangSmith integration audit

**Issue:** [#680](https://github.com/mahmoudazaid/Kernector/issues/680) (shared baseline for [#599](https://github.com/mahmoudazaid/Kernector/issues/599) / [#681](https://github.com/mahmoudazaid/Kernector/issues/681))  
**Main SHA audited:** `a60e88739a4f0fb640e5cefe629db4a65930a732`  
**Audit date:** 2026-12-10  
**Verdict:** No active Langfuse or LangSmith integration. **No cleanup ticket required.**

## Checklist (#680 eight areas + Git history)

| # | Area | Finding |
| --- | --- | --- |
| 1 | SDK imports and dependencies | No runtime `import langfuse` / `import langsmith` outside architecture planted-import tests. Not listed in `pyproject.toml`. |
| 2 | Dependency lockfiles | `langfuse` absent from `uv.lock`. `langsmith` present **transitively** via `langchain-core` only. |
| 3 | Evaluation / observability adapters | None for Langfuse or LangSmith. In-house: `application/observability.py`, `application/evaluate_rag.py`, `application/evaluate_knowledge.py`, `composition/evaluate.py`. |
| 4 | Callbacks and tracing hooks | No Langfuse/LangSmith callback handlers. |
| 5 | Environment variables and configuration | No `LANGFUSE_*`, `LANGSMITH_*`, or `LANGCHAIN_TRACING*` in `.env.example` / `web/.env.example`. |
| 6 | Docker and CI/CD | No Langfuse/LangSmith services or jobs. |
| 7 | Tests, fixtures, evaluation datasets | Mentions only in architecture deny-list tests. Live #102/#106 harness: `data/eval/datasets/rag/v1/` and `data/eval/benchmarks/rag/` (`kernector.eval.v1`, `kernector.rag-judge.v1`). |
| 8 | Historical evaluation results / traces / cached vendor data | None found in-repo. |
| — | Git history | No deleted `*langfuse*` / `*langsmith*` integration paths found. |

## Architecture guards (preserve)

- [`test/architecture/test_layer_boundaries.py`](../../../../test/architecture/test_layer_boundaries.py) — `langsmith` / `langfuse` in `IO_PACKAGES`
- [`test/architecture/test_work_item_create_contract_imports.py`](../../../../test/architecture/test_work_item_create_contract_imports.py) — asserts those packages stay forbidden outside infrastructure

## Transitive `langsmith` note

`langsmith` arrives through Langchain. It is inactive while tracing env vars are off. Every spike run **must** set:

```bash
export LANGSMITH_TRACING=false
export LANGCHAIN_TRACING_V2=false
```

Do not remove the transitive package solely for this audit; preserve guards.

## Cleanup ticket

**Not opened.** No active vendor-specific integration influences #680 / #681.
