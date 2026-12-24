# Executive summary — #733 Phase 2

Overall decision: **INCONCLUSIVE**.

Phase 1 history is preserved. Issue #733 stays open.
Acceptance-grade execution of Kernector — Baseline RAG, Kernector — Graphify-Assisted RAG, Kernector — Graphify-Primary Retrieval, oasdiff — Standalone API Change Detection, Kernector — oasdiff + AI + Cross-Source Evidence, Kernector — RAG + Graphify + oasdiff, Kernector — Graphify-primary + oasdiff, External Competitor Solutions, External Toolchain — Graphify + Claude Code + Jira MCP, External Toolchain + oasdiff did not run: eligible_core=0, corpus hash drift, no dual reviewers, no frozen GT.
Graphify incremental value: A impacts 82, B impacts 114 mean hits 161.0, C impacts 54 mean hits 161.0; acceptance P/R/F1 stay null.
oasdiff incremental value: runtime fixture and identical-pair probes are recorded; dataset scoring needs revision pairs.
Config E runtime hybrid consumed persisted oasdiff evidence; confirmed findings failed closed without valid citations.
Exploratory Config A AskKnowledge is measured for latency (p50 23691.0 ms) and citation accuracy (4/82); original overlay was 9/140; acceptance Precision/Recall/F1 stay null.
Historical #734 Config A 30-case citation accuracy was 0.04807692307692308; original Phase 2 overlay was 0.06428571428571428.
Private exploratory coverage numbers stay local.
Decision questions remain INCONCLUSIVE until frozen dual-reviewed ground truth exists.
