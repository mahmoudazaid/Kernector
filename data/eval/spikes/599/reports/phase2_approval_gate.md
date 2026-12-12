# Phase 2 — ShopNova ERPNext approval gate

**Status:** awaiting explicit approval before Phase 3  
**Corpus SHA256:** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a` (unchanged after cleanup)  
**ERPNext:** Frappe/ERPNext `version-16` via isolated `shopnova-erp` Docker Compose  
**Isolation root:** `/Users/oie/development/shopnova-erp/`  
**Site:** local Desk on port 8000 (credentials live only in the isolated ERPNext env — not committed)  
**Cleanup:** legacy HTML mockups removed — see `cleanup_validation_report.md`

## Feature mapping (native vs custom)

Full matrix: `erpnext_feature_mapping.md` and `/Users/oie/development/shopnova-erp/apps/shopnova/docs/feature_mapping.md`

| Area | Native ERPNext | Custom `shopnova` app |
|---|---|---|
| Warehouses, Items, Users/Roles | Yes | Seed only |
| Inventory reservation list (Active/Expired + counters) | Stock Reservation Entry status model insufficient | **SN Inventory Reservation** |
| Fulfillment equipment + channels | Asset insufficient | **SN Fulfillment Equipment** + channel child |
| Config wizard / Transfer Policy Groups | None | **SN Equipment Config Wizard** |
| Defect scenarios (blank product, missing summary, wrong REMOVING banner) | None | Scenario seed + client JS |

## Phase-2 samples (live ERPNext Playwright 1440×900)

| Ticket | File | Corpus check | Verdict |
|---|---|---|---|
| SHN-185 | `attachments/SHN-185/shn-185-attachment-1.png` | Unfiltered monitoring list; Total/Active/Expired; product names filled | Matches story |
| SHN-533 | `attachments/SHN-533/shn-533-attachment-1.png` | RSV-10533 Product blank; Product ID present; other rows named | Intended defect only |
| SHN-563 | `attachments/SHN-563/image (19).png` | Wizard Step 2 Transfer Policy Groups for Cairo-Sort-07 | Matches AC Step 2 |
| SHN-1012 | `attachments/SHN-1012/SHN-901-channels-panel-missing-summary.png` | EQH-87043 DEPLOYED; channels Up/Down/Unknown; no header “N of T Up” | Matches missing-summary defect (`selenium-screenshot-303.png` still pending regen) |
| SHN-662 | `attachments/SHN-662/selenium-screenshot-20.png` | EQH-87042 REMOVING; banner = corpus **Actual** text “Equipment no longer in Inventory Monitor…” (not expected undeploy message; not an eval hint) | Matches wrong-banner defect |

All five are byte-distinct; provenance = running ShopNova Desk. Manifest status = `pending_visual_approval` (not approved).

## Remaining effort (estimate)

| Work | Estimate |
|---|---|
| Remaining DocTypes / workspaces / health dashboards for ~64 unique PNGs | 1–2 days |
| Scenario fixtures for SHN-1013/1014 + remaining defects | 0.5 day |
| Playwright capture expansion + resets | 0.5–1 day |
| Manifest update + screenshot validation report | 0.5 day |
| **Phase 3 total** | **~3–4 days** before Phase 4 (eval runs still blocked) |

## Reproduce (Phase 2 only)

```bash
# seed + capture live inside isolated shopnova-erp (see app README)
python3 /Users/oie/development/shopnova-erp/apps/shopnova/playwright/capture_phase2.py
```

## Stop

Do **not** proceed to Phase 3 (remaining screenshots / Langfuse / LangSmith) until these five samples and the feature mapping are explicitly approved.
