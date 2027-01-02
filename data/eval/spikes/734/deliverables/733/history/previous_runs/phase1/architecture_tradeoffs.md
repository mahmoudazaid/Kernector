# Architecture trade-offs

Phase 1 decision: **INCONCLUSIVE**. No RETAIN/REPLACE/GO claims.

- Kernector — Baseline RAG remains exploratory partial only.
- Kernector — Graphify-Assisted RAG and Kernector — Graphify-Primary Retrieval stay blocked on Graphify readiness; adapter is #731.
- oasdiff — Standalone API Change Detection and Kernector — oasdiff + AI + Cross-Source Evidence: product #738 landed; #734 harness remains unwired.
- External Toolchain — Graphify + Claude Code + Jira MCP stub stays fail-closed.
