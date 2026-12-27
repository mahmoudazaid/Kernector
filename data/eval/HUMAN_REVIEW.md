# Consolidated human-review worksheet

Use [`HUMAN_REVIEW.csv`](HUMAN_REVIEW.csv) for draft labels across packages.
Per-package worksheets remain the source rows.

Follow [`REVIEW.md`](REVIEW.md). Do not invent reviewer identities or
approvals.

t153u review status is **REVIEW_READY**. Independent human reviewers are
unavailable. Ground Truth is not frozen.

t155u bound code-dependency source references to immutable source snapshots.
Labels remain draft. Snapshot provenance does not freeze Ground Truth.

## Consolidated review workflow

| Review item | Evidence | Proposed label | Reviewer 1 | Reviewer 2 | Disagreement | Owner decision | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Recorded on each HUMAN_REVIEW.csv row | Source references and missing evidence | Draft proposed label | empty | empty | empty | required | REVIEW_READY or blocked |

## Readiness matrix

Passing JSON layout or unit tests does not mark a benchmark ready.

| Benchmark | Available | Draft | Reviewed | Approved | Eligible | Blocked | Missing Evidence | Next Action |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RAG #102/#106 | 9 cases / 8 labels | 0 | committed_suite | unaccepted baseline | 8 labeled cases | live Judge baseline | live human review record | Keep independent; complete live review |
| RAG ShopNova #599 | 135 / 135 | 135 | 0 | 0 | 0 | protocol Draft | dual review, freeze | Two independent reviewers |
| Test Design #599 | 30 / 30 | 30 | 0 | 0 | 0 | protocol Draft | dual review, freeze | Two independent reviewers |
| Judge calibration #599 | 30 | 30 | 0 | 0 | 0 | protocol target 800 | 770 cases, dual review | Review 30; request remaining cases |
| Code dependencies | 30 candidates | 30 | 0 | 0 | 0 | REVIEW_READY; snapshot-bound draft labels pending owner review | dual review, freeze, impacted tests, missing planning cutoff | Review proposed classes, functions, relationships, and snapshot provenance |
| Change impact | 30 candidates | 30 | 0 | 0 | 0 | 30 blocked_missing_evidence | snapshots, cutoff, outcomes, reviewers | Provide historical snapshots; do not reconstruct |
| API contract historical | 5 pairs | 5 | single-author #733 | 0 | 0 | 4 pairs with invalid OpenAPI specs; dual review | independent OpenAPI validation, second reviewer | Dual-review; keep invalid pairs as validation-negative |
| API contract no-change | 9 identity pairs | 9 | 0 | 0 | 0 | 7 identity pairs on invalid specs; dual review | independent OpenAPI validation, dual review | Review identity pairs; exclude invalid specs from accuracy |
| API contract controlled | 38 candidates | 38 | mutation intent | 0 | 0 | 10 `NOT_APPLICABLE`; private bodies local-only | dual review | Review mutation intent; exclude `NOT_APPLICABLE` from accuracy |
| API downstream impact | 52 rows | 52 | 0 | 0 | 0 | 52 `NOT_APPLICABLE` | consumers and cross-source evidence | Bind real consumer evidence or keep NOT_APPLICABLE |

## Owner decisions required

1. Reapprove or reject ShopNova corpus hash drift. Approved freeze stays blocked until then.
2. Review code-dependency reference labels independently of Graphify and Kernector predictions.
3. Provide verifiable planning-time snapshots, evidence cutoffs, and outcome evidence for change-impact cases. Do not reconstruct snapshots from current tickets.
4. Assign two independent human reviewers for #734-governed packages. Do not simulate reviewers.
5. Dual-review #599 RAG, test-design, and judge-calibration draft labels without regenerating answers.
6. Dual-review OpenAPI historical, no-change, and controlled-mutation labels. Keep private spec bodies local. Independent `openapi_spec_validator` results record 7 of 9 public specifications as invalid; those pairs stay validation-negative and out of breaking-change accuracy. Controlled-change applicability remains 38 candidate / 28 executed / 10 `NOT_APPLICABLE`.
7. Supply API consumer and cross-source evidence before any downstream-impact claim.
8. Decide whether judge calibration must reach the protocol target of 800 cases before freeze.
9. Keep tuning and held-out IDs unchanged unless a new freeze is approved.
10. Approve dataset hashes after review. Freeze only after those approvals. Do not freeze Ground Truth automatically.
11. Independently review snapshot-bound code-dependency source references, modified/untracked file status, cited DocType JSON schemas, and remaining uncertainty. Do not treat Graphify predictions as Ground Truth.
12. Keep historical Graphify indexes marked unverified. A later snapshot-bound rebuild does not prove historical A-H2 run contents.

Previous verified human decisions are reused only where provenance already exists. No reviewer identities, approvals, timestamps, or adjudication records were fabricated.
