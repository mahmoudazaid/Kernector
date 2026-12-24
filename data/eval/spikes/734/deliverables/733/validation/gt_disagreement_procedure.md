# Ground-truth disagreement procedure (#733)

Independent dual review is required before any case becomes acceptance-eligible.
Evaluated-system predictions are not labels. Frozen acceptance labels are not
edited to improve scores.

## Roles

- Reviewer A and Reviewer B review independently. Neither sees the other decision
  until both worksheets are complete.
- The owner resolves disagreements. Agents do not approve hashes or simulate
  reviewers.

## Procedure

1. Freeze the dataset version and hash. Record the evidence cutoff.
2. Each reviewer records expected findings, impacted entities, supporting
   evidence, and applicable capabilities.
3. If the two decisions match, the case is dual-reviewed.
4. If they differ, record the disagreement without changing either original
   decision.
5. The owner issues a resolution. Until then the case remains ineligible.
6. Acceptance runs use only dual-reviewed eligible core cases.

## Hash drift

ShopNova observed hash
`216d60511d5a8b5da7e97abdcf340c0b0a0416cab0536356edde26585aed5195`
differs from approved hash
`5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`.
Owner reapproval is required before acceptance freeze.
