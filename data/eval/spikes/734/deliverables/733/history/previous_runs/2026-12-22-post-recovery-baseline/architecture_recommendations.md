# Architecture recommendations

Overall: **INCONCLUSIVE**. Graphify decision: **IMPROVE**. oasdiff decision: **REASSESS**. Acceptance evidence is insufficient for production integration.

## Measured exploratory evidence (not acceptance-grade)

- Kernector — Baseline RAG: 30-case ShopNova AskKnowledge on the 589-document corpus. Latency p50 23691.0 ms, p95 28659.1 ms. Claim citation validity 4/82 (0.04878048780487805). Original overlay claim validity was 9/140 before identifier mapping replay. Precision/Recall/F1 remain null.
- Kernector — Graphify-Primary Retrieval: Graphify-primary exploratory impacts=54, claim citations 0/54, mean Graphify hits 161.0, latency p50 30790.5 ms. rag_fallback_used_cases=0. This is not impact ground truth.
- Kernector — Graphify-Assisted RAG: Graphify-assisted RAG exploratory impacts=114, claim citations 8/114, mean Graphify hits 161.0, query truncated cases 0. Product fusion remains unimplemented (#731).
- oasdiff — Standalone API Change Detection: pinned oasdiff runtime found 2 changes on a synthetic pets revision pair. ShopNova applicable revision pairs: 0.
- Kernector — oasdiff + AI + Cross-Source Evidence: runtime hybrid consumed persisted oasdiff evidence (finding_count=N/A). successful_cases=0. Confirmed findings fail closed without valid citations.
- Kernector — RAG + Graphify + oasdiff: runtime hybrid successful_cases=1, label=runtime_hybrid_not_dataset_benchmark.
- Kernector — Graphify-primary + oasdiff: runtime hybrid successful_cases=1, label=runtime_hybrid_not_dataset_benchmark.

## Decision answers from current evidence

- Does Graphify improve Kernector? Compare A vs B exploratory impacts 82 vs 114 and claim citations 4/82 vs 8/114. Acceptance P/R/F1 are unavailable, so Graphify stays IMPROVE rather than INTEGRATE.
- Can Graphify replace RAG? Exploratory C does not provide acceptance evidence that Graphify-primary retrieval can replace RAG. Config C rag_fallback_used_cases=0.
- Does oasdiff justify integration? CLI oasdiff detects contract diffs when a valid revision pair exists. Product ingest and mapped classification remain insufficient for production integration. oasdiff decision: REASSESS.
- Can external tools reproduce Kernector? Unmeasured. Config G is fail-closed; competitor hands-on is INCONCLUSIVE.
- Minimum effective architecture: not identified from acceptance scores. Retain RAG as the baseline pending frozen GT.
- Capabilities: retain RAG baseline; improve citation validation; keep oasdiff for contract diffs; defer production Graphify to #731; defer H1/H2 to evaluation-only; defer Config G until a live MCP session exists.
- SaaS versus Open Source + Consulting: technical split remains INCONCLUSIVE and still requires customer validation.
