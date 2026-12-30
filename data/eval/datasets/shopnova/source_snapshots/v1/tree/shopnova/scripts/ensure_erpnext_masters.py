"""Ensure minimal ERPNext masters exist for ShopNova Phase-2 seeds."""

from __future__ import annotations


def run() -> dict:
    import frappe

    created: list[str] = []

    for name, purpose in [
        ("Material Receipt", "Material Receipt"),
        ("Material Issue", "Material Issue"),
        ("Material Transfer", "Material Transfer"),
        ("Manufacture", "Manufacture"),
        ("Repack", "Repack"),
        ("Send to Subcontractor", "Send to Subcontractor"),
    ]:
        if not frappe.db.exists("Stock Entry Type", name):
            frappe.get_doc(
                {"doctype": "Stock Entry Type", "name": name, "purpose": purpose}
            ).insert(ignore_permissions=True)
            created.append(f"Stock Entry Type:{name}")

    currency = (
        frappe.db.get_value("Company", {}, "default_currency")
        or frappe.db.get_single_value("Global Defaults", "default_currency")
        or "USD"
    )
    for pl, buying, selling in [
        ("Standard Buying", 1, 0),
        ("Standard Selling", 0, 1),
    ]:
        if not frappe.db.exists("Price List", pl):
            frappe.get_doc(
                {
                    "doctype": "Price List",
                    "price_list_name": pl,
                    "buying": buying,
                    "selling": selling,
                    "enabled": 1,
                    "currency": currency,
                }
            ).insert(ignore_permissions=True)
            created.append(f"Price List:{pl}")

    # Selling Settings defaults.
    ss = frappe.get_single("Selling Settings")
    changed = False
    if not ss.selling_price_list and frappe.db.exists("Price List", "Standard Selling"):
        ss.selling_price_list = "Standard Selling"
        changed = True
    if not ss.customer_group and frappe.db.exists("Customer Group", "Individual"):
        ss.customer_group = "Individual"
        changed = True
    if not ss.territory and frappe.db.exists("Territory", "Egypt"):
        ss.territory = "Egypt"
        changed = True
    if changed:
        ss.save(ignore_permissions=True)

    # Fiscal Year covering today (seed posting dates).
    year_name = "2026"
    if not frappe.db.exists("Fiscal Year", year_name):
        fy = frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": year_name,
                "year_start_date": "2026-01-01",
                "year_end_date": "2026-12-31",
            }
        )
        fy.insert(ignore_permissions=True)
        created.append(f"Fiscal Year:{year_name}")
    # Ensure company is linked for auto FY selection.
    company = frappe.db.get_value("Company", {}, "name")
    if company and frappe.db.exists("Fiscal Year", year_name):
        fy = frappe.get_doc("Fiscal Year", year_name)
        if company not in [row.company for row in fy.companies]:
            fy.append("companies", {"company": company})
            fy.save(ignore_permissions=True)

    # Company stock accounts / defaults.
    if company:
        company_doc = frappe.get_doc("Company", company)
        updates = {
            "default_inventory_account": "Stock In Hand - SN",
            "stock_adjustment_account": "Stock Adjustment - SN",
            "stock_received_but_not_billed": "Stock Received But Not Billed - SN",
            "cost_of_goods_sold_account": "Cost of Goods Sold - SN",
        }
        for field, account in updates.items():
            if hasattr(company_doc, field) and not company_doc.get(field):
                if frappe.db.exists("Account", account):
                    company_doc.set(field, account)
        if not company_doc.default_warehouse:
            wh = frappe.db.get_value(
                "Warehouse", {"company": company, "warehouse_name": "Stores"}, "name"
            ) or frappe.db.get_value("Warehouse", {"company": company}, "name")
            if wh:
                company_doc.default_warehouse = wh
        if not company_doc.cost_center:
            cc = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
            if cc:
                company_doc.cost_center = cc
        company_doc.save(ignore_permissions=True)

    # Stock Settings.
    stock = frappe.get_single("Stock Settings")
    stock.enable_stock_reservation = 1
    stock.allow_partial_reservation = 1
    if not stock.stock_uom and frappe.db.exists("UOM", "Nos"):
        stock.stock_uom = "Nos"
    stock.save(ignore_permissions=True)

    # Buying Settings.
    if frappe.db.exists("DocType", "Buying Settings"):
        bs = frappe.get_single("Buying Settings")
        if not bs.buying_price_list and frappe.db.exists("Price List", "Standard Buying"):
            bs.buying_price_list = "Standard Buying"
            bs.save(ignore_permissions=True)

    frappe.db.commit()
    return {
        "created": created,
        "stock_entry_types": frappe.db.count("Stock Entry Type"),
        "price_lists": frappe.db.count("Price List"),
    }
