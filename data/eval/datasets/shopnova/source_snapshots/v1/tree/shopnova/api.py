"""ShopNova whitelisted API helpers for list counters and scenarios."""

from __future__ import annotations

import frappe


@frappe.whitelist()
def reservation_counters():
    """SHN-185 summary cards mapped to native SRE statuses."""
    if not frappe.db.exists("DocType", "Stock Reservation Entry"):
        return {"total": 0, "reserved": 0, "delivered": 0}
    total = frappe.db.count("Stock Reservation Entry")
    reserved = frappe.db.count(
        "Stock Reservation Entry",
        {"status": ("in", ["Reserved", "Partially Reserved", "Partially Used"])},
    )
    delivered = frappe.db.count(
        "Stock Reservation Entry",
        {"status": ("in", ["Delivered", "Partially Delivered"])},
    )
    return {"total": total, "reserved": reserved, "delivered": delivered}
