# Phase B — ERPNext Feature Mapping (Updated)

Official reference: https://docs.frappe.io/erpnext/user/manual/en  
Stock Reservation: https://docs.frappe.io/erpnext/user/manual/en/stock-reservation

| Corpus theme | Native ERPNext capability | Forced? |
|---|---|---|
| Order Fulfillment | Sales Order, Delivery Note, Pick List | No |
| Inventory Management | Item, Bin, Stock Entry, Warehouse | No |
| Stock Reservations | Stock Reservation Entry | No |
| Stock Transfers | Stock Entry (Material Transfer) | No |
| Warehouse Operations | Warehouse tree, Pick/Pack | No |
| Sales & Fulfillment Analytics | Stock/Sales reports | No |
| Warehouse & Fulfillment Workflows | Warehouse + transfer/pick/pack | No |
| Dev environment / platform connectivity (SHN-869/870/871) | Deployment/ops infra for ERPNext site | No — IT KEEP |

## Stock Reservation status mapping (corrected)
| Legacy | Native | Notes |
|---|---|---|
| Active | Reserved | Currently holding stock |
| Expired | Delivered | Fulfilled; **not** Cancelled |
| Cancelled | Cancelled | Unreserve / Cancel only |

## Custom DocType disposition
SN Inventory Reservation → remove in Phase C after live UX validation (not deleted in Phase B).
