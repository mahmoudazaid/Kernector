# Phase A — Cleanup Inventory

**Status:** AWAITING APPROVAL — inventory only; **no destructive cleanup in Phase A**  
**Date:** 2026-12-12  
**Companion:** `phase_a_business_domain_audit.md` / `.json`

---

## 1. Scope audited

| Location | Notes |
|---|---|
| `data/eval/spikes/599/` | Corpus, glossary, attachments, reports, manifests |
| `/Users/oie/development/shopnova-erp/` | Frappe app `shopnova`, seeds, Playwright, Docker |
| `spikes/shared_599/shopnova_screenshots/` | **Already absent** |

---

## 2. Classification summary

| Class | Count (approx.) | Action timing |
|---|---|---|
| KEEP | Corpus KEEP tickets + valid ERP reservation surface + infra docs | Preserve |
| REPLACE | 411 tickets + channel/equipment DocTypes + Phase2 telecom fixtures + 3 sample PNGs | After Phase B/C validation |
| DELETE | Obsolete DocTypes/fixtures/scripts once replacements validated; rejected intermediate reports | Incremental after validation |
| REVIEW | SHN-869/871; custom SN Inventory Reservation vs native; topology & app-awareness | Human |

---

## 3. Artifact inventory

### 3.1 Kernector spike #599

| Artifact | Class | Reason |
|---|---|---|
| `corpus.json` (589 tickets, SHA `590b4e76…`) | **KEEP** (active) | Never delete; Phase B updates in place after approval |
| Protected baseline under `shopnova-erp/.protected_baselines/corpus.590b4e76.phase_a_freeze.json` | **KEEP** | Outside Git/eval ingestion; SHA verified |
| `domain_glossary.json` | **REPLACE** | Still encodes equipment/channels/TPG/Job Orchestrator as product entities |
| `attachment_manifest.json` | **REPLACE** (incremental) | Provenance for 563/1012/662 invalidated; keep structure |
| `attachments/SHN-185/*.png` | **KEEP** (conditional) | Valid if reservation AC unchanged |
| `attachments/SHN-533/*.png` | **KEEP** (conditional) | Blank product-name defect |
| `attachments/SHN-563/*.png` | **REPLACE** | Equipment config wizard UI |
| `attachments/SHN-1012/*.png` | **REPLACE** | Channels panel / missing summary |
| `attachments/SHN-662/*.png` | **REPLACE** | Equipment REMOVING / Inventory Monitor banner |
| Other attachment paths (64 unique pending) | **REVIEW** | Mark pending regen; do not invent PNGs in Phase A |
| `reports/phase2_approval_gate.md` / prior Phase2 approvals | **REPLACE** docs | Invalidate equipment/channel visual approval; retain as history |
| `reports/corpus_approval_gate.md` | **KEEP** / archive | Historical gate; new SHA after Phase B |
| `reports/cleanup_*.md`, prior mapping reports | **REVIEW** | Supersede with Phase A+B reports; delete only when superseded and unused |
| Transformation / gold / expected-answer files (if any under spike) | **KEEP out of eval ingestion** | Never feed to Langfuse/LangSmith loaders |
| Active corpus backup copies competing with `corpus.json` | **DELETE** after Phase B if present and unused | Do not delete Phase A freeze baseline |

### 3.2 ShopNova ERP (`/Users/oie/development/shopnova-erp/`)

| Artifact | Class | Reason |
|---|---|---|
| Native ERPNext (Stock, Selling, Buying, …) | **KEEP** | Platform |
| App `shopnova` branding / site config | **KEEP** | ShopNova identity |
| DocType **SN Inventory Reservation** | **REVIEW** | Prefer native Stock Reservation Entry; keep until UX proven |
| DocType **SN Fulfillment Equipment** | **DELETE** after replacement | Telecom equipment inventory |
| DocType **SN Equipment Channel** | **DELETE** after replacement | Channel Up/Down / throughput |
| DocType **SN Equipment Config Wizard** | **DELETE** after replacement | TPG / hub-spoke / CEP |
| `scenarios/phase2.json` EQH/channel/REMOVING fixtures | **REPLACE** | Rewrite for approved e-commerce defects |
| Seed scripts creating equipment/channels/health | **DELETE/REPLACE** | After new seeds validated |
| Playwright flows targeting equipment forms | **REPLACE** | Point at native SO/Pick/Stock Reservation |
| Custom Workspace “health” for equipment | **DELETE** after replacement | |
| Docker volumes with valid ShopNova data | **KEEP** | Do not wipe volumes wholesale |
| `.protected_baselines/` | **KEEP** | Do not commit credentials or corpus into Git |

### 3.3 Already removed (document only)

| Artifact | Status |
|---|---|
| `spikes/shared_599/shopnova_screenshots/` HTML mockups | Gone — do not restore |
| Prior AI/static mock PNGs | Previously cleaned |

---

## 4. Proposed incremental cleanup sequence (post-approval)

For each approved cluster (Phase B → C):

1. Redesign corpus tickets for the cluster.  
2. Implement native ERPNext workflow + fixtures.  
3. Validate behavior (Playwright assertions).  
4. Capture replacement screenshots where required.  
5. **Then** delete superseded DocTypes, seeds, scenarios, PNGs, and script references.  
6. Update glossary + attachment_manifest + cleanup report.  
7. Confirm zero stale references.

**Never in any phase:** `git clean -fd`, `git reset --hard`, recursive delete of `data/eval/spikes/599/`, drop entire MariaDB, or delete active `corpus.json`.

---

## 5. Protected artifacts (do not delete)

- Active `data/eval/spikes/599/corpus.json`  
- All 589 ticket IDs and required relationships  
- One protected corpus baseline (SHA `590b4e76…`)  
- Valid reservation/auth/warehouse KEEP content  
- Native ERPNext  
- Approval/audit history needed for reproducibility (archive outside eval ingestion)  
- Langfuse/LangSmith evaluation **implementation** (runs suspended; code untouched)  

---

## 6. Working tree note (Kernector)

Observed (non-destructive):

- Branch: `spike/599-evaluation-platform`  
- `corpus.json` may show as modified/staged from earlier session work — **Phase A did not rewrite ticket bodies**; verify before Phase B that SHA remains `590b4e76…`  
- Untracked: glossary, attachment_manifest, attachments PNGs, reports under `599/`, `.worktrees/`  
- **No commits** without explicit approval  

---

## 7. Corpus / screenshot metrics (freeze)

| Metric | Value |
|---|---|
| Tickets | 589 |
| Attachment references | 72 |
| Unique PNG pairs | 69 |
| PNGs currently on disk in spike | 5 |
| Previous corpus SHA | `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a` |
| Current corpus SHA (Phase A) | same (active file unmodified by Phase A redesign) |

---

## 8. Unresolved cleanup items

- Ownership of older `reports/*` before Phase A naming — REVIEW before DELETE  
- Whether custom reservation DocType records exist only in Docker DB — inspect before migrate-delete  
- Pending 64 PNGs: no files to delete yet; exclude from eval until regenerated  
- REVIEW tickets SHN-869, SHN-871  

**Remaining obsolete active count (estimated):** 3 custom telecom DocTypes + phase2 telecom fixtures + glossary telecom entities + 3 rejected sample PNGs + ~411 ticket bodies (content, not files).

---

## Approval

Approve this inventory classification before Phase B begins cleanup. Phase A performed **zero** deletions.
