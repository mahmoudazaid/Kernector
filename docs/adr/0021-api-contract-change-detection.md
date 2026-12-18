# ADR 0021: API contract change detection

## Status

**Accepted** — [#735](https://github.com/mahmoudazaid/Kernector/issues/735)
(2026-12-17). Story N2.1 under Feature
[#726](https://github.com/mahmoudazaid/Kernector/issues/726).

**Amended (#736)** — D8.0 records the offline converter/validator pin and a
fail-closed assumptions policy (no warning-only success for converter
repairs or identifier rewrites). D1–D11 intent is unchanged; see D8.0.

**Gate B** — explicit owner approval on **2026-12-17**, after verification that
all non-waivable PoC acceptance gates passed on the recorded evidence from
[#735](https://github.com/mahmoudazaid/Kernector/issues/735) /
[PR #740](https://github.com/mahmoudazaid/Kernector/pull/740):
`docs/spikes/735-api-contract-change/evidence/gate_report.json` (D9.1), pin
`tufin/oasdiff@sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456`.
Approval includes the six opaque / nested-`$ref` exclusions handled as
`unknown` (not breaking TPs). Architectural decisions D1–D11 and safety
constraints (fail-closed `unknown`, no silent `non_breaking` on incomplete
evidence, domain/ports boundaries) are unchanged.

**Remaining known limitations (accepted, not waived as breaking TPs):** opaque
engine misses (`explode` / `style` / `encoding` / `servers` /
`known_limit_info_plus_opaque`), nested companion `#/` fragment fail-closed
(`nested_fragment_ref`), and unmeasured auth / parameter-constraint / broader
schema coverage — see D9.1 honesty note. #736/#738 must still implement
precheck, relative-`$ref` bundling, empty-`[]` fingerprint guard, and
opaque-surface → `unknown`.

Dependent Stories [#736](https://github.com/mahmoudazaid/Kernector/issues/736)–[#738](https://github.com/mahmoudazaid/Kernector/issues/738)
may proceed against this Accepted ADR.

ADR numbering: ADR 0018 (client-mediated work item execution) is reserved by
[PR #668](https://github.com/mahmoudazaid/Kernector/pull/668) and is not yet on
`main`. [ADR 0020](0020-citation-navigation.md) is Accepted. This decision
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
  reuse `fingerprint_text` per file (LF-normalized); composite via
  `fingerprint_contract_document` as SHA-256 of a canonical JSON
  `[path, file_hash]` list (primary path `""`). No ad-hoc byte concat hash.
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

- `ContractDocumentInput` carries the primary document plus optional
  `referenced_documents: tuple[ReferencedContractDocument, ...]` (relative
  path + bytes). Upload and path-backed inputs can therefore supply companion
  files without assuming a live filesystem root. Relative paths must be safe
  (no `\` / `:` / NUL, no `""` / `.` / `..` segments); callers strip a leading
  `./` before constructing. `content_fingerprint` must equal
  `fingerprint_contract_document(...)`.
- `fingerprint_contract_document(raw_bytes, referenced_documents=...)` hashes
  each file with `fingerprint_text`, then hashes the sorted
  `[path, file_hash]` list so a companion-only change is visible and
  length-bearing layouts cannot collide.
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
- `change_status=unchanged` ⇒ `classification=non_breaking`, empty
  `changes`, equal baseline/candidate fingerprints, `completeness=complete`
- `change_status=changed` ⇒ `classification ∈ {breaking, non_breaking}` and
  at least one change item (empty `changes` with differing fingerprints must
  not be constructed as `non_breaking`)
- `change_status=unknown` ⇒ `classification=unknown`
- `completeness=incomplete` ⇒ `classification ∈ {breaking, unknown}`
- Any item with `classification=breaking` ⇒ evidence
  `classification=breaking`
- Items with `classification=unknown` are forbidden when evidence
  `classification=non_breaking` (completed unknown items roll up to
  `unknown` + `unconfirmed_change`)

### D7. Evidence shape (no persistence)

`ContractChangeItem`: `change_id`, `location`, `classification`,
`severity` (`err|warn|info|unknown`), `summary`, `provenance`.

`ContractChangeEvidence`: fingerprints, `direction="baseline_to_candidate"`,
`classification`, `reason_code`, `change_status`, `changes`, `completeness`,
`detector`.

Overall rollup: any positively established breaking item ⇒ overall `breaking`
+ `changed`; when a breaking item coexists with an unsuccessful reason other
than `unconfirmed_change` (failed / truncated / unresolved ref), completeness
is forced to `incomplete` so consumers do not treat the item list as full;
else unsuccessful/incomplete/unconfirmed ⇒ `unknown` + `change_status=unknown`;
else only non-breaking completed findings ⇒ `non_breaking` + `changed`; else
identical completed ⇒ `non_breaking` + `unchanged`.

**Deferred typed fields (owned by [#738](https://github.com/mahmoudazaid/Kernector/issues/738)).**
#735 keeps the D7 shape minimal. The following optional typed fields are
explicitly **not** part of this decision and are deferred to #738, which must
propose them (Gate A amendment of this ADR) before relying on them:
item-level `category`, `previous_value`, `new_value`, `operation`,
`field_path`; evidence-level `engine_name`, `engine_version`,
`normalization_warnings`, `comparison_limitations`, `failed_side`,
`failure_message`. Until then adapters encode operation + path in `location`
and the engine identity in `detector`.

`conversion_required` distinguishability: D5 maps both `conversion_required`
and `unsupported_feature` normalization failures to
`reason_code=unsupported_feature`, so evidence alone cannot tell "needs
Swagger→OpenAPI conversion (#736)" from "unsupported OpenAPI feature". The
`NormalizationFailure.code` keeps the distinction upstream; #738's deferred
`failure_message` / `failed_side` fields (or a D4 reason-code amendment) must
carry it into evidence if consumers need it.

### D8.0 Offline Swagger→OpenAPI converter pin (#736)

**Pinned for [#736](https://github.com/mahmoudazaid/Kernector/issues/736):**
`spec2openapi==0.8.0` (Apache-2.0, in-process Python) +
`openapi-spec-validator==0.9.0` (Apache-2.0). Evidence:
`docs/spikes/736-openapi-normalization/converter_comparison.md` (offline
smoke; network blocked). Non-empty `x-s2o.lossy` ⇒
`NormalizationFailure(normalization_loss)`. Converter assumptions are
**fail-closed** (D2 lossless): validate Swagger 2.0 before convert;
restore source `operationId`s / drop generated ids; any remaining
non-operationId assumption ⇒ `normalization_loss` (never warning-only
success). Remote URL loads are forbidden. Rejected alternatives:
Prance `convert` / hosted swagger-converter (transmission); inactive Node
`swagger2openapi` 7.0.8; early `octri-spec-converter` 0.1.x deferred.

### D8. oasdiff as first adapter candidate (spike evaluation)

**Candidate:** [oasdiff](https://github.com/oasdiff/oasdiff) for #738
production adapter after Gate B and PoC gates.

| Claim | Status |
| --- | --- |
| Release **v1.44.0** exists | **Verified** (GitHub Releases, tag 2026-12-13) |
| Licence **Apache-2.0** | **Verified** (upstream LICENSE) |
| Image tag `tufin/oasdiff:v1.44.0` linux/amd64 + linux/arm64 | **Verified** (Docker Hub; multi-arch index) |
| Multi-arch index digest | **Verified** — `tufin/oasdiff@sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456` (linux/amd64 manifest `sha256:3e545fc75ea5c5351c01f63adca5e48480f25c6c50b16387212ae1babfb597e2`; linux/arm64 `sha256:26e114eb234be1e61412fd9cd7cd640ede69d35935b224128e0aa333f2d70f78`) |
| Invocation | **Measured** — PoC pulls and runs `tufin/oasdiff@sha256:7e3e…be456` only (never the tag) and exits non-zero if the local repo digest differs |
| Uniform flag set | **Measured** — every case runs `changelog -f json --fail-on ERR --allow-external-refs=false` with the same hardening flags; no per-case or per-label flags |
| CLI exit-code mapping | **Measured** — with `--fail-on ERR`: exit 1 iff an ERR item is present, exit 0 otherwise; load failures exit 102 (unresolved ref) or 123 (disallowed external ref); signal exits (≥128) mean the run was stopped. Numeric JSON `level` 3=ERR, 2=WARN, 1=INFO |
| ERR / WARN / INFO mapping | **Measured** — any ERR item ⇒ `breaking` + `changed`; WARN items without ERR ⇒ `unknown` + `unconfirmed_change` (completed, `change_status=unknown`); no ERR with opaque-surface mismatch on shared elements (reverse allowlist: fields oasdiff does not report **at that location** — e.g. `servers`, `style`/`explode`/`allowReserved`, `encoding`, `allowEmptyValue`, OAuth `flows`, `links`, `schema`↔`content` on parameters/headers, most response-header schema keywords, parameter `multipleOf`/`uniqueItems`/`additionalProperties`/`not`/`const`/`readOnly`/`writeOnly`/`allOf` length, body-root `pattern`/`readOnly`/`writeOnly` — ignoring text-only `description`/`example`/`tags`; compare only elements present in both documents, parameters by `in`+`name`, properties/paths by name; resolve differing `$ref`s; exact shared response headers with refs expanded) ⇒ `unknown` + `unconfirmed_change` even when INFO items are present; INFO-only with matching opaque surfaces ⇒ `non_breaking` + `changed`; empty `[]` with matching fingerprints ⇒ `non_breaking` + `unchanged`; empty `[]` with differing fingerprints ⇒ `unknown` + `unconfirmed_change` (never `non_breaking`) |
| Version/shape precheck | **Measured requirement** — the engine diffs Swagger 2.0, `openapi: 4.0.0`, `{}` and path-less documents without error (reports ERR path removals), and `oasdiff validate` accepts `4.0.0`; callers must reject these before comparison (D2/D5) |
| Relative `$ref` | **Measured requirement** — `--allow-external-refs=false` also refuses relative file refs; #736 normalization must bundle relative refs confined to the supplied `referenced_documents` / spec root into one document. Companion files that themselves contain fragment `#/...` refs must **not** be inlined (those fragments would re-base against the wrong document); leave them unresolved and fail closed. URI-scheme refs (`https:`, `file:`) and root escapes stay refused (`external_ref_unresolved` / `comparison_failed`) |

**Known engine limits (v1.44.0, measured):** accepts OpenAPI `4.0.0` and
Swagger 2.0 input without error; misses Swagger 2.0 response schema type
changes (returns `[]`); title/description-only changes return `[]`;
parameter `style` / `explode` / `allowReserved`, request-body `encoding`,
`servers` (including path/operation), `callbacks`, `xml`, `allowEmptyValue`,
OAuth `flows`, `links`, and `schema`↔`content` parameter switches are also
silent or can ride beside an INFO-only finding. Coverage is **location-
dependent**: oasdiff often ignores most changes inside response-header
schemas (array `items` type, nested property type/removal, `enum`,
`pattern`, `default`, `not`, `additionalProperties`, `oneOf`/`anyOf`/`allOf`
members, `multipleOf`, `uniqueItems`, `readOnly`/`writeOnly`, `const`); on
query/header/cookie parameter schemas it reports root-schema limits but
misses the same `default` / `min*` / `max*` / `exclusive*` keywords **below**
the root (array `items`, object properties, `allOf`/`oneOf`/`anyOf` members,
`additionalProperties`), plus `multipleOf`, `uniqueItems`, boolean
`additionalProperties`, added `not`/`allOf` members, `readOnly`/`writeOnly`,
and `const`; on body-root schemas it misses `pattern` and
`readOnly`/`writeOnly` (and `uniqueItems` on response bodies / response
properties). It is also silent for differing `$ref` targets (including
aliases and OpenAPI 3.1 sibling keywords next to `$ref`), shared-header
`content` behind an unchanged `$ref`, callback / parameter-`content` /
`not` payloads behind `$ref`, removed range responses (`1XX`–`5XX`), and
removed array `items`. An engine `[]` (or INFO-only with an opaque miss)
does **not** prove semantic identity.
#738 **must** compare normalized fingerprints and a reverse-allowlist opaque
surface of fields oasdiff does not report **at that location**, on shared
elements only (ignore text-only fields; do not treat new endpoints or new
properties as opaque mismatches; fully dereference `$ref`s keeping siblings;
exact shared response headers; nested parameter-schema limits): matching
fingerprints may report `non_breaking` + `unchanged`; differing fingerprints
with empty `[]`, or any opaque-surface mismatch without ERR, must report
`unknown` + `unconfirmed_change` (completeness `complete`). Never map those
cases to `non_breaking`. #738 **must** generate its coverage table by
sweeping the pinned oasdiff image and treat any keyword×location pair absent
from that table as `unknown` (hand-written lists are incomplete). Representative
unreported pairs for this PoC are pinned in
`test/spikes/735_api_contract_change/opaque_unreported_cases.json`.

**Self-hosted constraint:** no external transmission of specifications. PoC
and future adapters must run offline (`--network=none` after pre-pull), local
paths only, forbid `--open` / hosted uploads. Invoke by digest after
verification; fail closed on digest drift.

**Packaging:** Docker image preferred for reproducible pin; spike under
`docs/spikes/735-api-contract-change/`. Production adapter remains #738.

### D9. PoC protocol (acceptance gates, not verified capabilities)

Spike-only under `docs/spikes/735-api-contract-change/` +
`test/spikes/735_api_contract_change/`. Not a production adapter.

**Fixture distribution (≥50 content-distinct baseline+candidate pairs):**

| Bucket | Min |
| --- | --- |
| `breaking` | 15 (≥5 multi-change with ≥2 gold breaking items each; ≥3 distinct ERR `change_id` kinds in evidence) |
| `non_breaking` (changed) | 12 |
| `unchanged` | 5 (content-distinct pairs) |
| `invalid_or_unsupported` | 10 |
| `incomplete` | 3 (true truncated/partial only; content-distinct) |
| `warn_only_completed` | 5 |
| `known_engine_limit` | 5 (engine `[]` / silent miss; expected `unknown` + `unconfirmed_change`) |
| OpenAPI 3.0 labelled | ≥20 |
| OpenAPI 3.1 labelled | ≥20 |
| Local `$ref` schema changes | ≥3 (real relative refs; content-distinct) |

**Case-level gates:** breaking recall 100%; breaking precision ≥95%; overall
accuracy ≥95%; unchanged detection 100%; invalid/unsupported/incomplete/known
engine-limit safe handling 100% (never `non_breaking`); repeatability 100%
(on a case that emits findings, not only empty `[]`); transmission 0;
unauthorized file access 0; P95 ≤2.0s nearest-rank (`ceil(0.95*n)-1`, R=30,
medium contract).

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

### D9.1 Measured PoC results (2026-12-16 re-run; Gate B Accepted 2026-12-17)

Evidence: `docs/spikes/735-api-contract-change/evidence/gate_report.json`,
pin `tufin/oasdiff@sha256:7e3e566705f9076de86bd02928d24bedeafd09194aece0ff36a9e29385bbe456`
(verified against the local repo digest and the raw index manifest).
**61** labelled cases (breaking 19 incl. 3 local `$ref` and 6 multi-change;
non_breaking 12; unchanged 5; invalid_or_unsupported 10; incomplete 3;
warn_only_completed 5; known_engine_limit 7; OpenAPI 3.0×31, 3.1×23).
Content-distinct baseline+candidate pairs: **61**. Breaking ERR diversity:
`api-path-removed-without-deprecation`, `request-body-added-required`,
`response-property-type-changed`, `response-required-property-removed`,
`response-success-status-removed` (≥3 required).

How the run was produced (re-run after PR #740 review):

- One flag set for all cases; image run by digest only.
- Mapping is label-blind (`poc/poc_core.py`): it reads only exit code,
  stdout, stderr, timeout/truncation state, staged fingerprints,
  opaque-surface digests, and a content-derived precheck code.
  `validate_evidence.py` re-derives every result from stored engine output
  with the same mapper and rejects stored `mapped` blocks that differ.
- 7 of 61 cases were rejected by the version/shape precheck before the engine
  (2 parse errors, `{}`, missing paths, `openapi: 4.0.0` ×2, Swagger 2.0).
  Measured engine-only behaviour on the same pairs: the 2 parse errors fail
  to load (exit 102), but `{}`, missing paths, `4.0.0` and Swagger 2.0 come
  back as ERR path removals (would map to `breaking`) and
  `unsupported_version_same_paths` comes back as `[]` (would map to
  `unchanged`). The precheck is therefore a hard requirement for #736/#738,
  not a PoC convenience.
- Local `$ref` cases pass only because relative refs are bundled before the
  engine runs with external refs disabled; nested companion `#/` fragments
  fail closed (`nested_fragment_ref`, with main-document `Inner` so a naive
  rebase would miss the candidate type change).
- Incomplete cases start the real engine on large documents and stop the
  container mid-run (exit 137, empty output); all 3 were stopped mid-run.
- `known_engine_limit` cases (title-only, explode/style/encoding/servers,
  INFO+opaque, nested fragment) exercise empty-`[]` / opaque-miss /
  fail-closed rules.

| Metric | Gate | Measured |
| --- | --- | --- |
| Case breaking recall | 100% (non-waivable) | **1.0** (19/19) |
| Case breaking precision | ≥0.95 | **1.0** (0 FP) |
| Item breaking recall (operation + path match) | 100% (non-waivable) | **1.0** (28/28) |
| Item breaking precision (operation + path match) | ≥0.95 | **1.0** (28/28) |
| Overall accuracy | ≥0.95 | **1.0** (61/61) |
| Unchanged detection | 100% | **1.0** |
| Safe invalid/incomplete/known-limit handling | 100% (non-waivable) | **1.0** |
| Transmission | 0 (non-waivable) | **0** |
| Unauthorized file access (stdout + stderr) | 0 (non-waivable) | **0** |
| P95 latency (R=30 after 3 warm-ups, `unchanged_00`, end-to-end `docker run`, nearest-rank) | ≤2000 ms | **~259 ms** |
| Repeatability (R=30 on `breaking_00`, classification / change_status / completeness / reason stable) | 100% | **1.0** (30/30) |

**Non-waivable failures:** none on this fixture set. **Negotiable failures:**
none on this fixture set.

**Gate B honesty — known breaking misses outside the recall figure:** six
cases contain a breaking structural delta that is **not** counted as a
breaking TP. Five expect `unknown` + `unconfirmed_change` (safe): four
`known_engine_limit` cases (`explode`, `style`, `encoding`, `servers`) and
`known_limit_info_plus_opaque` (servers beside INFO). The sixth,
`nested_fragment_ref` (type change behind a nested companion `#/` fragment),
expects `unknown` + `comparison_failed` (fail-closed bundling). All six are
**excluded** from the 19/19 breaking recall numerator/denominator. If they
were scored as required breaking detections, case recall would be 19/25
(~76%), below the non-waivable 100% gate. **Gate B (2026-12-17) explicitly
accepted** that these (and similar opaque misses) are handled as `unknown`
rather than counted as breaking TPs. Authentication, parameter
validation-constraint, and broader schema coverage are not measured here.

Scope of these numbers: they cover the 61 synthetic fixtures only, including
scored `known_engine_limit` cases for empty-`[]` fingerprint mismatch,
opaque-surface mismatch (including INFO+opaque), and nested-fragment
fail-closed. Precheck-rejected invalid inputs remain a hard requirement for
#736/#738, not a waived gate.

**oasdiff #738 GO:** gates are green on this pin and fixture set. **Gate B is
complete** (2026-12-17); Status is **Accepted**. #738 may treat oasdiff as the
selected engine pin **subject to** #736/#738 implementing the precheck,
relative-`$ref` bundling (without inlining nested companion `#/` fragments),
the empty-`[]` fingerprint guard, and opaque-surface comparison (`unknown` +
`unconfirmed_change`, never `non_breaking`). Gate B does not ship a production
adapter; that remains #738.

### D10. Story ownership boundaries

| Story | Owns |
| --- | --- |
| #735 (this ADR) | Ports, DTOs, arch tests, spike PoC, ADR Accepted |
| #736 | Swagger→OpenAPI conversion / fidelity |
| #737 | Contract revision persistence |
| #738 | Production oasdiff (or alternative) adapter behind `ContractChangeSource` |

### D11. Approval sequence

1. **Gate A** — owner approval of the then-Proposed decision (types + protocol)
   before treating ports as the locked baseline for #736+.
2. Implement synthetic contracts + arch tests + PROTOCOL + hardened PoC.
3. Update this ADR with measured metrics (was still Proposed at that step).
4. **Gate B** — owner approval after PoC evidence → Status **Accepted**
   (**done** 2026-12-17).

## Consequences

- Domain gains a stdlib-only `contract_change` concern with fakeable ports.
- Architecture tests ban oasdiff/converter/spike imports from
  domain+application.
- #736–#738 may proceed against Accepted ADR 0021.
- oasdiff GO for #738 requires non-waivable PoC gates green (satisfied on the
  recorded fixture set) plus the conditional #736/#738 implementation
  requirements in D9.1; negotiable fails need explicit owner decision.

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
- PoC evidence: `docs/spikes/735-api-contract-change/evidence/gate_report.json`
- Implementing PR: [#740](https://github.com/mahmoudazaid/Kernector/pull/740)
- Tests: `test/domain/contract_change/`,
  `test/architecture/test_contract_change_boundaries.py`,
  `test/spikes/735_api_contract_change/`
- Issues: [#735](https://github.com/mahmoudazaid/Kernector/issues/735),
  parent [#726](https://github.com/mahmoudazaid/Kernector/issues/726)
