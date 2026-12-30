"""Force-drop superseded ShopNova DocTypes without loading deleted controllers."""

from __future__ import annotations


def run() -> dict:
    import frappe

    superseded = [
        "SN Inventory Reservation",
        "SN Fulfillment Equipment",
        "SN Equipment Channel",
        "SN Equipment Config Wizard",
    ]
    dropped = []
    for dt in superseded:
        if not frappe.db.exists("DocType", dt):
            continue
        table = f"tab{dt}"
        try:
            frappe.db.sql(f"DROP TABLE IF EXISTS `{table}`")
        except Exception:
            frappe.log_error(title=f"drop table {table}")
        # Remove DocType and related metadata without controller import.
        frappe.db.sql("delete from `tabDocType` where name=%s", dt)
        frappe.db.sql("delete from `tabDocField` where parent=%s", dt)
        frappe.db.sql("delete from `tabCustom Field` where dt=%s", dt)
        frappe.db.sql("delete from `tabProperty Setter` where doc_type=%s", dt)
        frappe.db.sql(
            "delete from `tabDocPerm` where parent=%s",
            dt,
        )
        frappe.db.sql(
            "delete from `tabWorkspace Link` where link_to=%s and link_type='DocType'",
            dt,
        )
        dropped.append(dt)
    frappe.db.commit()
    frappe.clear_cache()
    return {"dropped": dropped}
