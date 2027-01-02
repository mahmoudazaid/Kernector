# ShopNova ↔ ERPNext Feature Mapping Matrix

**ERPNext / Frappe target:** `version-16` (via `frappe/bench` development stack)  
**Corpus:** `data/eval/spikes/599/corpus.json`  
**SHA256 (Step 1 approved):** `5dcef253a29f7b8a352723a1704edf37b24d31bfc51a0c05f5872fbe1a78eb58`  
**Scope:** 589 tickets; 72 PNG attachment references → 69 unique files.

Verified against ERPNext v16.63.0 Stock module: native **Stock Reservation Entry** statuses are  
`Draft / Partially Reserved / Reserved / Partially Delivered / Partially Used / Delivered / Cancelled / Closed`.  
There is **no** Active or Expired status. Delivered = fulfillment completion; Cancelled = unreserve.

| ShopNova functionality | ERPNext equivalent | Native or custom | Related ticket IDs | Implementation |
|---|---|---|---|---|
| Warehouse Management | Warehouse | Native | SHN-185, SHN-533, SHN-563 | Seed: Cairo Hub, Alexandria DC, Giza Fulfillment, Port Said Hub |
| Product Catalog | Item | Native | SHN-185, SHN-533, SHN-662 | Seed SKUs; blank `item_name` fixture for SHN-533 |
| Inventory Reservations | Stock Reservation Entry | **Native** (+ Client Script counters) | SHN-185, SHN-533, SHN-351, SHN-510–512 | Enable Stock Settings reservation; seed via Sales Order; counters Total/Reserved/Delivered |
| Stock Transfer Rules wizard | SN Stock Transfer Config | Custom (thin) | SHN-563 | Step 2 warehouse-pair rules; validates unknown/duplicate pairs |
| Order Fulfillment Lines | SN Order Fulfillment | Custom (thin) | SHN-901, SHN-1012 | Child table + optional missing header summary defect |
| Item lifecycle banner | Item custom fields + form JS | Custom fields | SHN-662 | `custom_lifecycle_status=CANCELLING` defective banner |
| User Management | User + Role | Native | Admin flows | ShopNova Admin, Inventory Viewer, Fulfillment Ops Admin |

## Superseded (removed in Step 2)

| Removed | Reason |
|---|---|
| SN Inventory Reservation (Active/Expired) | Replaced by native Stock Reservation Entry |
| SN Fulfillment Equipment / SN Equipment Channel / SN Equipment Config Wizard | Replaced by order fulfillment + stock transfer config (e-commerce semantics) |

## Non-goals

- No ERPNext core patches
- No full e-commerce storefront
- No connection to real company systems
- Seeds, scenarios, Playwright, mapping docs excluded from RAG ingestion
