# API downstream-impact benchmark

Cross-source scenarios linking API changes to consumers, Jira work items,
source dependencies, tests, and documentation.

Every current row is `UNKNOWN`. Downstream impact is not claimed
because consumer and cross-source evidence is missing. `UNKNOWN` is
not `NOT_APPLICABLE` and is not a true negative.

| File | Role |
| --- | --- |
| `cases.json` | API case references and dataset pins. |
| `ground_truth.json` | Empty expected downstream sets plus missing-evidence notes. |
| `rubric.json` | Claim rule: no evidence, no impact claim. |
| `manifest.json` | Link to the API contract package. |
| `review_worksheet.csv` | Human review worksheet. |

This directory is not a completed benchmark.
