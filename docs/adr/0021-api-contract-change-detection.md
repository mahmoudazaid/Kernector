# ADR 0021: API contract change detection

## Status

**Proposed** — [#735](https://github.com/mahmoudazaid/Kernector/issues/735)
(2026-12-14). Story N2.1 under Feature
[#726](https://github.com/mahmoudazaid/Kernector/issues/726).

This ADR stays **Proposed** until **Gate B** (owner approval after PoC
evidence). Merge of the implementing PR does **not** Accept this ADR.
Dependent Stories [#736](https://github.com/mahmoudazaid/Kernector/issues/736)–[#738](https://github.com/mahmoudazaid/Kernector/issues/738)
must not treat this document as Accepted until Gate B.

ADR numbering: [ADR 0018](0018-client-mediated-work-item-execution.md) is
reserved. [ADR 0020](0020-citation-navigation.md) is Accepted. This decision
is **0021**.

## Context

Kernector needs provider- and framework-agnostic ports to normalize and compare
API specifications (Swagger 2.0, OpenAPI 3.0.x / 3.1.x) so later Stories can
persist revisions and report compatibility without leaking tool-specific types
into domain or application layers.

Constraints from existing decisions:

- Domain-agnostic core ([ADR 0001](0001-domain-agnostic-knowledge-foundation.md)).
- Group by concern ([ADR 0008](0008-group-modules-by-concern.md)) —
  `domain/contract_change/`, never layer root.
- Project Intelligence ([ADR 0011](0011-project-intelligence-foundation.md)) —
  pack owns `api_contract` context vocabulary; core owns comparison ports.
- Fingerprints ([ADR 0012](0012-document-identity-fingerprints-sync-state.md)) —
  reuse `fingerprint_text` / content fingerprint vocabulary; no parallel hash.
- Trusted workspace ([ADR 0014](0014-trusted-workspace-context.md)) — boundary
  awareness for later N2.3 persistence only.
- Governance ([ADR 0017](0017-architecture-governance-and-extension-standards.md))
  §1 — new external comparison tooling requires this ADR.

[#735](https://github.com/mahmoudazaid/Kernector/issues/735) delivers **ADR +
domain ports/DTOs + architecture tests + spike-only oasdiff PoC**. No
production converter (#736), revision store (#737), or comparison adapter
(#738).

## Decision

### D1. Placement

Contracts live in the domain-agnostic core package
`domain/contract_change/` (`models.py`, `ports.py`). Software Delivery pack
may later *consume* evidence; it does not own comparison Protocols.

### D2. Normalization port

`SpecificationNormalizer.normalize(document: ContractDocumentInput) -> NormalizationSuccess | NormalizationFailure`.

- `NormalizationSuccess` is allowed **only** when
  `fidelity ∈ {exact, equivalent}` (lossless). Constructor rejects
  `lossy` / `unsupported` / `invalid`.
- `fidelity=lossy` → `NormalizationFailure(code=normalization_loss)`.
- Swagger 2.0 in #735 → `NormalizationFailure(code=conversion_required)`
  (no converter).
- Callers may invoke comparison only with specs from `NormalizationSuccess`.

### D3. Comparison port

`ContractChangeSource.compare(*, baseline: NormalizedContractSpec, candidate: NormalizedContractSpec) -> ContractChangeEvidence`.

- Direction is **baseline → candidate** only.
- `ContractChangeEvidence` is the **only** return type (success and failure).
- No oasdiff or converter types in domain/application.

### D4. Classification and change status

- `CompatibilityClassification`: `breaking | non_breaking | unknown`.
- `ChangeStatus`: `changed | unchanged | unknown`.
- For `unknown`, mandatory closed `UnknownReasonCode`:
  `unsupported_version | unsupported_feature | comparison_failed |
  incomplete_comparison | normalization_loss | external_ref_unresolved |
  unconfirmed_change`.
- **WARN ≠ incomplete.** Item `severity=warn` does not imply
  `completeness=incomplete`.
- Incomplete or unsuccessful comparison must **never** be `non_breaking`.
- Never set `change_status` to `changed` or `unchanged` when comparison
  failed or was inconclusive.

### D5. Normalization failure → evidence mapping

When orchestration cannot call `compare`, emit `ContractChangeEvidence`:

| NormalizationFailure.code | classification | reason_code | change_status | completeness |
| --- | --- | --- | --- | --- |
| `normalization_loss` | `unknown` | `normalization_loss` | `unknown` | `complete` |
| `unsupported_version` | `unknown` | `unsupported_version` | `unknown` | `complete` |
| `unsupported_feature` | `unknown` | `unsupported_feature` | `unknown` | `complete` |
| `conversion_required` | `unknown` | `unsupported_feature` | `unknown` | `complete` |
| `invalid_spec` | `unknown` | `comparison_failed` | `unknown` | `complete` |
| `parse_error` | `unknown` | `comparison_failed` | `unknown` | `complete` |

### D6. Constructor invariants

Valid combinations (invalid combinations raise `DomainValidationError`):

- `classification=unknown` ⇒ `reason_code is not None`, `change_status=unknown`
- `classification=non_breaking` ⇒ `reason_code is None`,
  `change_status ∈ {changed, unchanged}`, `completeness=complete`
- `classification=breaking` ⇒ `reason_code is None`, `change_status=changed`,
  `completeness ∈ {complete, incomplete}`
- `change_status=unchanged` ⇒ `classification=non_breaking`, no breaking
  items, `completeness=complete`
- `change_status=changed` ⇒ `classification ∈ {breaking, non_breaking}`
- `change_status=unknown` ⇒ `classification=unknown`
- `completeness=incomplete` ⇒ `classification ∈ {breaking, unknown}`

### D7. Evidence shape (no persistence)

`ContractChangeItem`: `change_id`, `location`, `classification`,
`severity` (`err|warn|info|unknown`), `summary`, `provenance`.

`ContractChangeEvidence`: fingerprints, `direction="baseline_to_candidate"`,
`classification`, `reason_code`, `change_status`, `changes`, `completeness`,
`detector`.

Overall rollup: any positively established breaking item ⇒ overall `breaking`
+ `changed` (even if incomplete); else unsuccessful/incomplete/unconfirmed ⇒
`unknown` + `change_status=unknown`; else only non-breaking completed findings
⇒ `non_breaking` + `changed`; else identical completed ⇒ `non_breaking` +
`unchanged`.

### D8. oasdiff as first adapter candidate (spike evaluation)

**Candidate:** [oasdiff](https://github.com/oasdiff/oasdiff) for #738
production adapter after Gate B and PoC gates.

| Claim | Status |
| --- | --- |
| Release **v1.44.0** exists | **Verified** (GitHub Releases, tag 2026-12-13) |
| Licence **Apache-2.0** | **Verified** (upstream LICENSE) |
| Image tag `tufin/oasdiff:v1.44.0` linux/amd64 + linux/arm64 | **Verified** (Docker Hub; multi-arch index) |
| Multi-arch index digest | **Verified** — `tufin/oasdiff@sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456` (linux/amd64 manifest `sha256:3e545fc75ea5c5351c01f63adca5e48480f25c6c50b16387212ae1babfb597e2`; linux/arm64 `sha256:26e114eb234be1e61412fd9cd7cd640ede69d35935b224128e0aa333f2d70f78`) |
| CLI exit-code mapping | **Measured** — JSON `-f json` alone may exit 0 with ERR findings; PoC uses `--fail-on ERR` so exit 1 when ERR present; numeric JSON `level` 3=ERR, 2=WARN, 1=INFO |
| WARN / INFO-only deltas | **Measured** — `breaking` omits INFO-only; PoC uses `changelog` for `warn_only_completed` → `unknown` + `unconfirmed_change` |

**Self-hosted constraint:** no external transmission of specifications. PoC
and future adapters must run offline (`--network=none` after pre-pull), local
paths only, forbid `--open` / hosted uploads. Invoke by digest after
verification; fail closed on digest drift.

**Packaging:** Docker image preferred for reproducible pin; spike under
`docs/spikes/735-api-contract-change/`. Production adapter remains #738.

### D9. PoC protocol (acceptance gates, not verified capabilities)

Spike-only under `docs/spikes/735-api-contract-change/` +
`test/spikes/735_api_contract_change/`. Not a production adapter.

**Fixture distribution (≥50 distinct labelled cases):**

| Bucket | Min |
| --- | --- |
| `breaking` | 15 (≥≥5 multi-change with ≥2 gold breaking items each) |
| `non_breaking` (changed) | 12 |
| `unchanged` | 5 |
| `invalid_or_unsupported` | 10 |
| `incomplete` | 3 (true truncated/partial only) |
| `warn_only_completed` | 5 |
| OpenAPI 3.0 labelled | ≥20 |
| OpenAPI 3.1 labelled | ≥20 |
| Local `$ref` schema changes | ≥3 |

**Case-level gates:** breaking recall 100%; breaking precision ≥95%; overall
accuracy ≥95%; unchanged detection 100%; invalid/unsupported/incomplete safe
handling 100% (never `non_breaking`); repeatability 100%; transmission 0;
unauthorized file access 0; P95 ≤2.0s (R=30, medium contract).

**Item-level gates:** breaking-change recall 100%; precision ≥95%.

**Non-waivable (block oasdiff #738 GO until resolved):** unsafe `non_breaking`
on incomplete/unsuccessful/invalid; case or item breaking recall <100%;
transmission >0; unauthorized filesystem access >0.

**Negotiable (explicit owner decision, no auto-approve):** precision,
accuracy, P95, packaging/digest logistics, repeatability process issues after
safety holds.

Engine metrics use **only** real oasdiff PoC outcomes. Synthetic domain tests
must not contribute to accuracy/recall/precision.

Automated PROTOCOL validation must recount cases, verify fixture hashes,
require evidence artifacts, recalculate metrics, and hard-fail non-waivable
gates.

### D9.1 Measured PoC results (2026-12-14, still Proposed)

Evidence: `docs/spikes/735-api-contract-change/evidence/gate_report.json`
(pin `tufin/oasdiff:v1.44.0` / index digest above). **53** labelled cases
(breaking 18, non_breaking 12, unchanged 5, invalid_or_unsupported 10,
incomplete 3, warn_only_completed 5; OpenAPI 3.0×25, 3.1×22).

| Metric | Gate | Measured |
| --- | --- | --- |
| Case breaking recall | 100% (non-waivable) | **1.0** |
| Case breaking precision | ≥0.95 | **1.0** |
| Item breaking recall | 100% (non-waivable) | **1.0** |
| Item breaking precision | ≥0.95 | **1.0** |
| Overall accuracy | ≥0.95 | **1.0** |
| Unchanged detection | 100% | **1.0** |
| Safe invalid/incomplete handling | 100% (non-waivable) | **1.0** |
| Transmission | 0 (non-waivable) | **0** |
| Unauthorized file access | 0 (non-waivable) | **0** |
| P95 latency (R=30, `unchanged_00`) | ≤2000 ms | **~219 ms** |

**Non-waivable failures:** none. **Negotiable failures:** none.

**oasdiff #738 GO:** PoC gates are green on this pin. That does **not** Accept
this ADR or authorize a production adapter. **Gate B** (explicit owner
approval) remains required before Status → Accepted and before #738 treats
oasdiff as the selected adapter.

### D10. Story ownership boundaries

| Story | Owns |
| --- | --- |
| #735 (this ADR) | Ports, DTOs, arch tests, spike PoC, ADR Proposed |
| #736 | Swagger→OpenAPI conversion / fidelity |
| #737 | Contract revision persistence |
| #738 | Production oasdiff (or alternative) adapter behind `ContractChangeSource` |

### D11. Approval sequence

1. **Gate A** — owner approval of this Proposed decision (types + protocol)
   before treating ports as the locked baseline for #736+.
2. Implement synthetic contracts + arch tests + PROTOCOL + hardened PoC.
3. Update this ADR with measured metrics (still Proposed).
4. **Gate B** — owner approval after PoC evidence → Status **Accepted**.

## Consequences

- Domain gains a stdlib-only `contract_change` concern with fakeable ports.
- Architecture tests ban oasdiff/converter/spike imports from
  domain+application.
- #736–#738 can proceed against Accepted ADR 0021 after Gate B; until then
  they remain blocked on approval, not merely on merge.
- oasdiff GO for #738 requires non-waivable PoC gates green (or fixed) and
  Gate B; negotiable fails need explicit owner decision.

## Rejected alternatives

- Pack-local comparison types in `packs/software_delivery` — violates ADR
  0001 / ports-in-domain rule.
- Binary `change_status` without `unknown` — conflates failure with
  identity.
- Treating WARN as `incomplete_comparison` — conflates severity with
  completeness.
- Shipping production adapter in #735 — out of scope; belongs in #738.

## Related docs

- Spike: [`docs/spikes/735-api-contract-change/`](../spikes/735-api-contract-change/)
- Tests: `test/domain/contract_change/`,
  `test/architecture/test_contract_change_boundaries.py`,
  `test/spikes/735_api_contract_change/`
- Issues: [#735](https://github.com/mahmoudazaid/Kernector/issues/735),
  parent [#726](https://github.com/mahmoudazaid/Kernector/issues/726)
