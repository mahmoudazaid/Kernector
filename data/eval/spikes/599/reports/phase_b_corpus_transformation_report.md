# Phase B — Corpus Transformation Report

## SHA256
| | |
|---|---|
| Previous (Phase A freeze) | `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a` |
| Current (Phase B) | `25eca4e49e862c48dc04a70aaab964830757e53fcedd2e44999c4f7147bce975` |
| Protected baseline | `shopnova-erp/.protected_baselines/corpus.590b4e76.phase_a_freeze.json` |

## Scope applied
- **REPLACE** transformed: 411 tickets (cluster-aware e-commerce/WMS themes).
- **KEEP** reservation status updates: SHN-185, SHN-533 + related filter/Cucumber children (`Active`→`Reserved`, `Expired`→`Cancelled`).
- **KEEP** warehouse terminology scrub where required for cross-ticket consistency (e.g. SHN-524).
- **REVIEW** left unmodified pending approval: SHN-869, SHN-871.
- Post-transform residual cleanup: SHN-192, SHN-563, SHN-897, SHN-899, SHN-944.

## Theme remaps
| Theme | Business domain |
|---|---|
| A Item & Stock Item Lifecycle | Stock Item / Warehouse assignment |
| B Fulfillment Lines & Packing | Fulfillment Lines / pick-pack summary |
| C Stock Transfer Rules | Stock Transfer Rules wizard |
| D Sales & Fulfillment Analytics | Analytics policies (was App Awareness / SHN-340) |
| E Warehouse & Fulfillment Workflows | Workflow Map (was Topology / SHN-158) |
| F RQ / Background Jobs | Frappe RQ workers (infra preserved) |
| G/H Misc | Generic commerce wording |

## Native Stock Reservation model
Installed statuses: Draft, Partially Reserved, Reserved, Partially Delivered, Partially Used, Delivered, Cancelled, Closed.

| Legacy corpus | Native SRE |
|---|---|
| Active | Reserved |
| Expired | Cancelled |

Custom **SN Inventory Reservation**: prefer remove in Phase C after UX trial (see `phase_b_native_stock_reservation_trial.md`).

## Cluster highlights
- SHN-158 → Warehouse & Fulfillment Workflows (+ SHN-192 map, related bugs/tests).
- SHN-340 → Sales & Fulfillment Analytics (+ SHN-343–348 policy stories).
- SHN-563 / SHN-662 / SHN-901 / SHN-1012 rewritten with related clusters.
- SHN-185 / SHN-533 confirmed **KEEP** under native SRE list semantics.

## Validation summary
| Check | Result |
|---|---|
| Ticket count | 589 |
| Unique source_ids | 589 |
| Relationship fingerprint | UNCHANGED |
| REPLACE residual prohibited patterns | 0 |
| Empty/incomplete preserved | 78 |
| Attachment filename refs | 75 |

## Explicit non-actions (awaiting approval)
- Phase C ERPNext DocType implementation / screenshot regeneration
- Deletion of custom DocTypes / PNG samples / seed scripts
- Langfuse / LangSmith runs
- Git commit / push / merge
