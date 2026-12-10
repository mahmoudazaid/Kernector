# Evaluation platform spike (#599)

**Status:** Pending Manual Dataset Rebuild

| Asset | Location |
| --- | --- |
| Protocol (objectives, criteria, gates) | `docs/spikes/599-evaluation-platform/PROTOCOL.md` |
| Legacy integration audit | `docs/spikes/599-evaluation-platform/legacy-audit.md` |
| Shared spike fixtures | `data/eval/spikes/599/` _(empty — rebuild pending)_ |
| Capture / validate helpers | `spikes/shared_599/` _(expect missing inputs until rebuild)_ |
| Product eval corpus/cases (preserved) | `data/eval/corpus.json`, `data/eval/cases.json` |

#680 (Langfuse) and #681 (LangSmith) stay blocked for comparative evaluation until
new shared datasets and PROTOCOL freeze are explicitly approved.

**Recovery of deleted fixtures:** tag `spike/599-datasets-pre-manual-rebuild`
(commit `b5731a337f72066a3ca3d40ac8a0215e5eac8621`).
