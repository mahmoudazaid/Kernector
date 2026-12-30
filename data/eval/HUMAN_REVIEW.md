# Consolidated human-review worksheet

Use [`HUMAN_REVIEW.csv`](HUMAN_REVIEW.csv) for draft labels across packages.
Per-package worksheets remain the source rows.

Follow [`REVIEW.md`](REVIEW.md). Do not invent reviewer identities or
approvals.

All 30 code-dependency cases have owner dispositions. Independent human
reviewers are unavailable. Ground Truth is not frozen.

t155u bound code-dependency source references to immutable source snapshots.
Labels remain draft. Snapshot provenance does not freeze Ground Truth.

t169u prepared 30 prospective proposed-change scenarios in
`benchmarks/code_dependencies/v2/` and 8 controlled OpenAPI revision pairs
in `benchmarks/api_contract/v2/`. Those rows are prospective or controlled.
They are not historical. Eligible freeze count is 0. Labels stay draft
pending owner review. Graphify and oasdiff predictions were not used to
label these cases.

t170u applied owner findings to those existing v2 packages. Keep and
preserve cases stay supporting when current behavior already holds.
PROS-017 separates a test-assertion change from production-code impact.
Existing schema and CSS registration stay supporting evidence.
Prediction queries omit unique field and SKU tokens. Independent YAML
review records remove-completion-model-required as non-breaking for
existing clients. Controlled draft split is 3 breaking / 5 non-breaking.
A bounded diagnostic comparison used identical prospective queries and
OpenAPI pair bytes. Retrieval, dependency, and contract-classification
metrics stay separate from end-to-end impact. Config A ask classification
and Config G MCP session were blocked rather than simulated. Historical
#733 results were not overwritten. Eligible freeze count remains 0.

All 30 code-dependency cases were relabeled with the finalized rubric.
Review them in [`benchmarks/code_dependencies/review_worksheet.csv`](benchmarks/code_dependencies/review_worksheet.csv),
in six batches of five. Batches 1–6 owner decisions are recorded.
Earlier SHN-187 decisions (**NEEDS_EVIDENCE** and **APPROVE_WITH_CORRECTIONS**)
are retained as audit history. `SHN-187`, `SHN-533`, `SHN-337` and `SHN-1037`
have owner **APPROVE** on their current labels. Owner-reviewed
**NEEDS_EVIDENCE** cases stay draft with the affected scoring dimensions
unscored until the requested evidence is supplied. `SHN-1030`, `SHN-1031` and `SHN-1056`
applicability is unconfirmed. Empty retrieval gold, including `SHN-1036`,
stays unscored and is not a true negative. Missing snapshot data sources are requested
once on the evidence checklist in `ground_truth.json`. `SHN-508` (test
evidence) and `SHN-1012`–`SHN-1014` and `SHN-1024` (diagnostic cancelled tickets) are
excluded from acceptance scoring and are not true negatives.
Dual review was not recorded. AI-assisted inspection is not an independent
human reviewer.

Replacement candidates `SHN-662`, `SHN-681` and `SHN-938` are owner-approved
as candidates only. They are not inserted into the current 30. Independent
review and leakage checks remain pending.

## Diagnostic versus acceptance-grade

Historical Graphify scores, t137u oasdiff identity scores, t143u summaries,
and controlled-change execution records are **diagnostic**. They are not
acceptance-grade. Acceptance-grade results require dual review, owner hash
approval, and freeze. No current draft package is acceptance-grade.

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
| Code dependencies | 30 candidates | 30 | 0 | 0 | 0 | owner-reviewed draft labels | dual review, freeze, impacted tests, missing planning cutoff | Supply requested evidence; dual-review |
| Code dependencies prospective v2 | 30 prospective | 30 | 0 | 0 | 0 | 30 draft prospective; eligible freeze count is 0 | dual review, freeze, owner review; ShopNova snapshot has no unit tests | Owner-review prospective labels; do not treat as historical |
| Change impact v1 | 30 candidates | 30 | 0 | 0 | 0 | 30 blocked_missing_evidence | snapshots, cutoff, outcomes, reviewers | Provide historical snapshots; do not reconstruct |
| Change impact v2 | 33 candidates | 33 | 0 | 0 | 0 | 33 blocked_missing_evidence | snapshots, cutoff, outcomes, reviewers, replacement leakage | Provide historical snapshots; do not reconstruct |
| API contract historical v1 | 5 pairs | 5 | single-author #733 | 0 | 0 | 4 pairs with invalid OpenAPI specs; dual review | independent OpenAPI validation, second reviewer | Dual-review; keep invalid pairs as validation-negative |
| API contract historical v2 | 2 new pairs | 2 | single-author | 0 | 0 | 1 validation-negative pair; dual review | independent OpenAPI validation, consumer evidence | Dual-review; keep invalid pair validation-negative |
| API contract controlled v2 | 8 controlled pairs | 8 | 0 | 0 | 0 | 3 breaking / 5 non-breaking draft; eligible freeze count is 0 | dual review, freeze, API consumers | Owner-review controlled labels; keep separate from historical pairs |
| API contract no-change | 9 identity pairs | 9 | 0 | 0 | 0 | 7 identity pairs on invalid specs; dual review | independent OpenAPI validation, dual review | Review identity pairs; exclude invalid specs from accuracy |
| API contract controlled | 38 candidates | 38 | mutation intent | 0 | 0 | 10 `NOT_APPLICABLE`; private bodies local-only | dual review | Review mutation intent; exclude `NOT_APPLICABLE` from accuracy |
| API downstream impact | 52 v1 / 15 v2 rows | 67 | 0 | 0 | 0 | 67 `UNKNOWN` | consumers and cross-source evidence | Bind real consumer evidence; keep UNKNOWN until then |

## Owner decisions required

1. Reapprove or reject ShopNova corpus hash drift. Approved freeze stays blocked until then.
2. Review code-dependency reference labels independently of Graphify and Kernector predictions.
3. Provide verifiable planning-time snapshots, evidence cutoffs, and outcome evidence for change-impact cases. Do not reconstruct snapshots from current tickets.
4. Assign two independent human reviewers for #734-governed packages. Do not simulate reviewers.
5. Dual-review #599 RAG, test-design, and judge-calibration draft labels without regenerating answers.
6. Dual-review OpenAPI historical, no-change, and controlled-mutation labels. Keep private spec bodies local. Independent `openapi_spec_validator` results record 7 of 9 v1 public specifications as invalid; those pairs stay validation-negative and out of breaking-change accuracy. Controlled-change applicability remains 38 candidate / 28 executed / 10 `NOT_APPLICABLE`.
7. Supply API consumer and cross-source evidence before any downstream-impact claim.
8. Decide whether judge calibration must reach the protocol target of 800 cases before freeze.
9. Keep tuning and held-out IDs unchanged unless a new freeze is approved.
10. Approve dataset hashes after review. Freeze only after those approvals. Do not freeze Ground Truth automatically.
11. Independently review snapshot-bound code-dependency source references, modified/untracked file status, cited DocType JSON schemas, and remaining uncertainty. Do not treat Graphify predictions as Ground Truth.
12. Keep historical Graphify indexes marked unverified. A later snapshot-bound rebuild does not prove historical A-H2 run contents.
13. Independently review replacement candidates SHN-662, SHN-681 and SHN-938 and complete leakage checks before any later freeze proposal.
14. Review the 30 prospective Graphify scenarios and 8 controlled OpenAPI pairs after the t170u finding corrections. Do not freeze or approve labels automatically.

Previous verified human decisions are reused only where provenance already exists. No reviewer identities, approvals, timestamps, or adjudication records were fabricated.

## Consolidated missing-data checklist

Owner action is required for every item below. Do not reconstruct missing evidence.

- ShopNova corpus hash drift: reapprove or reject observed `216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195` versus approved `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`.
- Historical planning-time snapshots: supply revision IDs, content hashes, timestamps, and explicit evidence cutoffs. Do not reconstruct snapshots from current tickets.
- Two independent human reviewers: assign reviewers for code dependencies, change impact, OpenAPI, and #599 packages. Do not simulate reviewers.
- OpenAPI consumer evidence: bind independently verified consumer, Jira, source, test, and documentation evidence before any downstream claim. Until then downstream rows stay UNKNOWN.
- Replacement candidate leakage: independently review SHN-662, SHN-681 and SHN-938 and complete leakage checks. Observed snapshot hits are recorded; the checks remain pending.
- Eligible change-impact floor: PROTOCOL requires at least 30 eligible dual-reviewed core cases. Current eligible count is 0. Supply genuine historical evidence; do not fabricate eligibility.
- Independent OpenAPI validation: keep invalid public specs validation-negative. Dual-review remaining valid pairs. Do not weaken validation.
- Graphify indexes: keep historical indexes unverified until an owner-approved snapshot-bound rebuild.
- Missing Jira descriptions, acceptance criteria, and linked tests listed on the code-dependency evidence checklist.
- Snapshot-absent data sources: routing, Stock Availability API, handshake telemetry, throughput, priority queue, nginx configuration.
- Applicability remains unconfirmed for SHN-1030, SHN-1031 and SHN-1056 until scope evidence exists.
- Config G / private-spec bodies stay local-only.
- Dataset hash approval and freeze remain blocked.
- Prospective Graphify v2: 30 draft scenarios. Eligible freeze count is 0. ShopNova snapshot has no unit tests. Native ERPNext/Frappe tests are cited only where a scenario touches that native behavior.
- Controlled OpenAPI v2: 8 independently valid revision pairs (3 breaking, 5 non-breaking) derived from the public `openai_8fc7` spec. Genuine historical pairs stay separate. Consumer impact remains UNKNOWN. Verified API consumers and impacted tests are missing.
