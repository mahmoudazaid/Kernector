# Code-dependencies benchmark (Graphify)

Thirty ShopNova review-candidate scenarios reused from #733 diagnostic
file labels. Labels were prepared independently of Graphify outputs and
Kernector predictions. Retrieval scores are excluded from ground truth.

Graphify retrieval scoring stays separate from end-to-end impact scoring.
Shared retrieval comparisons must match equivalent evidence entities and
source access.

| File | Role |
| --- | --- |
| `cases.json` | Ticket references and dataset pins. No expected files. |
| `ground_truth.json` | Draft proposed files, classes, functions, and relationships. |
| `rubric.json` | Impact dimensions and retrieval-comparison rules. |
| `manifest.json` | Tuning/held-out split and provenance. |
| `review_worksheet.csv` | Human review worksheet. |

Proposed classes, functions, dependency edges, and relationship types
are recorded for owner review. Impacted tests remain unconfirmed.
Negative cases `SHN-1030`, `SHN-1031`, and `SHN-1056` are `NOT_APPLICABLE`.
Cross-component cases are `SHN-187`, `SHN-533`, and `SHN-337`.

This directory is not a completed benchmark. Ground truth remains unfrozen pending owner review.

t153u review packets are REVIEW_READY. Independent human reviewers are unavailable. Ground truth remains unfrozen.

t155u binds independent source references to:

- ShopNova snapshot `kernector.datasets.shopnova.source_snapshot.v1`
- ERPNext snapshot `kernector.datasets.erpnext.source_snapshot.v1`
- Frappe pin `kernector.datasets.frappe.source_pin.v1`

Case IDs, tuning/held-out splits, expected impacted files, and candidate
function inventories are unchanged. Candidate inventories remain distinct from
impacted-function labels. Cited DocType JSON schemas are recorded as source
references only; they are not promoted into expected impacts without
independent justification. Labels stay draft until independent human review.
