# Evaluation platform spike (#599)

**Status:** Pending Manual Dataset Rebuild  
**Decision matrix:** v1.3.2 **frozen** (PO approved) — see `data/eval/spikes/599/decision_matrix.json`

| Asset | Location |
| --- | --- |
| Protocol (objectives, criteria, gates) | `docs/spikes/599-evaluation-platform/PROTOCOL.md` |
| Decision matrix (weights, scoring, Judge quality gates) | `data/eval/spikes/599/decision_matrix.json` |
| Legacy integration audit | `docs/spikes/599-evaluation-platform/legacy-audit.md` |
| Evaluation datasets | `data/eval/spikes/599/` |
| Capture / validate helpers | `spikes/shared_599/` _(expect missing inputs until rebuild)_ |

#680 (Langfuse) and #681 (LangSmith) stay blocked for comparative evaluation until
new shared datasets are approved and `ready_for_vendor_poc_compare` is set. Matrix
freeze alone does not start either PoC.

Judge / eval quality review: Epic #74 → #484, #482 (code not changed by this reset).

**Recovery:** tag `spike/599-data-eval-pre-clean-start` (commit
`f0789d0362302259a2674784ccc71a05d8b41bd4`); earlier spike-only snapshot tag
`spike/599-datasets-pre-manual-rebuild` (`b5731a3`).
