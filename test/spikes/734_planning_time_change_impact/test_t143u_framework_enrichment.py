"""Evaluation-only framework enrichment regressions for #733 t143u."""

from __future__ import annotations

from pathlib import Path

import pytest

from poc.graphify_framework_enrichment import (
    build_framework_index,
    coverage_ratio,
    required_shopnova_relationships,
)

SHOPNOVA = Path("/Users/oie/development/shopnova-erp/apps/shopnova")
ERPNEXT = Path(
    "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/erpnext"
)
FRAPPE = Path(
    "/Users/oie/development/shopnova-erp/frappe_docker/development/frappe-bench/apps/frappe"
)


@pytest.mark.skipif(
    not (SHOPNOVA.is_dir() and ERPNEXT.is_dir() and FRAPPE.is_dir()),
    reason="authorized local ShopNova/ERPNext/Frappe source trees are required",
)
def test_framework_enrichment_recovers_required_shopnova_relationships() -> None:
    index = build_framework_index(
        {"shopnova": SHOPNOVA, "erpnext": ERPNEXT, "frappe": FRAPPE}
    )
    required = required_shopnova_relationships(index)
    assert index["official_native_graphify"] is False
    assert index["production_graphify_implemented"] is False
    assert all(required.values())
    assert coverage_ratio(required) == 1.0
    for edge in index["edges"]:
        assert edge.get("provenance")
        assert edge.get("confidence") in {"confirmed", "uncertain"}
        assert "/Users/" not in str(edge.get("source_file") or "")
        assert "/Users/" not in str(edge.get("target_file") or "")
