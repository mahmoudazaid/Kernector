#!/usr/bin/env python3
"""Seed Phase-2 ShopNova synthetic data. Run via: bench --site <site> execute shopnova.scripts.seed_phase2.run"""

from __future__ import annotations


def run(scenario: str = "baseline") -> dict:
    import frappe
    from frappe.utils import now_datetime, add_to_date

    _clear_shopnova_docs()
    _seed_warehouses_items()
    _seed_reservations(scenario)
    _seed_equipment(scenario)
    _seed_wizard()
    frappe.db.commit()
    return {"ok": True, "scenario": scenario}


def _clear_shopnova_docs() -> None:
    import frappe

    for dt in (
        "SN Inventory Reservation",
        "SN Fulfillment Equipment",
        "SN Equipment Config Wizard",
    ):
        for name in frappe.get_all(dt, pluck="name"):
            frappe.delete_doc(dt, name, force=True, ignore_permissions=True)


def _seed_warehouses_items() -> None:
    import frappe

    company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
        "Company", {}, "name"
    )
    warehouses = [
        "Cairo Hub",
        "Alexandria DC",
        "Giza Fulfillment",
        "Port Said Hub",
    ]
    for wh in warehouses:
        if frappe.db.exists("Warehouse", {"warehouse_name": wh, "company": company}):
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

    item_group = "Products"
    if not frappe.db.exists("Item Group", item_group):
        item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
    stock_uom = "Nos"
    if not frappe.db.exists("UOM", stock_uom):
        stock_uom = frappe.db.get_value("UOM", {}, "name") or "Unit"
    items = [
        ("SKU-NOVA-1001", "Nova Softshell Jacket"),
        ("SKU-NOVA-1002", "ShopNova Daypack 22L"),
        ("SKU-NOVA-1003", "Cairo Hub Tote"),
        ("SKU-NOVA-1004", "SortMax Replacement Belt"),
        ("SKU-NOVA-1005", "Inbound Scan Sleeve"),
    ]
    for code, name in items:
        if not frappe.db.exists("Item", code):
            try:
                frappe.get_doc(
                    {
                        "doctype": "Item",
                        "item_code": code,
                        "item_name": name,
                        "item_group": item_group,
                        "stock_uom": stock_uom,
                        "is_stock_item": 1,
                    }
                ).insert(ignore_permissions=True)
            except Exception:
                frappe.log_error(title=f"shopnova seed item {code}")


def _seed_reservations(scenario: str) -> None:
    import frappe
    from frappe.utils import now_datetime, add_to_date

    now = now_datetime()
    rows = [
        ("RSV-10001", "Expired", "Nova Softshell Jacket", "SKU-NOVA-1001", "Cairo Hub", 12, add_to_date(now, days=-2)),
        ("RSV-10002", "Expired", "ShopNova Daypack 22L", "SKU-NOVA-1002", "Alexandria DC", 4, add_to_date(now, days=-1)),
        ("RSV-10003", "Active", "Cairo Hub Tote", "SKU-NOVA-1003", "Giza Fulfillment", 20, now),
        ("RSV-10004", "Active", "SortMax Replacement Belt", "SKU-NOVA-1004", "Cairo Hub", 2, now),
        ("RSV-10005", "Active", "Inbound Scan Sleeve", "SKU-NOVA-1005", "Port Said Hub", 8, now),
        ("RSV-10006", "Expired", "Nova Softshell Jacket", "SKU-NOVA-1001", "Alexandria DC", 1, add_to_date(now, days=-5)),
        ("RSV-10007", "Active", "ShopNova Daypack 22L", "SKU-NOVA-1002", "Cairo Hub", 6, now),
        ("RSV-10008", "Expired", "Cairo Hub Tote", "SKU-NOVA-1003", "Port Said Hub", 3, add_to_date(now, days=-3)),
        ("RSV-10009", "Active", "Inbound Scan Sleeve", "SKU-NOVA-1005", "Giza Fulfillment", 15, now),
        ("RSV-10010", "Expired", "SortMax Replacement Belt", "SKU-NOVA-1004", "Cairo Hub", 1, add_to_date(now, days=-7)),
        ("RSV-10011", "Active", "Nova Softshell Jacket", "SKU-NOVA-1001", "Giza Fulfillment", 9, now),
    ]
    # SHN-533 defect row: missing product name
    blank_name = "" if scenario in ("shn-533", "defect_blank_product", "phase2") else "Nova Softshell Jacket"
    rows.append(
        ("RSV-10533", "Active", blank_name, "SKU-NOVA-1001", "Cairo Hub", 5, now)
    )

    for rid, status, pname, pid, wh, qty, ts in rows:
        frappe.get_doc(
            {
                "doctype": "SN Inventory Reservation",
                "reservation_id": rid,
                "reservation_status": status,
                "product_name": pname,
                "product_id": pid,
                "warehouse": wh,
                "reserved_quantity": qty,
                "last_updated": ts,
                "scenario_key": scenario,
            }
        ).insert(ignore_permissions=True)


def _seed_equipment(scenario: str) -> None:
    import frappe

    # SHN-662 fixture: REMOVING + defective banner (summary may still render)
    channels_removing = [
        {"channel_id": "CH-IN-01", "status": "Up", "rated_capacity": "1200 u/h", "throughput_live": "980 u/h", "error_rate": 0.4},
        {"channel_id": "CH-OUT-01", "status": "Down", "rated_capacity": "1200 u/h", "throughput_live": "0 u/h", "error_rate": 0.0},
        {"channel_id": "CH-SORT-A", "status": "Up", "rated_capacity": "800 u/h", "throughput_live": "640 u/h", "error_rate": 1.1},
        {"channel_id": "CH-SORT-B", "status": "Unknown", "rated_capacity": "800 u/h", "throughput_live": "—", "error_rate": 0.0},
    ]
    banner_mode = "defect_removing" if scenario in ("shn-662", "phase2", "defect_removing") else "correct"
    frappe.get_doc(
        {
            "doctype": "SN Fulfillment Equipment",
            "equipment_key": "EQH-87042",
            "equipment_name": "Cairo-Sort-07",
            "status": "ONLINE",
            "config_status": "REMOVING",
            "serial_number": "EQ-CA-00412",
            "model": "SN-SortMax 400",
            "control_endpoint": "CEP-CAI-87042",
            "scenario_key": scenario,
            "hide_channel_summary": 0,
            "banner_mode": banner_mode,
            "channels": channels_removing,
        }
    ).insert(ignore_permissions=True)

    # SHN-1012 fixture: DEPLOYED + missing channel summary (Unknown mix)
    hide_summary = 1 if scenario in ("shn-1012", "missing_channel_summary", "phase2") else 0
    frappe.get_doc(
        {
            "doctype": "SN Fulfillment Equipment",
            "equipment_key": "EQH-87043",
            "equipment_name": "Alexandria-Sort-02",
            "status": "ONLINE",
            "config_status": "DEPLOYED",
            "serial_number": "EQ-AL-00418",
            "model": "SN-SortMax 400",
            "control_endpoint": "CEP-ALX-87043",
            "scenario_key": scenario,
            "hide_channel_summary": hide_summary,
            "banner_mode": "correct",
            "channels": [
                {"channel_id": "CH-IN-01", "status": "Up", "rated_capacity": "1000 u/h", "throughput_live": "900 u/h", "error_rate": 0.2},
                {"channel_id": "CH-OUT-01", "status": "Down", "rated_capacity": "1000 u/h", "throughput_live": "0 u/h", "error_rate": 0.0},
                {"channel_id": "CH-SORT-A", "status": "Unknown", "rated_capacity": "800 u/h", "throughput_live": "—", "error_rate": 0.0},
            ],
        }
    ).insert(ignore_permissions=True)


def _seed_wizard() -> None:
    import frappe

    frappe.get_doc(
        {
            "doctype": "SN Equipment Config Wizard",
            "wizard_title": "Configure Equipment",
            "step": "2",
            "equipment_name": "Cairo-Sort-07",
            "tpg_name": "Cairo Hub Spoke Group",
            "channel_id": "CH-HS-01",
            "integration_name": "cairo-hub-spoke",
            "connection_name": "hs-primary",
            "local_endpoint_id": "CEP-CAI-87042",
            "remote_endpoint_id": "CEP-ALX-87043",
            "local_location_scope": "Cairo Hub",
            "remote_location_scope": "Alexandria DC",
            "credential_name": "hs-cairo-cred",
            "remote_partner_id": "PTR-ALX-01",
            "credential_secret": "••••••••",
            "local_partner_id": "PTR-CAI-01",
            "transfer_policy_profile": "hub-spoke-standard",
            "transfer_marker": "HS-MARK",
            "direct_integration_name": "cairo-direct",
            "routing_rule_summary": "Prefer hub–spoke for inter-DC; direct for same-metro overflow.",
        }
    ).insert(ignore_permissions=True)


if __name__ == "__main__":
    run("phase2")
