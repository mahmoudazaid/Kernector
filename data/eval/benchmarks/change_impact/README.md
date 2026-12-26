# Change-impact benchmark

Thirty ShopNova candidate cases prepared against the #734 PROTOCOL.
Eligible core count is **0**. Historical planning-time snapshots are
unavailable. ShopNova git contains one commit, so historical code snapshots
cannot be recovered. Jira CSV current-state columns were not used to
reconstruct planning-time tickets. Current ticket content was not used to
reconstruct snapshots.

Eligibility and acceptance gates were not relaxed. Dual-review capacity
is unavailable. Expected impacts stay unset until independent evidence
and two reviewers exist.

| File | Role |
| --- | --- |
| `cases.json` | Candidate IDs. Snapshot and cutoff fields are null. |
| `ground_truth.json` | Draft rows marked `blocked_missing_evidence`. |
| `eligibility.json` | Per-case blocking gaps and requested evidence. |
| `rubric.json` | Core dimensions and scoring floor. |
| `manifest.json` | Dataset pin, split, and draft status. |
| `review_worksheet.csv` | Human review worksheet. |

The evaluated dataset is ShopNova v1. ERPNext/Frappe source is used by
the code-dependencies package, not as a planning-time ticket dataset.
This directory is not a completed benchmark.
