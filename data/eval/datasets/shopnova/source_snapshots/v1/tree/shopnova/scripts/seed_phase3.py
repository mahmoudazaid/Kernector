"""Seed ShopNova Phase-3 fixtures for remaining attachment screenshots."""

from __future__ import annotations

import json

import frappe


# Logical warehouse labels → ERPNext warehouse_name (company abbr appended by autoname).
WAREHOUSES = [
    ("Cairo Hub", "Cairo"),
    ("Alexandria DC", "Alexandria"),
    ("Giza Fulfillment", "Giza"),
    ("Port Said Hub", "Port Said"),
]


def run() -> dict:
    frappe.connect()
    ensure_warehouses()
    ensure_items()
    ensure_kpi_policies()
    ensure_transfer_links()
    ensure_channels()
    ensure_dashboards()
    ensure_stock_item_ops()
    ensure_fulfillment_variants()
    ensure_transfer_configs()
    frappe.db.commit()
    return {"ok": True, "phase": 3}


def ensure_warehouses() -> None:
    company = frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value(
        "Company", {}, "name"
    )
    for wh_name, city in WAREHOUSES:
        existing = frappe.db.get_value("Warehouse", {"warehouse_name": wh_name, "company": company}, "name")
        if existing:
            continue
        # Also match without company filter (phase2 may have created already).
        if frappe.db.get_value("Warehouse", {"warehouse_name": wh_name}, "name"):
            continue
        frappe.get_doc(
            {
                "doctype": "Warehouse",
                "warehouse_name": wh_name,
                "company": company,
                "city": city,
            }
        ).insert(ignore_permissions=True)


def _wh(name: str) -> str:
    """Resolve a warehouse name; accept logical labels or full docnames."""
    if frappe.db.exists("Warehouse", name):
        return name
    logical = name.replace(" - ShopNova", "").replace(" - SN", "")
    found = frappe.db.get_value("Warehouse", {"warehouse_name": logical}, "name")
    if found:
        return found
    # Fuzzy: warehouse_name contained in logical
    for wh_name, _ in WAREHOUSES:
        if wh_name.lower() in logical.lower() or logical.lower() in wh_name.lower():
            hit = frappe.db.get_value("Warehouse", {"warehouse_name": wh_name}, "name")
            if hit:
                return hit
    return name


def ensure_items() -> None:
    specs = [
        ("SKU-NOVA-ALPHA", "Nova Alpha Router", "IN_STOCK"),
        ("SKU-NOVA-BETA", "Nova Beta Switch", "IN_STOCK"),
        ("SKU-NOVA-BLANK", "", "IN_STOCK"),  # blank name fixture retained
        ("SKU-EQ-87042", "Nova Edge Appliance", "CANCELLING"),
        # Item custom_lifecycle_status options: "", IN_STOCK, CANCELLING, CANCELLED, RESERVED
        # Ops fixtures may still display FAILED as a simulated UI defect on SN Stock Item Ops.
        ("SKU-NOVA-GAMMA", "Nova Gamma AP", "CANCELLED"),
        ("SKU-NOVA-DELTA", "Nova Delta Gateway", "IN_STOCK"),
    ]
    for code, iname, life in specs:
        if not frappe.db.exists("Item", code):
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": code,
                    "item_name": iname or code,
                    "item_group": "Products",
                    "stock_uom": "Nos",
                    "is_stock_item": 1,
                    "custom_lifecycle_status": life,
                    "custom_banner_mode": "defect" if code == "SKU-EQ-87042" else "correct",
                    "custom_stock_status": "Available" if life == "IN_STOCK" else life,
                    "custom_warehouse_ref": _wh("Cairo Hub - ShopNova"),
                }
            ).insert(ignore_permissions=True)
        else:
            frappe.db.set_value(
                "Item",
                code,
                {
                    "item_name": iname if code != "SKU-NOVA-BLANK" else "",
                    "custom_lifecycle_status": life,
                    "custom_banner_mode": "defect" if code == "SKU-EQ-87042" else "correct",
                },
            )


def ensure_kpi_policies() -> None:
    rows = [
        ("POL-FILL-RATE-P1", "Active", "Order Fill Rate", 98.0, "P1", "Cairo Hub - ShopNova"),
        ("POL-RES-LATENCY", "Active", "Reservation Latency", 120.0, "P2", "Alexandria DC - ShopNova"),
        ("POL-TRANSFER-SLA", "Draft", "Transfer SLA", 4.0, "P1", "Giza Fulfillment - ShopNova"),
        ("POL-STOCKOUT", "Inactive", "Stockout Risk", 5.0, "P3", "Port Said Hub - ShopNova"),
    ]
    for name, status, metric, thr, band, wh in rows:
        payload = {
            "doctype": "SN KPI Policy",
            "policy_name": name,
            "status": status,
            "metric": metric,
            "threshold": thr,
            "priority_band": band,
            "warehouse": _wh(wh),
            "notes": f"ShopNova fulfillment policy for {metric}",
            "scenario_key": "phase3",
        }
        if frappe.db.exists("SN KPI Policy", name):
            doc = frappe.get_doc("SN KPI Policy", name)
            doc.update(payload)
            doc.save(ignore_permissions=True)
        else:
            frappe.get_doc(payload).insert(ignore_permissions=True)


def ensure_transfer_links() -> None:
    rows = [
        ("WTL-CAIRO-ALEX", "Cairo Hub - ShopNova", "Alexandria DC - ShopNova", "Up", 1, 42, 128, "SKU-NOVA-ALPHA"),
        ("WTL-CAIRO-GIZA", "Cairo Hub - ShopNova", "Giza Fulfillment - ShopNova", "Up", 1, 35, 96, "SKU-NOVA-BETA"),
        ("WTL-ALEX-PORT", "Alexandria DC - ShopNova", "Port Said Hub - ShopNova", "Degraded", 1, 90, 22, "SKU-NOVA-DELTA"),
        ("WTL-GIZA-CAIRO", "Giza Fulfillment - ShopNova", "Cairo Hub - ShopNova", "Down", 0, 0, 0, "SKU-NOVA-GAMMA"),
    ]
    for key, src, dst, status, auth, mins, tp, item in rows:
        payload = {
            "doctype": "SN Warehouse Transfer Link",
            "link_name": key,
            "source_warehouse": _wh(src),
            "destination_warehouse": _wh(dst),
            "link_status": status,
            "authorized": auth,
            "avg_transfer_minutes": mins,
            "throughput_24h": tp,
            "stock_item": item,
            "scenario_key": "phase3",
        }
        if frappe.db.exists("SN Warehouse Transfer Link", key):
            doc = frappe.get_doc("SN Warehouse Transfer Link", key)
            doc.update(payload)
            doc.save(ignore_permissions=True)
        else:
            frappe.get_doc(payload).insert(ignore_permissions=True)


def ensure_channels() -> None:
    rows = [
        ("CH-WEB", "Web Storefront", "Healthy", 420.0, 97.5, 0.4),
        ("CH-MARKETPLACE", "Marketplace Sync", "Degraded", 180.0, 91.0, 3.2),
        ("CH-POS", "POS / Retail", "Healthy", 95.0, 99.1, 0.1),
        ("CH-API", "Inventory Monitor API", "Failed", 0.0, 0.0, 100.0),
    ]
    for key, name, status, oph, fill, err in rows:
        payload = {
            "doctype": "SN Channel Metric",
            "channel_key": key,
            "channel_name": name,
            "status": status,
            "orders_per_hour": oph,
            "fill_rate_pct": fill,
            "error_rate_pct": err,
            "warehouse": _wh("Cairo Hub - ShopNova"),
            "scenario_key": "phase3",
        }
        if frappe.db.exists("SN Channel Metric", key):
            doc = frappe.get_doc("SN Channel Metric", key)
            doc.update(payload)
            doc.save(ignore_permissions=True)
        else:
            frappe.get_doc(payload).insert(ignore_permissions=True)


def ensure_dashboards() -> None:
    dashboards = [
        {
            "dashboard_name": "OPS-HEALTH-OK",
            "banner_mode": "ok",
            "banner_text": "All configured warehouses reporting healthy stock coverage.",
            "warehouse_summary": "Cairo Hub · Alexandria DC · Giza Fulfillment · Port Said Hub",
            "metrics": [
                {"metric_label": "Reservations Active", "metric_value": "8", "unit": "orders", "trend": "Flat"},
                {"metric_label": "Fill Rate", "metric_value": "97.5", "unit": "%", "trend": "Up"},
                {"metric_label": "Transfer Links Up", "metric_value": "3/4", "unit": "links", "trend": "Down"},
            ],
        },
        {
            "dashboard_name": "OPS-HEALTH-EMPTY",
            "banner_mode": "empty",
            "banner_text": "No warehouses configured",
            "warehouse_summary": "",
            "metrics": [],
        },
        {
            "dashboard_name": "OPS-HEALTH-DASH",
            "banner_mode": "dash",
            "banner_text": "—",
            "warehouse_summary": "Cairo Hub (seeded) — Overall Stock Health mismatch fixture",
            "metrics": [
                {"metric_label": "Overall Stock Health", "metric_value": "—", "unit": "", "trend": "Flat"},
                {"metric_label": "Stock Health (detail)", "metric_value": "Healthy", "unit": "", "trend": "Flat"},
            ],
        },
        {
            "dashboard_name": "OPS-METRICS-GLANCE",
            "banner_mode": "ok",
            "banner_text": "Key ShopNova metrics at a glance",
            "warehouse_summary": "Network-wide",
            "metrics": [
                {"metric_label": "Open Reservations", "metric_value": "8", "unit": "", "trend": "Flat"},
                {"metric_label": "Delivered (period)", "metric_value": "2", "unit": "", "trend": "Up"},
                {"metric_label": "Channel Throughput", "metric_value": "695", "unit": "ord/h", "trend": "Up"},
                {"metric_label": "KPI Policies Active", "metric_value": "2", "unit": "", "trend": "Flat"},
            ],
        },
    ]
    for spec in dashboards:
        name = spec["dashboard_name"]
        if frappe.db.exists("SN Ops Dashboard", name):
            frappe.delete_doc("SN Ops Dashboard", name, force=True, ignore_permissions=True)
        doc = frappe.get_doc({"doctype": "SN Ops Dashboard", "scenario_key": "phase3", **spec})
        doc.insert(ignore_permissions=True)


def ensure_stock_item_ops() -> None:
    partners = [
        {"partner_warehouse": _wh("Alexandria DC - ShopNova"), "direction": "Outbound", "authorized": 1, "sla_hours": 4},
        {"partner_warehouse": _wh("Giza Fulfillment - ShopNova"), "direction": "Bidirectional", "authorized": 1, "sla_hours": 6},
    ]
    util = [
        {"period": "Cairo Hub", "inbound_qty": 120, "outbound_qty": 95, "utilization_pct": 78, "priority_queue": "P1"},
        {"period": "Alexandria DC", "inbound_qty": 80, "outbound_qty": 70, "utilization_pct": 64, "priority_queue": "P2"},
    ]
    tp = [
        {"period": "2026-W44", "inbound_qty": 400, "outbound_qty": 380, "utilization_pct": 0, "priority_queue": "P1"},
        {"period": "2026-W45", "inbound_qty": 420, "outbound_qty": 410, "utilization_pct": 0, "priority_queue": "P1"},
        {"period": "2026-W46", "inbound_qty": 390, "outbound_qty": 405, "utilization_pct": 0, "priority_queue": "P2"},
    ]
    share = json.dumps(
        [
            {"label": "Web Storefront", "pct": 48, "orders": 960},
            {"label": "Marketplace", "pct": 32, "orders": 640},
            {"label": "POS / Retail", "pct": 20, "orders": 400},
        ]
    )
    specs = [
        {
            "ops_key": "SIO-ALPHA-FULL",
            "item": "SKU-NOVA-ALPHA",
            "page_title": "SKU-NOVA-ALPHA — Nova Alpha Router",
            "lifecycle_status": "IN_STOCK",
            "stock_health": "Healthy",
            "on_hand_qty": 240,
            "warehouse_ref": _wh("Cairo Hub - ShopNova"),
            "show_warehouse_util": 1,
            "routing_summary": "Primary route Cairo Hub → Alexandria DC (authorized). Secondary Cairo Hub ↔ Giza.",
            "transfer_rules_text": "1. Cairo Hub → Alexandria DC (max 50/day)\n2. Cairo Hub ↔ Giza Fulfillment (SLA 6h)",
            "volume_share_json": share,
            "partners": partners,
            "utilization_lines": util,
            "throughput_lines": tp,
        },
        {
            "ops_key": "SIO-UTIL-MISSING",
            "item": "SKU-NOVA-BETA",
            "page_title": "SKU-NOVA-BETA — Nova Beta Switch",
            "lifecycle_status": "IN_STOCK",
            "stock_health": "Healthy",
            "on_hand_qty": 88,
            "warehouse_ref": _wh("Alexandria DC - ShopNova"),
            "show_warehouse_util": 0,
            "routing_summary": "Authorized partners configured; utilization panel empty (defect fixture).",
            "utilization_lines": [],
            "throughput_lines": tp[:1],
            "partners": partners[:1],
            "volume_share_json": share,
        },
        {
            "ops_key": "SIO-NOT-FOUND",
            "item": "SKU-NOVA-DELTA",
            "page_title": "Stock Item not found",
            "lifecycle_status": "IN_STOCK",
            "stock_health": "Unknown",
            "not_found": 1,
            "on_hand_qty": 0,
            "show_warehouse_util": 1,
        },
        {
            "ops_key": "SIO-HEALTH-MISSING",
            "item": "SKU-NOVA-GAMMA",
            "page_title": "SKU-NOVA-GAMMA — Nova Gamma AP",
            "lifecycle_status": "FAILED",
            "stock_health": "",  # missing dash
            "on_hand_qty": 12,
            "warehouse_ref": _wh("Port Said Hub - ShopNova"),
            "show_warehouse_util": 1,
            "utilization_lines": util[:1],
            "volume_share_json": share,
        },
        {
            "ops_key": "SIO-FAILED-TITLE",
            "item": "SKU-NOVA-GAMMA",
            "page_title": "undefined",  # SHN-681 defect: wrong page title when FAILED
            "lifecycle_status": "FAILED",
            "stock_health": "Failed",
            "on_hand_qty": 12,
            "warehouse_ref": _wh("Port Said Hub - ShopNova"),
            "show_warehouse_util": 1,
        },
        {
            "ops_key": "SIO-BROKEN-LINK",
            "item": "SKU-NOVA-ALPHA",
            "page_title": "SKU-NOVA-ALPHA configuration",
            "lifecycle_status": "IN_STOCK",
            "stock_health": "Healthy",
            "broken_link": "undefined/config/stock-item",
            "on_hand_qty": 240,
            "show_warehouse_util": 1,
        },
        {
            "ops_key": "SIO-ACTIVATE-STALE",
            "item": "SKU-EQ-87042",
            "page_title": "SKU-EQ-87042 — Save & Activate reported Activation",
            "lifecycle_status": "CANCELLING",
            "stock_health": "Cancelling",
            "on_hand_qty": 3,
            "warehouse_ref": _wh("Cairo Hub - ShopNova"),
            "routing_summary": "Activation reported success but item details still show prior CANCELLING state.",
            "show_warehouse_util": 1,
            "partners": partners[:1],
        },
    ]
    for spec in specs:
        key = spec["ops_key"]
        if frappe.db.exists("SN Stock Item Ops", key):
            frappe.delete_doc("SN Stock Item Ops", key, force=True, ignore_permissions=True)
        doc = frappe.get_doc({"doctype": "SN Stock Item Ops", "scenario_key": "phase3", **spec})
        doc.insert(ignore_permissions=True)


def ensure_fulfillment_variants() -> None:
    """Variants for SHN-1012/1013/1014 missing summary bugs + happy path SHN-901/559."""
    variants = [
        ("OF-87043", "SO-87043", "Cairo Retail", 1, [("L1", "SKU-NOVA-ALPHA", "Pending"), ("L2", "SKU-NOVA-BETA", "Pending")]),
        ("OF-87044", "SO-87044", "Alex Wholesale", 1, [("L1", "SKU-NOVA-ALPHA", "Unknown"), ("L2", "SKU-NOVA-DELTA", "Unknown")]),
        ("OF-87045", "SO-87045", "Giza Direct", 1, [("L1", "SKU-NOVA-BETA", "Fulfilled"), ("L2", "SKU-NOVA-ALPHA", "Pending"), ("L3", "SKU-NOVA-DELTA", "Pending")]),
        ("OF-901-OK", "SO-901", "Marketplace Co", 0, [("L1", "SKU-NOVA-ALPHA", "Fulfilled"), ("L2", "SKU-NOVA-BETA", "Fulfilled"), ("L3", "SKU-NOVA-DELTA", "Pending")]),
    ]
    for key, so, customer, hide, lines in variants:
        if frappe.db.exists("SN Order Fulfillment", key):
            frappe.delete_doc("SN Order Fulfillment", key, force=True, ignore_permissions=True)
        doc = frappe.get_doc(
            {
                "doctype": "SN Order Fulfillment",
                "order_key": key,
                "sales_order": so,
                "customer_name": customer,
                "hide_header_summary": hide,
                "scenario_key": "phase3",
                "fulfillment_lines": [
                    {
                        "line_id": lk,
                        "item_code": item,
                        "qty": 1,
                        "line_status": st,
                        "warehouse": _wh("Cairo Hub - ShopNova"),
                    }
                    for lk, item, st in lines
                ],
            }
        )
        doc.insert(ignore_permissions=True)


def ensure_transfer_configs() -> None:
    """Ensure step1/step3 transfer config fixtures exist alongside STC-CAIRO-HUB."""
    if not frappe.db.exists("SN Stock Transfer Config", "STC-CAIRO-HUB"):
        return
    src = frappe.get_doc("SN Stock Transfer Config", "STC-CAIRO-HUB")
    clones = [
        ("STC-ITEM-INFO", "1", "Configure Stock Transfer — Step 1: Stock Item Info"),
        ("STC-REVIEW-ACTIVATE", "3", "Configure Stock Transfer — Step 3: Review and Activate"),
    ]
    for key, step, title in clones:
        if frappe.db.exists("SN Stock Transfer Config", key):
            frappe.delete_doc("SN Stock Transfer Config", key, force=True, ignore_permissions=True)
        doc = frappe.copy_doc(src)
        doc.config_key = key
        doc.step = step
        doc.wizard_title = title
        doc.scenario_key = "phase3"
        doc.insert(ignore_permissions=True)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
