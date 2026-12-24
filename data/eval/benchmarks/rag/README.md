# RAG benchmark

Reusable #102/#106 suite. Prediction inputs are separate from ground truth.
This suite remains independent of the draft #599 ShopNova package in
[`shopnova_599/`](shopnova_599/).

| File | Role |
| --- | --- |
| `cases.json` | Queries and case metadata. No expected labels. |
| `ground_truth.json` | Existing committed labels only. `approval_status` is `committed_suite`. |
| `baselines/rag-judge-baseline.json` | Unaccepted placeholder until a live human review. |
| `human_review.md` | DoD live-review record (not filled by pytest). |
| `rubric.json` | Suite scoring notes. |
| `manifest.json` | Dataset pin and file hashes. |
| `review_worksheet.csv` | Human review worksheet. |

`presentation.cli.evaluate` loads `cases.json` and merges `ground_truth.json` by case id.
Combined case files that already contain labels remain valid for tests.

The #102/#106 committed suite is not the 135-case ShopNova RAG benchmark.
`shopnova_599/` holds draft review candidates only.
