# Evaluation platform spike (#599)

**Status:** Pending Manual Dataset Rebuild

| Asset | Location |
| --- | --- |
| Protocol (objectives, criteria, gates) | `docs/spikes/599-evaluation-platform/PROTOCOL.md` |
| Legacy integration audit | `docs/spikes/599-evaluation-platform/legacy-audit.md` |
| Evaluation datasets | `data/eval/` _(removed — rebuild from scratch)_ |
| Capture / validate helpers | `spikes/shared_599/` _(expect missing inputs until rebuild)_ |

#680 (Langfuse) and #681 (LangSmith) stay blocked for comparative evaluation until
new shared datasets and PROTOCOL freeze are explicitly approved.

Judge / eval quality review: Epic #74 → #484, #482 (code not changed by this reset).

**Recovery:** tag `spike/599-data-eval-pre-clean-start` (commit
`f0789d0362302259a2674784ccc71a05d8b41bd4`); earlier spike-only snapshot tag
`spike/599-datasets-pre-manual-rebuild` (`b5731a3`).
