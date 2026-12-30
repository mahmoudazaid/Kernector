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
| `ground_truth.json` | Draft expected files plus unconfirmed class/function inventories. |
| `rubric.json` | Impact dimensions and retrieval-comparison rules. |
| `manifest.json` | Tuning/held-out split and provenance. |
| `review_worksheet.csv` | Human review worksheet. |

Expected classes, functions, dependency edges, relationship types, and
impacted tests remain unconfirmed pending review. Negative cases
`SHN-1030`, `SHN-1031`, and `SHN-1056` are `NOT_APPLICABLE`.
Cross-component cases are `SHN-187`, `SHN-533`, and `SHN-337`.

This directory is not a completed benchmark.
