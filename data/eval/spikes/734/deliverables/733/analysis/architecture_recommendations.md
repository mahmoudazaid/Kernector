# Architecture recommendations

Overall: **INCONCLUSIVE**. Historical markers: Graphify **IMPROVE**, oasdiff **REASSESS**. Current t61u decisions: Graphify **DEFER**, oasdiff **IMPROVE**. t76u native-workflow investigation completed; Graphify remains **DEFER**. Acceptance evidence is insufficient for production integration.

## Measured exploratory evidence (not acceptance-grade)

- Kernector — Baseline RAG: 30-case ShopNova AskKnowledge on the 589-document corpus. Latency p50 1362.5 ms, p95 2990.8 ms. Claim citation validity 17/60 (0.2833333333333333). Original overlay claim validity was 9/140 before identifier mapping replay. Precision/Recall/F1 remain null.
- Kernector — Graphify-Primary Retrieval: Graphify-primary exploratory impacts=0, claim citations 0/0, mean Graphify hits 161.0, latency p50 1689.5 ms. rag_fallback_used_cases=0. This is not impact ground truth.
- Kernector — Graphify-Assisted RAG: Graphify-assisted RAG exploratory impacts=57, claim citations 28/57, mean Graphify hits 161.0, query truncated cases 0. Product fusion remains unimplemented (#731).
- oasdiff — Standalone API Change Detection: pinned oasdiff runtime found 2 changes on a synthetic pets revision pair. ShopNova applicable revision pairs: 0.
- Kernector — oasdiff + AI + Cross-Source Evidence: historical runtime hybrid successful_cases=17. The historical run did not provide oasdiff findings to the model. Confirmed findings fail closed without valid citations.
- Kernector — RAG + Graphify + oasdiff: historical runtime hybrid successful_cases=22, label=runtime_hybrid_not_dataset_benchmark. The historical run did not provide oasdiff findings to the model.
- Kernector — Graphify-primary + oasdiff: historical runtime hybrid successful_cases=30, label=runtime_hybrid_not_dataset_benchmark. The historical run did not provide oasdiff findings to the model.

## Decision answers from current evidence

- Does Graphify improve Kernector? Compare A vs B exploratory impacts 60 vs 57 and claim citations 17/60 vs 28/57. Acceptance P/R/F1 are unavailable, so Graphify stays DEFER rather than ADOPT.
- Can Graphify replace RAG? Exploratory C does not provide acceptance evidence that Graphify-primary retrieval can replace RAG. Config C rag_fallback_used_cases=0.
- Does oasdiff justify integration? CLI oasdiff detects contract diffs when a valid revision pair exists. Product ingest and mapped classification remain insufficient for production integration. oasdiff decision: IMPROVE for evaluation mapping; production ADR 0021 mapper stays unchanged.
- Can external tools reproduce Kernector? Config G remains fail-closed. Hands-on competitor probes: F6 Bump.sh and F13 SonarQube MEASURED; F1/F3/F4/F5/F8/F11/F12 BLOCKED_NO_ACCESS; F2/F7/F9 FAILED_EXECUTION; F10 NOT_APPLICABLE. Impact scores stay INCONCLUSIVE.
- Minimum effective architecture: retain existing RAG (Config A). Do not combine Graphify and oasdiff in production from current diagnostic evidence.
- Capabilities: retain RAG baseline; improve citation validation; keep oasdiff for contract diffs; defer production Graphify to #731; defer H1/H2 to evaluation-only; defer Config G until a live MCP session exists.
- SaaS versus Open Source + Consulting: technical split remains INCONCLUSIVE and still requires customer validation.
