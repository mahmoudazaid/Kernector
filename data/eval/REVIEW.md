# Ground-truth review and approval workflow

Draft labels in this tree are review candidates. Passing unit tests or
the presence of JSON files does **not** make a benchmark ready.

Issue: [#758](https://github.com/mahmoudazaid/Kernector/issues/758).
PR: [#759](https://github.com/mahmoudazaid/Kernector/pull/759).

## Status vocabulary

| Status | Meaning |
| --- | --- |
| `draft` | Copied or prepared for human review. Not approved. |
| `blocked_missing_evidence` | Required evidence is absent. Case stays ineligible. |
| `dual_reviewed` | Two independent human reviewers recorded matching decisions. |
| `approved` | Dual review plus owner approval and evidence-integrity gates passed. Freeze may follow. |
| `frozen` | Owner-approved freeze after dual review and hash checks. |

No current package is `dual_reviewed`, `approved`, or `frozen`.

## Required reviewers

Where the governing protocol requires dual review:

1. Reviewer A records a decision, identity, and timestamp.
2. Reviewer B independently records a decision, identity, and timestamp.
3. Reviewer A and Reviewer B must be distinct people.
4. Simulated reviewers, empty names, and fabricated approvals are invalid.

#599 protocol is Draft. #734 PROTOCOL requires two independent reviewers
before a core case is eligible. OpenAPI #733 labels remain single-author.

## Disagreement and adjudication

Use the package `review_worksheet.csv` and the consolidated
[`HUMAN_REVIEW.csv`](HUMAN_REVIEW.csv):

1. If Reviewer A and Reviewer B agree, record the shared decision.
2. If they disagree, set `disagreement_notes` and leave the case unfrozen.
3. An owner-designated adjudicator records `adjudicator` and
   `adjudication_decision`.
4. Adjudication does not itself freeze the dataset.

## Freeze gates

A package may be frozen only when all of the following are true:

- Required reviewers completed dual review.
- Case IDs, dataset hashes, and provenance still match the reviewed bytes.
- Eligibility and acceptance gates for that protocol are met.
- ShopNova hash drift, if applicable, has explicit owner reapproval of the
  observed corpus hash.
- Distinct reviewer identities, recorded decisions, adjudication when
  reviewers disagree, and owner approval are present.
- `gt_freeze_id` is assigned only after those approvals. Draft packages
  remain unapproved until that lifecycle completes.

`require_approved_corpus` and the shared freeze contract still fail closed
while `integrity_status` is `corpus_hash_drift_awaiting_reapproval`.

## Prediction isolation

Prediction adapters load `cases.json` only, through
`shared.loaders.prediction.load_prediction_cases`. Workload allowlists and
recursive gold-label checks reject nested leakage. Mutation identifiers that
reveal expected answers are replaced with opaque prediction IDs. Label files
stay outside that path. Tuning and held-out IDs stay recorded on the package
manifest.

## Owner hash-drift approval

ShopNova observed SHA-256
`216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195`
differs from the previously approved pin
`5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`.
Owner reapproval is required before any approved freeze.
