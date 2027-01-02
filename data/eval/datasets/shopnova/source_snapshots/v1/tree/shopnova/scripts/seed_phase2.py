"""Seed Phase-2 ShopNova fixtures on native ERPNext + thin custom screens.

Run via: bench --site <site> execute shopnova.scripts.seed_phase2.run
"""

from __future__ import annotations


def run(scenario: str = "phase2") -> dict:
    import frappe

    _enable_stock_reservation()
    _clear_prior_docs()
    warehouses = _seed_warehouses_items()
    _seed_stock(warehouses)
    sre_names = _seed_native_reservations(warehouses, scenario)
    _seed_transfer_config(warehouses)
    _seed_order_fulfillment(warehouses, scenario)
    _seed_cancelling_item(warehouses)
    frappe.db.commit()
    return {
        "ok": True,
        "scenario": scenario,
        "sre_count": len(sre_names),
        "sre_names": sre_names,
    }


def _enable_stock_reservation() -> None:
    import frappe

    ss = frappe.get_single("Stock Settings")
    ss.enable_stock_reservation = 1
    ss.allow_partial_reservation = 1
    ss.allow_negative_stock = 0
    ss.save(ignore_permissions=True)


def _clear_prior_docs() -> None:
    import frappe

    # Clear superseded custom inventory reservations first (incremental cleanup).
    if frappe.db.exists("DocType", "SN Inventory Reservation"):
        for name in frappe.get_all("SN Inventory Reservation", pluck="name"):
            frappe.delete_doc(
                "SN Inventory Reservation", name, force=True, ignore_permissions=True
            )

    for dt in (
        "SN Stock Transfer Config",
        "SN Order Fulfillment",
        "SN Fulfillment Equipment",
        "SN Equipment Config Wizard",
    ):
        if not frappe.db.exists("DocType", dt):
            continue
        for name in frappe.get_all(dt, pluck="name"):
            frappe.delete_doc(dt, name, force=True, ignore_permissions=True)

    # Cancel existing demo SREs created for ShopNova seeds.
    if frappe.db.exists("DocType", "Stock Reservation Entry"):
        for name in frappe.get_all(
            "Stock Reservation Entry",
            filters={"project": "ShopNova-Phase2"},
            pluck="name",
        ):
            try:
                doc = frappe.get_doc("Stock Reservation Entry", name)
                if doc.docstatus == 1:
                    doc.cancel()
                frappe.delete_doc(
                    "Stock Reservation Entry", name, force=True, ignore_permissions=True
                )
            except Exception:
                frappe.db.set_value(
                    "Stock Reservation Entry", name, "docstatus", 2, update_modified=False
                )


def _company() -> str:
    import frappe

    return frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
        "Company", {}, "name"
    )


def _ensure_item_masters() -> tuple[str, str]:
    """Create minimal Item Group + UOM when the site has empty masters."""
    import frappe

    if not frappe.db.exists("UOM", "Nos"):
        frappe.get_doc({"doctype": "UOM", "uom_name": "Nos", "enabled": 1}).insert(
            ignore_permissions=True
        )
    if not frappe.db.exists("UOM", "Unit"):
        frappe.get_doc({"doctype": "UOM", "uom_name": "Unit", "enabled": 1}).insert(
            ignore_permissions=True
        )

    if not frappe.db.exists("Item Group", "All Item Groups"):
        frappe.get_doc(
            {
                "doctype": "Item Group",
                "item_group_name": "All Item Groups",
                "is_group": 1,
            }
        ).insert(ignore_permissions=True)
    if not frappe.db.exists("Item Group", "Products"):
        frappe.get_doc(
            {
                "doctype": "Item Group",
                "item_group_name": "Products",
                "parent_item_group": "All Item Groups",
                "is_group": 0,
            }
        ).insert(ignore_permissions=True)

    item_group = (
        "Products"
        if frappe.db.exists("Item Group", "Products")
        else frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
    )
    stock_uom = "Nos" if frappe.db.exists("UOM", "Nos") else "Unit"
    return item_group, stock_uom


def _seed_warehouses_items() -> dict[str, str]:
    import frappe

    company = _company()
    warehouse_names = [
        "Cairo Hub",
        "Alexandria DC",
        "Giza Fulfillment",
        "Port Said Hub",
    ]
    warehouses: dict[str, str] = {}
    for wh in warehouse_names:
        existing = frappe.db.get_value(
            "Warehouse", {"warehouse_name": wh, "company": company}, "name"
        )
        if existing:
            warehouses[wh] = existing
            continue
        doc = frappe.get_doc(
            {
                "doctype": "Warehouse",
                "warehouse_name": wh,
                "company": company,
                "is_group": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        warehouses[wh] = doc.name

    item_group, stock_uom = _ensure_item_masters()

    items = [
        ("SKU-NOVA-1001", "Nova Softshell Jacket"),
        ("SKU-NOVA-1002", "ShopNova Daypack 22L"),
        ("SKU-NOVA-1003", "Cairo Hub Tote"),
        ("SKU-NOVA-1004", "SortMax Replacement Belt"),
        ("SKU-NOVA-1005", "Inbound Scan Sleeve"),
        ("SKU-EQ-87042", "Cairo-SKU-Pack-07"),
        ("SKU-NOVA-BLANK", ""),  # SHN-533 blank product name fixture
    ]
    for code, name in items:
        if frappe.db.exists("Item", code):
            if code == "SKU-NOVA-BLANK":
                frappe.db.set_value("Item", code, "item_name", "", update_modified=False)
            continue
        doc = frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": code,
                "item_name": name or code,
                "item_group": item_group,
                "stock_uom": stock_uom,
                "is_stock_item": 1,
                "include_item_in_manufacturing": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        if code == "SKU-NOVA-BLANK":
            frappe.db.set_value("Item", code, "item_name", "", update_modified=False)

    if not frappe.db.exists("Customer Group", "All Customer Groups"):
        frappe.get_doc(
            {
                "doctype": "Customer Group",
                "customer_group_name": "All Customer Groups",
                "is_group": 1,
            }
        ).insert(ignore_permissions=True)
    if not frappe.db.exists("Customer Group", "Individual"):
        frappe.get_doc(
            {
                "doctype": "Customer Group",
                "customer_group_name": "Individual",
                "parent_customer_group": "All Customer Groups",
                "is_group": 0,
            }
        ).insert(ignore_permissions=True)
    if not frappe.db.exists("Territory", "All Territories"):
        frappe.get_doc(
            {
                "doctype": "Territory",
                "territory_name": "All Territories",
                "is_group": 1,
            }
        ).insert(ignore_permissions=True)
    if not frappe.db.exists("Territory", "Egypt"):
        frappe.get_doc(
            {
                "doctype": "Territory",
                "territory_name": "Egypt",
                "parent_territory": "All Territories",
                "is_group": 0,
            }
        ).insert(ignore_permissions=True)

    if not frappe.db.exists("Customer", "ShopNova Retail Walk-in"):
        frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "ShopNova Retail Walk-in",
                "customer_type": "Individual",
                "customer_group": "Individual",
                "territory": "Egypt",
            }
        ).insert(ignore_permissions=True)

    _ensure_project()

    return warehouses


def _seed_stock(warehouses: dict[str, str]) -> None:
    import frappe

    company = _company()
    items = [
        "SKU-NOVA-1001",
        "SKU-NOVA-1002",
        "SKU-NOVA-1003",
        "SKU-NOVA-1004",
        "SKU-NOVA-1005",
        "SKU-EQ-87042",
        "SKU-NOVA-BLANK",
    ]
    # Ensure on-hand for reservation.
    for wh_label, wh_name in warehouses.items():
        rows = []
        for code in items:
            rows.append(
                {
                    "item_code": code,
                    "qty": 200,
                    "t_warehouse": wh_name,
                    "uom": frappe.db.get_value("Item", code, "stock_uom") or "Nos",
                    "conversion_factor": 1,
                    "transfer_qty": 200,
                    "basic_rate": 10,
                }
            )
        se = frappe.get_doc(
            {
                "doctype": "Stock Entry",
                "stock_entry_type": "Material Receipt",
                "company": company,
                "items": rows,
            }
        )
        se.insert(ignore_permissions=True)
        se.submit()


def _ensure_project() -> str:
    import frappe

    project_name = "ShopNova-Phase2"
    existing = frappe.db.get_value("Project", {"project_name": project_name}, "name")
    if existing:
        return existing
    company = _company()
    doc = frappe.get_doc(
        {
            "doctype": "Project",
            "project_name": project_name,
            "status": "Open",
            "company": company,
        }
    )
    doc.insert(ignore_permissions=True)
    return doc.name


def _seed_native_reservations(warehouses: dict[str, str], scenario: str) -> list[str]:
    import frappe
    from frappe.utils import flt

    project = _ensure_project()
    company = _company()
    customer = "ShopNova Retail Walk-in"
    cairo = warehouses["Cairo Hub"]
    alex = warehouses["Alexandria DC"]
    giza = warehouses["Giza Fulfillment"]

    specs = [
        # status_override, item, warehouse, qty, delivered_qty
        ("Reserved", "SKU-NOVA-1001", cairo, 12, 0),
        ("Reserved", "SKU-NOVA-1002", alex, 4, 0),
        ("Reserved", "SKU-NOVA-1003", giza, 20, 0),
        ("Reserved", "SKU-NOVA-1004", cairo, 2, 0),
        ("Delivered", "SKU-NOVA-1005", warehouses["Port Said Hub"], 8, 8),
        ("Delivered", "SKU-NOVA-1001", alex, 1, 1),
        ("Partially Reserved", "SKU-NOVA-1002", cairo, 6, 0),
        ("Cancelled", "SKU-NOVA-1003", warehouses["Port Said Hub"], 3, 0),
        ("Reserved", "SKU-NOVA-1005", giza, 15, 0),
        ("Draft", "SKU-NOVA-1004", cairo, 1, 0),
        ("Reserved", "SKU-NOVA-1001", giza, 9, 0),
        # SHN-533 blank product name row
        ("Reserved", "SKU-NOVA-BLANK", cairo, 5, 0),
    ]

    created: list[str] = []
    for status, item_code, warehouse, qty, delivered in specs:
        item_name = frappe.db.get_value("Item", item_code, "item_name") or item_code
        so = frappe.get_doc(
            {
                "doctype": "Sales Order",
                "company": company,
                "customer": customer,
                "project": project,
                "delivery_date": frappe.utils.today(),
                "items": [
                    {
                        "item_code": item_code,
                        "item_name": item_name,
                        "qty": qty,
                        "rate": 25,
                        "warehouse": warehouse,
                        "delivery_date": frappe.utils.today(),
                    }
                ],
            }
        )
        so.insert(ignore_permissions=True)
        so.submit()

        if status == "Draft":
            # Create SRE draft-like row by inserting then leaving unsubmitted if possible.
            sre = frappe.get_doc(
                {
                    "doctype": "Stock Reservation Entry",
                    "company": company,
                    "project": project,
                    "item_code": item_code,
                    "warehouse": warehouse,
                    "voucher_type": "Sales Order",
                    "voucher_no": so.name,
                    "voucher_detail_no": so.items[0].name,
                    "voucher_qty": qty,
                    "reserved_qty": qty,
                    "delivered_qty": 0,
                    "available_qty": qty,
                    "stock_uom": frappe.db.get_value("Item", item_code, "stock_uom") or "Nos",
                    "reservation_based_on": "Qty",
                    "status": "Draft",
                }
            )
            sre.flags.ignore_validate = True
            sre.flags.ignore_mandatory = True
            try:
                sre.insert(ignore_permissions=True)
                created.append(sre.name)
            except Exception:
                frappe.log_error(title="shopnova draft SRE insert")
            continue

        try:
            so.create_stock_reservation_entries()
        except Exception:
            # Fallback: insert SRE directly for screenshot fixtures.
            sre = frappe.get_doc(
                {
                    "doctype": "Stock Reservation Entry",
                    "company": company,
                    "project": project,
                    "item_code": item_code,
                    "warehouse": warehouse,
                    "voucher_type": "Sales Order",
                    "voucher_no": so.name,
                    "voucher_detail_no": so.items[0].name,
                    "voucher_qty": qty,
                    "reserved_qty": qty,
                    "delivered_qty": delivered,
                    "available_qty": qty,
                    "stock_uom": frappe.db.get_value("Item", item_code, "stock_uom") or "Nos",
                    "reservation_based_on": "Qty",
                    "status": "Reserved",
                }
            )
            sre.flags.ignore_validate = True
            sre.insert(ignore_permissions=True)
            sre.submit()

        sres = frappe.get_all(
            "Stock Reservation Entry",
            filters={"voucher_no": so.name, "voucher_type": "Sales Order"},
            pluck="name",
        )
        for name in sres:
            frappe.db.set_value(
                "Stock Reservation Entry",
                name,
                {
                    "project": project,
                    "status": status,
                    "delivered_qty": flt(delivered),
                    "reserved_qty": flt(qty),
                },
                update_modified=False,
            )
            if status == "Cancelled":
                try:
                    doc = frappe.get_doc("Stock Reservation Entry", name)
                    if doc.docstatus == 1:
                        doc.cancel()
                except Exception:
                    frappe.db.set_value(
                        "Stock Reservation Entry",
                        name,
                        {"status": "Cancelled", "docstatus": 2},
                        update_modified=False,
                    )
            created.append(name)

    return created


def _seed_transfer_config(warehouses: dict[str, str]) -> None:
    import frappe

    frappe.get_doc(
        {
            "doctype": "SN Stock Transfer Config",
            "config_key": "STC-CAIRO-HUB",
            "wizard_title": "Configure Stock Transfer",
            "step": "2",
            "tpg_name": "Cairo Hub Spoke Group",
            "routing_rule_summary": (
                "Prefer hub–spoke warehouse pairs for inter-DC transfers; "
                "direct pair for same-metro overflow."
            ),
            "scenario_key": "phase2",
            "transfer_rules": [
                {
                    "source_warehouse": warehouses["Cairo Hub"],
                    "target_warehouse": warehouses["Alexandria DC"],
                    "priority": 10,
                },
                {
                    "source_warehouse": warehouses["Cairo Hub"],
                    "target_warehouse": warehouses["Giza Fulfillment"],
                    "priority": 20,
                },
                {
                    "source_warehouse": warehouses["Alexandria DC"],
                    "target_warehouse": warehouses["Port Said Hub"],
                    "priority": 30,
                },
            ],
        }
    ).insert(ignore_permissions=True)


def _seed_order_fulfillment(warehouses: dict[str, str], scenario: str) -> None:
    import frappe

    hide = 1 if scenario in ("phase2", "shn-1012", "missing_channel_summary") else 0
    frappe.get_doc(
        {
            "doctype": "SN Order Fulfillment",
            "order_key": "OF-87043",
            "sales_order": "SO-DEMO-87043",
            "customer_name": "Alexandria Retail",
            "scenario_key": scenario,
            "hide_header_summary": hide,
            "fulfillment_lines": [
                {
                    "line_id": "L1",
                    "item_code": "SKU-NOVA-1001",
                    "qty": 2,
                    "line_status": "Fulfilled",
                    "warehouse": warehouses["Alexandria DC"],
                },
                {
                    "line_id": "L2",
                    "item_code": "SKU-NOVA-1002",
                    "qty": 1,
                    "line_status": "Failed",
                    "warehouse": warehouses["Alexandria DC"],
                },
                {
                    "line_id": "L3",
                    "item_code": "SKU-NOVA-1003",
                    "qty": 4,
                    "line_status": "Unknown",
                    "warehouse": warehouses["Cairo Hub"],
                },
            ],
        }
    ).insert(ignore_permissions=True)


def _seed_cancelling_item(warehouses: dict[str, str]) -> None:
    import frappe

    # Custom fields ensured in setup.after_migrate
    if not frappe.db.exists("Custom Field", {"dt": "Item", "fieldname": "custom_lifecycle_status"}):
        return
    frappe.db.set_value(
        "Item",
        "SKU-EQ-87042",
        {
            "item_name": "Cairo-SKU-Pack-07",
            "custom_lifecycle_status": "CANCELLING",
            "custom_banner_mode": "defect",
            "custom_batch_or_serial": "BT-CA-00412",
            "custom_model": "SN-ToteCart Pro",
            "custom_warehouse_ref": "WHREF-CAI-87042",
            "custom_stock_status": "IN_STOCK",
        },
        update_modified=False,
    )


if __name__ == "__main__":
    run("phase2")
