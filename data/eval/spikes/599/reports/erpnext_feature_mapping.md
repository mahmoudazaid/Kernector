# ShopNova ↔ ERPNext Feature Mapping Matrix

**ERPNext / Frappe target:** `version-16` (via `frappe/bench` development stack)  
**Corpus:** `data/eval/spikes/599/corpus.json`  
**SHA256:** `590b4e76b5ff7bbe1d82c067457da2f00a0f8cc3d584b68861e81ecaac30be0a`  
**Scope:** 589 tickets; 72 PNG attachment references → 69 unique files.

Verified against ERPNext v16 Stock / Asset / User modules (native Stock Reservation Entry exists with statuses Draft / Reserved / Delivered / Cancelled — **not** Active / Expired). Corpus list UX therefore requires a custom DocType.

| ShopNova functionality | ERPNext equivalent | Native or custom | Related ticket IDs (representative) | Implementation required |
|---|---|---|---|---|
| Warehouse Management | Warehouse | Native | SHN-185, SHN-533, SHN-563, warehouse-named screens | Seed Warehouses: Cairo Hub, Alexandria DC, Giza Fulfillment, Port Said Hub |
| Product Catalog | Item | Native | SHN-185, SHN-533, product/SKU attachments | Seed Items/SKUs aligned to reservation product IDs |
| Inventory Reservations | Stock Reservation Entry (status mismatch) → **SN Inventory Reservation** | Custom DocType + list counters | SHN-185, SHN-533, reservation monitor screens | Custom list: Status, Product, Product ID, Warehouse, Reservation ID, Qty; filters All/Active/Expired; expired-first sort |
| Fulfillment Equipment | Asset (insufficient for channels/config_status) → **SN Fulfillment Equipment** | Custom DocType | SHN-563, SHN-662, SHN-901, SHN-1012/1013/1014, equipment inventory screens | Fields: equipment_key, name, status, config_status, serial, model, control_endpoint; Channels child table |
| Operational Channels | — → **SN Equipment Channel** (child) | Custom child DocType | SHN-901, SHN-1012/1013/1014, channel-api/snap | Channel, Status (Up/Down/Unknown), Rated Capacity, Throughput (Live), Error Rate; optional header summary |
| Transfer Policy Groups | — → fields on **SN Equipment Config Wizard** | Custom DocType (wizard form) | SHN-563 Step 2, transfer-routing screens | Step 2 card: Hub–Spoke / Direct / Routing sections with CEP-* endpoint validation shape |
| Warehouse Integrations | — → wizard Hub–Spoke / Direct sections | Custom (wizard fields) | SHN-563, integration-related screens | Mandatory integration fields from SHN-563 AC |
| Operational Health | Dashboard / Number Card | Custom Workspace + later Number Cards | SHN-721 family, health dashboard attachments | Phase 3: health math screens using corpus formulas; Phase 2 N/A |
| User Management | User + Role | Native (+ ShopNova roles) | Admin login flows across bugs | Roles: ShopNova Admin, Inventory Viewer, Fulfillment Ops Admin; user Adam Clark where referenced |
| Equipment Config Wizard | — → **SN Equipment Config Wizard** | Custom DocType | SHN-563 | Multi-step form; Phase 2 seeds Step 2 Transfer Policy Groups |
| Defect: blank product name | Scenario seed on SN Inventory Reservation | Scenario fixture | SHN-533 | `product_name` empty while other columns populated |
| Defect: missing channel summary | `hide_channel_summary` on equipment | Scenario fixture | SHN-1012, SHN-1013, SHN-1014 | Channels table renders; `#equipment-channels-panel` has no header summary |
| Defect: REMOVING wrong banner | `banner_mode=defect_removing` | Scenario fixture | SHN-662 | Shows “Equipment no longer in Inventory Monitor…” instead of undeploy-in-progress |

## Attachment theme → implementation (all 69 PNGs)

| Theme cluster | Approx. unique PNGs | Primary DocType / page |
|---|---|---|
| Inventory reservation list / monitors | ~8 | SN Inventory Reservation |
| Equipment inventory / details / REMOVING | ~12 | SN Fulfillment Equipment |
| Channels tab / selenium channel panels | ~10 | SN Equipment Channel + form JS |
| Configure Equipment / TPG wizard | ~6 | SN Equipment Config Wizard |
| Transfer routing / channel API snaps | ~8 | Wizard + channel list views |
| Health / throughput dashboards | ~10 | Workspace Number Cards (Phase 3) |
| User / role / misc ops | remainder | Native User/Role + Ops workspace |

## Non-goals

- No ERPNext core patches
- No full e-commerce storefront
- No connection to real company systems
- Seeds, scenarios, Playwright, mapping docs excluded from RAG ingestion
