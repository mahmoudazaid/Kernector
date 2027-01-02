"""Temporary SRE probe for Step 2. Safe to delete after validation."""


def run():
    import os

    import erpnext
    import frappe

    out = []
    out.append(f"erpnext {erpnext.__version__}")
    sre = bool(frappe.db.exists("DocType", "Stock Reservation Entry"))
    out.append(f"SRE exists {sre}")
    if sre:
        meta = frappe.get_meta("Stock Reservation Entry")
        out.append(f"module {meta.module}")
        for f in meta.fields:
            if f.fieldname == "status":
                out.append(f"STATUS_OPTIONS {f.options}")
            if f.fieldname in (
                "status",
                "item_code",
                "warehouse",
                "reserved_qty",
                "delivered_qty",
                "voucher_type",
                "voucher_no",
            ):
                out.append(f"field {f.fieldname} {f.fieldtype} {(f.options or '')[:80]}")
        out.append(f"sre_count {frappe.db.count('Stock Reservation Entry')}")
    for dt in (
        "SN Inventory Reservation",
        "SN Fulfillment Equipment",
        "SN Equipment Config Wizard",
        "SN Equipment Channel",
    ):
        exists = bool(frappe.db.exists("DocType", dt))
        out.append(f"{dt} {exists} {frappe.db.count(dt) if exists else 0}")
    ss = frappe.get_single("Stock Settings")
    out.append(
        f"enable_stock_reservation {getattr(ss, 'enable_stock_reservation', None)}"
    )
    root = "/workspace/development/frappe-bench/apps/erpnext"
    for dirpath, _, files in os.walk(root):
        for fn in files:
            if fn == "stock_reservation_entry.py":
                path = os.path.join(dirpath, fn)
                out.append(f"controller {path}")
                text = open(path, encoding="utf-8").read()
                for needle in (
                    "Draft",
                    "Partially Reserved",
                    "Reserved",
                    "Partially Delivered",
                    "Delivered",
                    "Cancelled",
                    "Closed",
                    "Partially Used",
                ):
                    if needle in text:
                        out.append(f"  mentions {needle}")
    print("\n".join(out))
    return {"ok": True, "lines": out}
