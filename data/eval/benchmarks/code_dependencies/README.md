# Code-dependencies benchmark (Graphify)

Thirty ShopNova review-candidate scenarios reused from #733 diagnostic
file labels. Labels were prepared independently of Graphify outputs and
Kernector predictions. Retrieval scores are excluded from ground truth.

Graphify retrieval scoring stays separate from end-to-end impact scoring.
Shared retrieval comparisons must match equivalent evidence entities and
source access.

Ground Truth uses three impact labels:

- `REQUIRED_IMPACT`: modification reasonably necessary to satisfy the requirement. These are the only mandatory recall targets and are mirrored in the `expected_*` fields.
- `POSSIBLE_IMPACT`: implementation-dependent modification with supporting evidence. Optional alternatives that are neither required nor penalized.
- `SUPPORTING_EVIDENCE`: relevant context without an expected modification.

Verified dependencies, unrelated evidence, missing evidence and observed
changes stay separate. Expected impact does not require the requested
feature to already be implemented, and expected test impacts do not require
implementation revision pairs. A linked test that already specifies the
intended behavior is supporting evidence. Unknown impacts are abstained and are not
true negatives. Current-snapshot analysis is distinct from historical
planning-time evaluation, which requires an evidence cutoff.

| File | Role |
| --- | --- |
| `cases.json` | Ticket references and dataset pins. No expected files. |
| `ground_truth.json` | Draft proposed files, classes, functions, and relationships. |
| `rubric.json` | Label categories, scoring dimensions, and retrieval-comparison rules. |
| `manifest.json` | Tuning/held-out split and provenance. |
| `review_worksheet.csv` | Consolidated human review worksheet, batched by readiness. |

All 30 cases were relabeled with the finalized rubric from the Jira tickets,
linked tests and snapshot-bound source. Previous labels are kept in
`previous_proposed_labels`. Negative case `SHN-1056` is
proposed `NOT_APPLICABLE`. `SHN-1030` has `UNCONFIRMED` applicability, and its
withdrawn unrelated assertions are kept in `previous_proposed_labels`.
`SHN-1030`, `SHN-1031` and `SHN-1056` have unconfirmed applicability; all three scoring dimensions are unknown and no unaffected
targets are verified. Independently verified retrieval files stay in
retrieval scoring when an impact label moves to possible. Missing snapshot
data sources are requested once on `evidence_checklist`.
Cross-component cases are `SHN-187`, `SHN-533`, and `SHN-337`.

`review_worksheet.csv` pins reviewed Batches 1–6 in their original
order. Overall readiness is `READY_FOR_APPROVAL` (4), `NEEDS_CORRECTIONS` (1) and `NEEDS_EVIDENCE` (25).
Readiness is an AI-assisted recommendation and is not an approval.
Owner-reviewed `NEEDS_EVIDENCE` cases stay draft. Empty retrieval gold stays unscored and is not a true negative. For `SHN-1023`, `SHN-1025`, `SHN-1026`, `SHN-1027`, `SHN-1028`,
`SHN-1034`, `SHN-1038`, `SHN-1039`, `SHN-1040`, `SHN-1041`, `SHN-1042`,
`SHN-1044` and `SHN-738`, end-to-end impact is unscored until the requested
evidence is supplied. `SHN-1044` keeps its schema impacts as unapproved draft
candidates until an owner decides the `SHN-563` versus `SHN-703` conflict.

`SHN-508` is `test_evidence` for `SHN-187`. Cancelled tickets `SHN-1012`,
`SHN-1013`, `SHN-1014` and `SHN-1024` are `diagnostic` cases until their historical scope
and impact are verified. These five cases keep their IDs, splits and verified
evidence, have `acceptance_scoring_included: false`, and are not true negatives.

This directory is not a completed benchmark. Ground truth remains unfrozen pending owner review.
Independent human reviewers are unavailable and dual review was not recorded.

SHN-187's earlier `NEEDS_EVIDENCE` decision and both `APPROVE_WITH_CORRECTIONS`
decisions are retained in `review_audit_history`. Batches 1–6
owner decisions are recorded against the reviewed label versions. Batch 5
and Batch 6 entries are owner dispositions only. Historical Graphify scores remain diagnostic, not acceptance-grade. `SHN-187`,
`SHN-533`, `SHN-337` and `SHN-1037` have owner `APPROVE` on their current
labels.

t155u binds independent source references to:

- ShopNova snapshot `kernector.datasets.shopnova.source_snapshot.v1`
- ERPNext snapshot `kernector.datasets.erpnext.source_snapshot.v1`
- Frappe pin `kernector.datasets.frappe.source_pin.v1`

Case IDs, tuning/held-out splits, and source snapshot pins are unchanged.
Candidate inventories remain distinct from impacted-function labels. Cited
DocType JSON schemas are supporting evidence; they are not promoted into
expected impacts without independent justification. Labels stay draft until
independent human review.
