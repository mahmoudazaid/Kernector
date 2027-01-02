"""Install-time ShopNova workspace, roles, and custom fields."""

from __future__ import annotations


def after_install() -> None:
    _ensure_roles()
    _ensure_item_custom_fields()
    _ensure_workspace()
    _drop_superseded_doctypes()


def after_migrate() -> None:
    _ensure_roles()
    _ensure_item_custom_fields()
    _ensure_workspace()
    _drop_superseded_doctypes()


def _ensure_roles() -> None:
    import frappe

    for role in ("ShopNova Admin", "Inventory Viewer", "Fulfillment Ops Admin"):
        if not frappe.db.exists("Role", role):
            doc = frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1})
            doc.insert(ignore_permissions=True)
    frappe.db.commit()


def _ensure_item_custom_fields() -> None:
    import frappe

    fields = [
        {
            "fieldname": "custom_lifecycle_status",
            "label": "Lifecycle Status",
            "fieldtype": "Select",
            "options": "\nIN_STOCK\nCANCELLING\nCANCELLED\nRESERVED",
            "insert_after": "disabled",
        },
        {
            "fieldname": "custom_banner_mode",
            "label": "Banner Mode",
            "fieldtype": "Select",
            "options": "defect\ncorrect",
            "default": "defect",
            "hidden": 1,
            "insert_after": "custom_lifecycle_status",
        },
        {
            "fieldname": "custom_stock_status",
            "label": "Stock Status",
            "fieldtype": "Data",
            "insert_after": "custom_banner_mode",
        },
        {
            "fieldname": "custom_batch_or_serial",
            "label": "Batch / Serial",
            "fieldtype": "Data",
            "insert_after": "custom_stock_status",
        },
        {
            "fieldname": "custom_model",
            "label": "Model",
            "fieldtype": "Data",
            "insert_after": "custom_batch_or_serial",
        },
        {
            "fieldname": "custom_warehouse_ref",
            "label": "Warehouse Ref",
            "fieldtype": "Data",
            "insert_after": "custom_model",
        },
    ]
    for spec in fields:
        existing = frappe.db.exists("Custom Field", {"dt": "Item", "fieldname": spec["fieldname"]})
        if existing:
            # Keep fixture fields in sync (e.g. hide Banner Mode from UI).
            cf = frappe.get_doc("Custom Field", existing)
            for key in ("hidden", "label", "options", "default", "insert_after"):
                if key in spec and cf.get(key) != spec[key]:
                    cf.set(key, spec[key])
            cf.save(ignore_permissions=True)
            continue
        frappe.get_doc(
            {
                "doctype": "Custom Field",
                "dt": "Item",
                **spec,
            }
        ).insert(ignore_permissions=True)
    frappe.db.commit()


def _ensure_workspace() -> None:
    import frappe

    name = "ShopNova Ops"
    links = [
        {"label": "Inventory", "type": "Card Break"},
        {
            "label": "Stock Reservation Entry",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "Stock Reservation Entry",
            "onboard": 1,
        },
        {
            "label": "Item",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "Item",
        },
        {
            "label": "Warehouse",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "Warehouse",
        },
        {"label": "Operations", "type": "Card Break"},
        {
            "label": "Ops Dashboard",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Ops Dashboard",
            "onboard": 1,
        },
        {
            "label": "Stock Item Ops",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Stock Item Ops",
        },
        {
            "label": "Channel Metrics",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Channel Metric",
        },
        {"label": "Fulfillment", "type": "Card Break"},
        {
            "label": "Order Fulfillment",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Order Fulfillment",
            "onboard": 1,
        },
        {
            "label": "KPI Policies",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN KPI Policy",
        },
        {
            "label": "Stock Transfer Config",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Stock Transfer Config",
        },
        {
            "label": "Warehouse Transfer Links",
            "type": "Link",
            "link_type": "DocType",
            "link_to": "SN Warehouse Transfer Link",
        },
    ]
    if frappe.db.exists("Workspace", name):
        ws = frappe.get_doc("Workspace", name)
        ws.links = []
        for link in links:
            ws.append("links", link)
        ws.save(ignore_permissions=True)
        frappe.db.commit()
        return

    ws = frappe.get_doc(
        {
            "doctype": "Workspace",
            "label": name,
            "title": name,
            "public": 1,
            "is_hidden": 0,
            "module": "ShopNova",
            "content": (
                '[{"id":"hdr","type":"header","data":{"text":'
                '"<span class=\\"h4\\">ShopNova Fulfillment Operations</span>",'
                '"col":12}}]'
            ),
            "links": links,
        }
    )
    ws.insert(ignore_permissions=True)
    frappe.db.commit()


def _drop_superseded_doctypes() -> None:
    """Remove superseded custom DocTypes after native/thin replacements exist."""
    import frappe

    superseded = [
        "SN Inventory Reservation",
        "SN Fulfillment Equipment",
        "SN Equipment Channel",
        "SN Equipment Config Wizard",
    ]
    for dt in superseded:
        if not frappe.db.exists("DocType", dt):
            continue
        for name in frappe.get_all(dt, pluck="name"):
            frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
        try:
            frappe.delete_doc("DocType", dt, force=True)
        except Exception:
            frappe.log_error(title=f"shopnova drop {dt}")
    frappe.db.commit()
