# Architecture trade-offs

Phase 2 decision: **INCONCLUSIVE**. No RETAIN/REPLACE/GO claims.

- Kernector — Baseline RAG completed a 30-case exploratory AskKnowledge run on the 589-document ShopNova corpus; acceptance P/R/F1 stay null.
- Kernector — Graphify-Assisted RAG exploratory Graphify CLI plus RAG is measured on sample_size=30; product adapter is #731.
- Kernector — Graphify-Primary Retrieval exploratory Graphify-primary AskKnowledge is measured on sample_size=30; acceptance remains INCONCLUSIVE.
- oasdiff — Standalone API Change Detection and Kernector — oasdiff + AI + Cross-Source Evidence: evaluation harness is wired; dataset revision pairs remain gated. Historical Config E/H1/H2 runs did not provide oasdiff findings to the model.
- Kernector — RAG + Graphify + oasdiff and Kernector — Graphify-primary + oasdiff remain evaluation-only until combined value is demonstrated.
- External Toolchain — Graphify + Claude Code + Jira MCP stub stays fail-closed.
