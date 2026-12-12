# ShopNova Spike #599 — Dataset Validation (Step 1)

**Status:** AWAITING_STEP1_CORPUS_APPROVAL  
**Corpus SHA256:** `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`  
**Glossary:** `3.0.0-step1-finalize`  
**Machine-readable twin:** `reports/dataset_validation.json` (same SHA)

## Verdict

Step 1 corpus corrections are complete. All structural gates pass. Screenshots and ERPNext work remain gated behind Step 2 after explicit corpus approval.

| Check | Result |
| --- | --- |
| 589 unique tickets | PASS |
| `source_type` distribution (no null types) | PASS |
| Empty tickets = 82, match Phase A baseline | PASS |
| Relationship fingerprint vs Phase A baseline | PASS |
| Telecom / hardware business residue scrub | PASS |
| PNG refs 72 / unique paths 69 | PASS |
| Screenshot approval | NONE (pending Step 2) |

## Ticket types (`source_type`)

Prior reports showing `"type_counts": {"null": 589}` used the wrong field (`type`). The corpus field is **`source_type`**.

| Type | Count |
| --- | ---: |
| test | 303 |
| user_story | 131 |
| bug | 55 |
| task | 44 |
| technical_story | 38 |
| epic | 12 |
| sub_task | 3 |
| test_plan | 2 |
| test_execution | 1 |
| **Total** | **589** |

All required types are present.

## Empty / incomplete tickets

**Definition (authoritative):** both `content` and `description` empty or whitespace-only.

- Count: **82**
- Matches Phase A protected baseline empty ID set: **yes**
- Spot-checked preserved empty: SHN-155, SHN-157, SHN-158, SHN-340
- Empty tickets were not filled; incomplete manual tests remain incomplete where intentional

`content` vs `description`: identical nonempty 213 · differ 294 · both empty 82. Identical pairs are source-export duplication; ingestion must not treat them as two independent evidence units without dedupe.

## Stock Reservation lifecycle

Native ERPNext Stock Reservation Entry statuses used in the corpus:

Draft · Partially Reserved · Reserved · Partially Delivered · Partially Used · Delivered · Cancelled · Closed

**Semantics (not interchangeable):**

- **Delivered** — reserved quantity fully fulfilled (delivery completed)
- **Cancelled** — intentional unreserve
- **Active / Expired** — not native; not used as SRE statuses

Primary cluster reviewed: SHN-185, SHN-187, SHN-188, SHN-351, SHN-362, SHN-502, SHN-510, SHN-511, SHN-512, SHN-533, SHN-583. Additional stock-reservation-related tickets are listed in `dataset_validation.json`.

SHN-185 monitoring defaults: All / Reserved / Delivered (advanced filters may include other native statuses). Custom SN Inventory Reservation remains deferred to Step 2 native validation before removal.

## Domain consistency

Scrubbed remaining telecommunications / hardware monitoring residues (including SHN-343, SHN-747, SHN-942, SHN-954, SHN-1051, SHN-1052 and prior Step 1 surgical edits). Stock Utilization uses On-Hand / Reserved / Capacity — not CPU / Memory / Disk.

Platform infrastructure tickets (final titles):

- **SHN-869** — ShopNova: Development Environment Deployment & Platform Integration
- **SHN-870** — Identify ShopNova development platform connectivity requirements
- **SHN-871** — Document ShopNova development platform connectivity scope

`domain_glossary.json` updated to `3.0.0-step1-finalize` with `review_pending: []` and this corpus SHA.

## Attachments (corpus references only)

| Metric | Value |
| --- | ---: |
| PNG attachment references | 72 |
| Unique ticket+filename PNG paths | 69 |
| Non-PNG references | 3 |
| PNG files currently on disk | 5 (sample; unapproved) |
| Approved screenshots | 0 |

Samples on disk still reflect superseded corpus checksums and must not be reused without Step 2 regeneration and approval.

## Structural integrity preserved

- All 589 IDs
- Ticket types
- Relationship graph and directions (fingerprint matches Phase A baseline)
- Statuses, priorities, comments, attachment associations
- Empty / incomplete / historically inconsistent tickets
- Manual and Cucumber test formats

Protected Phase A baseline remains at:

`/Users/oie/development/shopnova-erp/.protected_baselines/corpus.590b4e76.phase_a_freeze.json`

## Report cleanup

| Action | Detail |
| --- | --- |
| KEEP (active) | `dataset_validation.json`, `dataset_validation.md` |
| ARCHIVE | 29 prior report files → `shopnova-erp/.protected_baselines/spike599_step1_archive/reports/` |
| RETAIN tools | `tools/step1_corpus_finalize.py`, `tools/_phase_b_transform.py` |
| UNTOUCHED | six evaluation stub JSON files |

## File classification summary

**KEEP:** corpus.json, domain_glossary.json, shopnova_users.json, attachment_manifest.json, attachments/, reports/dataset_validation.*, six eval stubs, tools reproducibility scripts.

**ARCHIVE:** all superseded phase_a / phase_b / approval / cleanup / transformation reports (see JSON `archived_files`).

**DELETE from active `reports/`:** those archived copies (removed from active ingestion path after archive).

## Out of scope for Step 1

- ERPNext native workflow implementation and custom cleanup (Step 2)
- Screenshot regeneration and visual approval (Step 2–3)
- Langfuse / LangSmith / evaluation case population
- Commits, pushes, merges

## Approval gate

**Stop here.** Explicit corpus approval is required before Step 2 (ERPNext + five sample attachments).
