# ShopNova Spike #599 — Dataset Validation (Step 2)

**Status:** AWAITING_STEP2_VISUAL_APPROVAL  
**Corpus SHA256 (approved, unchanged):** `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`  
**Step 1:** approved subject to reservation lifecycle verification across linked stories/bugs/tests  
**Machine-readable twin:** `reports/dataset_validation.json`

## Verdict

Step 2 ERPNext native validation and five-sample regeneration are complete. Corpus was not modified. Screenshots await explicit visual approval before Step 3.

| Check | Result |
| --- | --- |
| Approved corpus SHA still on disk | PASS (`5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`) |
| Native SRE DocType / statuses | PASS |
| `reservation_counters` HTTP = SRE counts | PASS (`total=12`, `reserved=8`, `delivered=2`) |
| SN Inventory Reservation removed | PASS |
| Five Playwright samples regenerated | PASS |
| Screenshot visual approval | PENDING |
| Step 3 | NOT STARTED |

## Native ERPNext validation

- **ERPNext** 16.63.0 / **Frappe** 16.65.0 — site `development.localhost`
- Isolation root: `/Users/oie/development/shopnova-erp/`
- Native SRE statuses: Draft · Partially Reserved · Reserved · Partially Delivered · Partially Used · Delivered · Cancelled · Closed
- Semantics confirmed: **Delivered** = fulfillment complete; **Cancelled** = intentional unreserve; Active/Expired not native
- Seeded fixtures: 12 SREs, OF-87043, STC-CAIRO-HUB, SKU-NOVA-BLANK (Reserved), SKU-EQ-87042 (CANCELLING)
- `reservation_counters` maps Total / Reserved / Delivered to native SRE only (HTTP verified after fresh `bench serve --noreload`)

## Custom cleanup (incremental)

**Removed (superseded by native SRE):** SN Inventory Reservation, SN Fulfillment Equipment, SN Equipment Channel, SN Equipment Config Wizard.

**Retained (thin custom where native insufficient):** SN Order Fulfillment / SN Fulfillment Line; SN Stock Transfer Config / Rule; `doctype_list_js` counters on Stock Reservation Entry list.

## Phase 2 samples (pending visual approval)

| Ticket | Route | SHA256 | Bytes |
| --- | --- | --- | ---: |
| SHN-185 | `/app/stock-reservation-entry` | `f19ad035…c046e8` | 155898 |
| SHN-533 | `/app/stock-reservation-entry?status=Reserved` | `33d6d19b…b599c7` | 121499 |
| SHN-563 | `/app/sn-stock-transfer-config` | `bef830b9…f6b61b` | 93463 |
| SHN-1012 | `/app/sn-order-fulfillment/OF-87043` | `4c02c963…157156` | 93568 |
| SHN-662 | `/app/item/SKU-EQ-87042` | `5a38a448…893734` | 128366 |

Capture: `apps/shopnova/playwright/capture_phase2.py` @ 1440×900. Manifest: `attachment_manifest.json`.

### What each shot should show

- **SHN-185** — SRE list with Total 12 / Reserved 8 / Delivered 2 counters
- **SHN-533** — Reserved filter; SKU-NOVA-BLANK row outlined
- **SHN-563** — STC-CAIRO-HUB transfer rules table
- **SHN-1012** — OF-87043 fulfillment lines; header summary hidden
- **SHN-662** — Item SKU-EQ-87042 CANCELLING + Stock Availability banner

## Out of scope / stopped

- Step 3 (remaining attachment regeneration / evaluation wiring)
- Langfuse / LangSmith
- Commits, pushes, merges
- Corpus edits (none)

## Approval gate

**Stop here.** Explicit visual approval of the five screenshots is required before Step 3.
