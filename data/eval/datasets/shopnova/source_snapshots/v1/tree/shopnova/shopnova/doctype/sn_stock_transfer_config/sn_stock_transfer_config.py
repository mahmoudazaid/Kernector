import frappe
from frappe.model.document import Document


class SNStockTransferConfig(Document):
    def validate(self):
        seen = set()
        for row in self.transfer_rules or []:
            if not row.source_warehouse or not row.target_warehouse:
                frappe.throw("Source and target warehouses are required on each rule.")
            if not frappe.db.exists("Warehouse", row.source_warehouse):
                frappe.throw(f"Unknown source warehouse: {row.source_warehouse}")
            if not frappe.db.exists("Warehouse", row.target_warehouse):
                frappe.throw(f"Unknown target warehouse: {row.target_warehouse}")
            key = (row.source_warehouse, row.target_warehouse)
            if key in seen:
                frappe.throw(
                    f"Duplicate warehouse pair: {row.source_warehouse} → {row.target_warehouse}"
                )
            seen.add(key)
