# Native Stock Reservation Entry Lifecycle

Verified against installed ERPNext + https://docs.frappe.io/erpnext/user/manual/en/stock-reservation

## Statuses
Draft → Partially Reserved → Reserved → Partially Delivered / Partially Used → Delivered  
Branch: Cancelled (Unreserve, docstatus=2), Closed

## Not present
Active, Expired

## Mapping used in corpus
Active → Reserved · Expired → Delivered · Cancelled → Cancelled

Corpus SHA: `c5870b6573cd8d15231ae5c7ec290f58ab858059fa4aefa1d69c405cf66a88eb`
