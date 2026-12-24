# RAG benchmark

Reusable #102/#106 suite. Prediction inputs are separate from ground truth.

| File | Role |
| --- | --- |
| `cases.json` | Queries and case metadata. No expected labels. |
| `ground_truth.json` | Existing committed labels only. `approval_status` is `committed_suite`. |
| `baselines/rag-judge-baseline.json` | Unaccepted placeholder until a live human review. |
| `human_review.md` | DoD live-review record (not filled by pytest). |

`presentation.cli.evaluate` loads `cases.json` and merges `ground_truth.json` by case id.
Combined case files that already contain labels remain valid for tests.
