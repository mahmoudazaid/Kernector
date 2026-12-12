# Spike #599 — Legacy cleanup validation

**When:** 2026-12-11  
**Corpus SHA256 before:** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`  
**Corpus SHA256 after:** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`  
**Corpus byte-identical:** yes  

Machine-readable detail: `cleanup_validation_report.json`

## Counts

| Metric | Value |
|---|---|
| Legacy mockup PNGs removed | 64 |
| Verified live ERPNext PNGs retained | 5 |
| Unique PNG target (corpus) | 69 |
| PNG attachment references (corpus) | 72 |
| Pending regeneration | 64 |
| Pending visual approval (Phase 2 samples) | 5 |
| Approved for evaluation | 0 |

## Deleted (categories)

| Category | Examples / paths | Reason |
|---|---|---|
| Legacy PNG screenshots | 64 files under `attachments/{ticket}/` excluding the five Phase 2 samples | Rejected HTML/CSS mockup evidence |
| Empty attachment dirs | Ticket folders with no remaining files | Leftover after PNG removal |
| Obsolete audits / samples | `CORPUS_RESIDUAL_AUDIT.md`, `corpus_transformation_samples.md` | Transform residual workflow superseded |
| Superseded review | `manual_review_required.json` | Superseded by corpus approval gate |
| Transform backups | `backups/corpus.json.*.bak` (+ empty `backups/`) | Temporary pre/post-transform copies |
| Transform script | `tools/transform_corpus_shopnova.py` (+ empty `tools/`) | Obsolete corpus transformation |
| Legacy validation | `reports/screenshot_validation_report.{json,md}` | Validates rejected mockups |
| Old manifest | prior `attachment_manifest.json` | Rebuilt with ERPNext provenance |
| Mockup generators | `spikes/shared_599/shopnova_screenshots/` (`domain.py`, `generate_all.py`, `generate_preview.py`, `html_shell.py`, `pages.py`, `assets/shopnova.css`, empty dirs) | Rejected screenshot approach |
| Junk | `data/eval/spikes/599/.DS_Store` | Not part of workflow |

## Preserved

| Path | Reason |
|---|---|
| `corpus.json` | Approved freeze; unmodified |
| `domain_glossary.json` | Approved ShopNova glossary |
| `reports/corpus_approval_gate.md` | Final corpus approval |
| `reports/corpus_validation_report.{md,json}` | Corpus validation |
| `reports/erpnext_feature_mapping.md` | Current ERPNext feature matrix |
| `reports/phase2_approval_gate.md` | Phase 2 approval gate |
| Five Phase 2 PNGs (hash-verified) | Live ERPNext samples |
| `/Users/oie/development/shopnova-erp/` | Isolated ERPNext + shopnova app + Playwright |
| `spikes/shared_599/{capture.py,validate_datasets.py,README.md}` | Vendor-neutral eval helpers (not mockup UI) |
| Empty case stubs (`gold_labels.json`, etc.) | Unrelated spike placeholders |

## Retained — ownership / deps not fully verified

| Path | Note |
|---|---|
| `shopnova_users.json` | Staged synthetic personas; not referenced by ERPNext seed paths found in this pass — left in place |
| `.worktrees/` | Unrelated local worktrees — not touched |

## Git working tree

**Before cleanup (approx.):** staged `corpus.json` + `shopnova_users.json`; untracked spike artifacts including full `attachments/`, `backups/`, `tools/`, mockup package, residual docs, reports.

**After cleanup:** same staged pair; untracked reduced to `attachment_manifest.json`, `attachments/` (5 PNGs only), `domain_glossary.json`, `reports/` (approval + mapping + cleanup + corpus validation), `.worktrees/`.

No commit / push performed.

## Active workflow confirmation

- `spikes/shared_599/shopnova_screenshots/` removed — no mockup generator remains on the active path.
- New captures come from `/Users/oie/development/shopnova-erp/apps/shopnova/playwright/`.
- Manifest statuses: `pending_visual_approval` (5), `pending_regeneration` (64 unique), `approved` (0).
- Legacy mockups are **not** marked approved and are not present on disk.
