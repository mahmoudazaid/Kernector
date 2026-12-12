# Phase A — ShopNova Business Domain Audit

**Status:** AWAITING APPROVAL — stop gate  
**Date:** 2026-12-12  
**Corpus:** `data/eval/spikes/599/corpus.json`  
**SHA256 (verified):** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`  
**Protected baseline (outside Git / eval ingestion):**  
`/Users/oie/development/shopnova-erp/.protected_baselines/corpus.590b4e76.phase_a_freeze.json` (SHA match verified)

**Machine-readable ID lists:** `phase_a_business_domain_audit.json` (same folder)

---

## 0. Suspension and environment

| Item | State |
|---|---|
| Phase 3 / full screenshot regen | **Suspended** |
| Langfuse / LangSmith evaluation runs | **Suspended** |
| Prior Phase 2 visual approval (equipment/channels/wizard) | **Invalidated** for redesign |
| Active `corpus.json` | **Unmodified** in Phase A |
| ERPNext local URL `http://127.0.0.1:8000` | HTTP **200** (running) |
| Active PNG attachments in spike | **5** (Phase 2 samples only) |
| Legacy `spikes/shared_599/shopnova_screenshots/` | **Absent** (already removed) |
| Kernector production / eval loader code | **Not touched** |

---

## 1. Executive finding

ShopNova’s evaluation corpus and the current `shopnova` Frappe app still encode a **telecommunications / hardware-monitoring product** under e-commerce vocabulary.

Evidence (not keyword-only):

- Epic **SHN-155 Equipment Management** (63 direct children; ~250-ticket tight cluster) covers equipment inventory, deploy/undeploy/`config_status`, operational channels with Up/Down/Unknown, rated capacity, live throughput, error rates, CPU/memory/disk “health”, service connections, transfer policy groups, hub–spoke routing, control endpoints (`CEP-*`), and EQH-* keys.
- Epic **SHN-157 Fulfillment Dashboard** and orphan dashboard stories reproduce “warehouse link / service connection health”, equipment online counts, and network-event feeds.
- Epic **SHN-158 Topology** + **SHN-192** remain network topology visualization.
- Epic **SHN-340 App Awareness** + traffic/priority-class/policy tickets are QoS / DPI analogues, not catalog or pricing.
- Glossary `domain_glossary.json` (status `awaiting_approval`) still registers `equipment_fixtures`, channels, TPGs, and Job Orchestrator as first-class product entities.
- Custom DocTypes in `/Users/oie/development/shopnova-erp/apps/shopnova`: **SN Fulfillment Equipment**, **SN Equipment Channel**, **SN Equipment Config Wizard**, plus scenario `phase2.json` routes to those forms. **SN Inventory Reservation** is the only Phase 2 surface that maps to a real e-commerce concept (stock reservation).

**Classification of 589 tickets (behavioral + cluster audit):**

| Class | Count | Meaning |
|---|---|---|
| **REPLACE** | **411** | Telecom-disguised or inseparable from those workflows |
| **KEEP** | **176** | Valid e-commerce / warehouse / auth / software-infra for evaluation |
| **REVIEW** | **2** | Manual decision (dev-env / network integration epic) |

Ticket-type mix in REPLACE: test 216+, user_story ~95, bug ~39, task/technical_story, epics SHN-155/157/158/340, test plans/executions for equipment sprints.

---

## 2. Affected vs unaffected

### 2.1 Unaffected / KEEP (176) — preserve

Primary KEEP epics and themes:

| Epic / theme | Verdict |
|---|---|
| **SHN-156 Inventory Reservation** (core stories/tests/bugs) | **KEEP_REFINE** — prefer native ERPNext Stock Reservation Entry; custom list UX only if Active/Expired filters cannot be met natively |
| **SHN-153 Authentication** | KEEP |
| **SHN-154 Warehouse Management** (CRUD/list; scrub “equipment assigned” wording in Phase B) | KEEP |
| **SHN-855 / 860 / 863 / 867** CI/CD, MicroK8s, Argo/GitOps | KEEP (software infrastructure) |
| Project skeleton, Spring Security, PostgreSQL, Helm, nginx fix, DevOps tasks without telecom business UI | KEEP |
| Phase 2 seeds **SHN-185**, **SHN-533** | KEEP (reservation monitor + blank product name) |

Full KEEP ID list: `phase_a_business_domain_audit.json` → `keep_ids`.

### 2.2 Affected / REPLACE (411)

| Theme (overlapping) | ~Tickets | Proposed e-commerce replacement |
|---|---|---|
| A Equipment inventory / deploy / REMOVING / EQH | 247 | **Item / Bin / Stock Entry lifecycle**; Item disabled + async cancel — **not** Asset-as-router |
| B Channels + HW metrics (CPU/mem/disk, N of T Up) | 184 | **Order fulfillment stage summary** (Pick List / Delivery Note progress) + **stock availability metrics** — **not** interface counters |
| D Service connections / transfer partners | 93 | **Inter-warehouse Material Transfer** + supplier/customer links where meaningful |
| C Config wizard / Transfer Policy Groups | 57 | **Stock transfer rules / Material Request → Stock Entry** workflow (native) |
| E Fulfillment dashboard “health” / link Up-Down | 45 | **Workspace Number Cards**: open SO, backlog, pick incomplete, stockouts |
| F App Awareness / priority class / traffic | 37 | **Pricing Rule / Shipping Rule / Promotional Scheme** cluster — **or** unsupported drop of QoS semantics (decision required) |
| G Job Orchestrator semantics | 17 | **Frappe RQ / background jobs** for business processing (keep job-status defect patterns, drop telecom job model) |
| H Topology | 3 | **Warehouse org / stock network diagram** **or** unsupported — do not keep packet topology |

Full REPLACE ID list: JSON → `replace_ids`.

### 2.3 REVIEW (2)

| ID | Title | Decision needed |
|---|---|---|
| SHN-869 | Fulfillment Network: Development Environment (OBS) & Network Integration | KEEP as software-env story (rename) **or** REPLACE if “network integration” stays telecom peering |
| SHN-871 | Define development network integration requirements | Same |

---

## 3. Proposed business feature hierarchy (evaluation scope)

Selective — only what the corpus needs for coherent Langfuse vs LangSmith evidence:

1. **Catalog** — Items, Item Groups (native)  
2. **Warehouses & stock** — Warehouse, Bin, Stock Balance (native)  
3. **Inventory reservations** — Stock Reservation Entry (+ optional thin list UX)  
4. **Sales / fulfillment** — Sales Order → Pick List → Delivery Note (native)  
5. **Purchasing** — Purchase Order / receipt as needed for stock scenarios (native)  
6. **Inter-warehouse transfer** — Stock Entry Material Transfer (native)  
7. **Ops dashboard** — Workspace + Number Cards / stock reports (config)  
8. **Returns / cancellation** — Sales Return / cancel flows for defect patterns (native)  
9. **Users & roles** — User / Role (native)  
10. **Platform stories** — K8s/GitOps/CI (corpus-only KEEP; not ERP DocTypes)

**Out of scope unless approved:** custom network topology UI; QoS/DPI; equipment channel panels; Inventory Monitor hardware polls.

---

## 4. Original → proposed mapping (proposals, not approved)

| Existing inappropriate functionality | Candidate replacement | Native ERPNext? | Notes / risk |
|---|---|---|---|
| Equipment Inventory (EQH-*) | Item + Warehouse Bin qty | Native | Preserve list/filter/RBAC complexity; drop serial-as-host semantics or map to Item serial **only if** corpus needs serial defects |
| Equipment Discovery | Data Import / Stock Reconciliation | Native | Discovery → import/reconcile mismatch scenarios |
| Equipment Configuration Wizard / TPG | Material Transfer workflow + optional Stock Settings | Native + config | **Do not** 1:1 map VRF/hub-spoke fields |
| Operational Channels / N of T Up | Fulfillment stage counts (e.g. picked/packed/shipped) | Native + Workspace | Preserve missing-summary **defect pattern** (SHN-1012 family) on a real summary widget |
| Channel throughput / error rate | Order processing rate / fulfillment failure rate | Reports / Number Cards | Metrics must be business KPIs, not NIC stats |
| Service connections / transfer partners | Stock Entry transfers between WH-* | Native | |
| Control endpoints (CEP-*) | Warehouse / address / contact refs | Native | |
| Deploy / Undeploy / REMOVING | Item enable/disable or Stock Entry cancel in progress | Native + fixture | Preserve wrong-banner defect (SHN-662) as **async lifecycle** failure |
| Inventory Monitor + CPU/Mem/Disk health | Stock Availability + fulfillment backlog dashboard | Native + config | Delete health formulas based on resource % |
| Job Orchestrator (telecom) | RQ Job / scheduled stock or notification jobs | Native | Keep “status not updated” style bugs |
| Topology visualization | Unsupported **or** warehouse map | Unsupported unless redesigned | Flag for approval |
| App Awareness / priority queues | Pricing/Shipping rules **or** unsupported | Partial / Unsupported | Flag for approval |
| Fulfillment Network epic titles (855+) | Rename “platform” only; keep infra AC | N/A | Terminology scrub, not feature replace |

---

## 5. ERPNext feature mapping matrix (Phase A)

| Business Feature | Related Ticket IDs (cluster) | Native ERPNext Capability | Implementation Type | Required Changes | Est. Effort |
|---|---|---|---|---|---|
| Inventory Reservation Monitor | SHN-156 core; SHN-185, SHN-533, SHN-188, SHN-337, SHN-351 | Stock Reservation Entry | Native requiring configuration **or** Minimal custom list if Active/Expired UX mandatory | Align statuses/filters; scenario for blank item name | M |
| Warehouse CRUD | SHN-154; SHN-165, SHN-167, SHN-169, SHN-524/535/536 | Warehouse | Native | Phase B: “equipment assigned” → stock/bins | S |
| Auth / RBAC | SHN-153 cluster | User, Role, Role Permission | Native | ShopNova roles only | S |
| Stock Availability Dashboard | Replaces B/E health widgets | Stock Balance, Stock Projected Qty, Workspace Number Card | Native + config | New cards; delete equipment health | M |
| Order Fulfillment Summary | Replaces channels SHN-901/1012–1014 cluster | Pick List, Delivery Note, Sales Order | Native + config | Summary header widget; missing-summary defect fixture | L |
| Stock Transfer Rules / Transfers | Replaces C/D wizard & connections | Stock Entry (Material Transfer), Material Request | Native | Redesign SHN-563 cluster AC | M |
| Item activation / deactivation | Replaces deploy/REMOVING | Item.disabled + optional Workflow | Native + config | SHN-662 async wrong-state banner | M |
| Ops Dashboard (orders/stock) | Replaces SHN-157 family | Workspace, reports | Native + config | Drop link Up/Down health | M |
| Returns / cancel lifecycle | Supports removal-style defects | Sales Invoice Return / DN Return | Native | Map selected bugs only | M |
| Background business jobs | Replaces Job Orchestrator stories | Frappe RQ | Native | Rewrite job domain language | S |
| Pricing / shipping rules | Candidate for App Awareness REPLACE | Pricing Rule, Shipping Rule | Native | **Only if** QoS cluster approved for this mapping | L |
| Network Topology UI | SHN-158, SHN-192 | — | **Unsupported — manual review** | Redesign or structural preserve with empty/stub business meaning | M |
| Custom SN Fulfillment Equipment / Channel / Wizard | Current ERP app | — | **DELETE after replacement validated** | Do not duplicate native stock | — |
| Custom SN Inventory Reservation | Current ERP app | Stock Reservation Entry | **REVIEW** — keep until native UX proven | Prefer delete if native list meets SHN-185 | M |

Official Stock Reservation docs fetch timed out (504); prior spike notes and ERPNext v16 codebase already confirm Stock Reservation Entry exists with Draft/Reserved/Delivered/Cancelled — corpus Active/Expired remains a **known semantic gap** (document in Phase B).

---

## 6. Related ticket clusters (tight)

| Seed / epic | Class | Approx. size | Action after approval |
|---|---|---|---|
| SHN-155 Equipment Management | REPLACE | ~252 (direct+tests+1-hop) | Full cluster redesign |
| SHN-157 Fulfillment Dashboard | REPLACE | ~26 | Dashboard → stock/fulfillment KPIs |
| SHN-158 Topology | REPLACE | 2 | Unsupported or warehouse map |
| SHN-340 App Awareness | REPLACE | ~31 | Pricing/shipping **or** unsupported |
| SHN-156 Reservation | KEEP_REFINE | ~30 core KEEP; equipment tests wrongly linked via relates already classified REPLACE | Preserve reservation stories/tests |
| SHN-153 Auth | KEEP | ~25 | Terminology only if needed |
| SHN-154 Warehouse | KEEP | ~39 | Scrub equipment-assignment copy |
| Orphan strong (no epic) | mostly REPLACE | 58 initially; folded into REPLACE | Include in theme redesign |

---

## 7. Representative before → after (semantic)

### KEEP — SHN-185 (User Story)

- **Before (keep):** Admin views inventory reservation list with status/qty; read-only; filters All/Active/Expired.  
- **After:** Same evaluation intent on **Stock Reservation Entry** (or thin wrapper). No equipment language.

### KEEP — SHN-533 (Bug)

- **Before (keep):** Product name blank in reservation list while other columns populated.  
- **After:** Same defect against Item link / fetch mapping — **not** interchangeable with missing row or filter bugs.

### REPLACE — SHN-563 (User Story)

- **Before:** Configure Equipment Step 2 — Transfer Policy Groups, hub–spoke, warehouse integrations, CEP endpoints.  
- **Proposed after:** Configure **inter-warehouse transfer** (Material Transfer): source/target warehouses, items, optional approval — preserve multi-step validation and negative CEP-shaped **ID format** only if still meaningful as Warehouse/Item codes.  
- **Risk:** Blind field rename would recreate telecom. Needs AC rewrite.

### REPLACE — SHN-901 / SHN-1012 (Story + Bug)

- **Before:** Equipment Channels tab; summary “N of T Up” / em-dash / “0 of T Up” missing.  
- **Proposed after:** Fulfillment progress summary on Pick List or Sales Order (e.g. “N of T lines picked”); preserve **missing summary** variants across Unknown/all-down analogues (e.g. unknown/cancelled line states).  
- **Risk:** High — largest test cluster; must stay internally consistent.

### REPLACE — SHN-662 (Bug)

- **Before:** `config_status=REMOVING`, wrong “Inventory Monitor” banner vs undeploy-in-progress.  
- **Proposed after:** Item/Stock Entry **cancellation in progress**; wrong banner vs expected “cancellation in progress”.  
- **Risk:** Medium — preserve expected vs actual; no explanatory screenshot chrome.

### REPLACE — SHN-157 / SHN-639

- **Before:** Dashboard widgets for equipment status and connection health.  
- **Proposed after:** Cards for warehouses, open orders, stockouts, incomplete picks.

---

## 8. Phase 2 sample disposition

| Ticket | PNG present | Disposition |
|---|---|---|
| SHN-185 | yes | **KEEP** evidence if corpus unchanged for reservation; else regenerate after native switch |
| SHN-533 | yes | **KEEP** pattern |
| SHN-563 | yes | **REPLACE** screenshot + cluster after approval |
| SHN-1012 | yes | **REPLACE** |
| SHN-662 | yes | **REPLACE** |

Prior Phase 2 approval is **not** valid for 563/1012/662. Reservation samples remain conditionally valid.

---

## 9. Semantic changes and evaluation risks

1. **~70% of tickets** need content redesign — evaluation difficulty must be preserved (relationships, dangling links, empty tests, contradictions) without preserving NIC/health math.  
2. **Status model clash:** Reservation Active/Expired vs ERPNext Draft/Reserved/… — explicit Phase B decision.  
3. **App Awareness / Topology unsupported** without forcing false e-commerce mappings — need human choice.  
4. **Glossary + seeds + custom DocTypes** currently teach the wrong domain to any human/tool reading spike artifacts (exclude from RAG; redesign glossary in Phase B).  
5. **Screenshot count freeze:** still 72 refs / 69 unique after redesign — no extra PNGs without approval.  
6. **False-friend vocabulary:** “Fulfillment Network”, “channel”, “partner”, “health” appear in KEEP infra titles — Phase B rename carefully so KEEP infra is not mistaken for REPLACE business UI.

---

## 10. Effort (indicative)

| Workstream | Effort |
|---|---|
| Phase B corpus redesign (411 tickets, cluster-consistent) | **XL** |
| Glossary + mapping docs rewrite | M |
| Delete equipment DocTypes + seeds/scenarios; native workflows | L |
| Reservation native alignment + SHN-185/533 | M |
| Five sample screenshots (post-approval Phase C) | M |
| Remaining 64 PNGs (Phase D) | L |
| Unsupported decisions (topology, app awareness) | blocking until approved |

---

## 11. Unsupported / manual decisions required

1. **SHN-158 Topology** — redesign to warehouse map vs structural stub vs other.  
2. **SHN-340 App Awareness / QoS** — map to Pricing/Shipping Rules vs remove business meaning while keeping ticket shells.  
3. **Stock Reservation status labels** — customize ERPNext vs change corpus filters (prefer changing implementation to match corpus for eval stability).  
4. **SHN-869 / SHN-871** REVIEW pair.  
5. **Whether SN Inventory Reservation custom DocType survives** once native list is tried.  
6. **SHN-524/535/536** — KEEP with wording scrub (“equipment” → stock) vs deeper warehouse-stock rules.

---

## 12. What Phase A did **not** do

- No edits to active `corpus.json`  
- No DocType deletion  
- No screenshot deletion of the five samples  
- No Langfuse/LangSmith runs  
- No commits / pushes  

---

## Approval request

Please approve or amend:

1. REPLACE / KEEP / REVIEW splits (411 / 176 / 2)  
2. Proposed replacement themes in §4–§5  
3. Unsupported items in §11  
4. Proceed to **Phase B** (in-place corpus redesign + incremental cleanup of superseded spike/ERP artifacts)

Machine-readable lists: `phase_a_business_domain_audit.json`.  
Cleanup inventory: `phase_a_cleanup_inventory.md`.
