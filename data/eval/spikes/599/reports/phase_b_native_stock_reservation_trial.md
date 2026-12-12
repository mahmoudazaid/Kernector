# Phase B — Native Stock Reservation Trial Findings

## Source of truth
Installed ERPNext DocType: `Stock Reservation Entry`
(`frappe-bench/apps/erpnext/erpnext/stock/doctype/stock_reservation_entry/stock_reservation_entry.json`)

Official docs: https://docs.frappe.io/erpnext/user/manual/en (Stock → Stock Reservation)

## Supported statuses (installed)
Draft, Partially Reserved, Reserved, Partially Delivered, Partially Used, Delivered, Cancelled, Closed.

## UX / functionality trial (code + schema; live UI deferred to Phase C)
| Capability | Native SRE | Notes |
|---|---|---|
| Item + Warehouse + Qty fields | Yes | Core fields present |
| List view / filters by status | Yes | Status select field |
| Permissions | Yes | Standard DocType perms |
| Lifecycle (reserve → deliver/cancel/close) | Yes | Native workflow |
| Reporting | Yes | Stock reports + SRE list |
| Blank / missing item name display | Reproducible via fixture | Supports SHN-533 defect pattern without custom DocType |
| Active / Expired statuses | **No** | Mapped corpus → Reserved / Cancelled |

## Gaps vs custom SN Inventory Reservation
No genuine functional gap identified for the KEEP monitoring/filter/bug scenarios after status remapping.
Custom statuses Active/Expired are **not** native and must not be reintroduced.

## Recommendation
**Remove custom SN Inventory Reservation in Phase C** after confirming list filters and SHN-533 fixture on the running site.
If a gap appears during live UX trial, propose minimal customization and request approval before implementing.
