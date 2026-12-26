"""Improved integrated Graphify retrieval contracts for #733 t143u."""

from __future__ import annotations

from poc.graphify_cli import GraphifyHit, GraphifyRetrieval
from poc.improved_integrated_retrieval import improve_retrieval


def test_improved_retrieval_drops_unrelated_hits_and_caps_files() -> None:
    hits = [
        GraphifyHit(
            label="Stock Reservation Entry list",
            source_file="shopnova/public/js/sre_list.js",
            location="L5",
            graph_path="shopnova/graph.json",
            command="query",
            repo_id="shopnova",
            origin="query",
            relation="doctype_list_js",
            is_seed=True,
        ),
        GraphifyHit(
            label="Sales Invoice",
            source_file="erpnext/accounts/doctype/sales_invoice/sales_invoice.py",
            location="L1",
            graph_path="erpnext/graph.json",
            command="query",
            repo_id="erpnext",
            origin="community",
            relation="references",
            is_seed=False,
        ),
    ]
    retrieval = GraphifyRetrieval(
        query="Stock Reservation Entry",
        hits=tuple(hits),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    improved = improve_retrieval(
        retrieval,
        query="Stock Reservation Entry list",
        file_budget=1,
    )
    files = {hit.source_file for hit in improved.hits}
    assert "shopnova/public/js/sre_list.js" in files
    assert len(files) <= 1


def test_lexical_retrieval_prefers_path_matches(tmp_path) -> None:
    from poc.improved_integrated_retrieval import retrieve_lexical_files

    shopnova = tmp_path / "shopnova"
    (shopnova / "shopnova" / "public" / "js").mkdir(parents=True)
    (shopnova / "shopnova" / "hooks.py").write_text(
        'doctype_list_js = {"Stock Reservation Entry": "public/js/sre_list.js"}\n',
        encoding="utf-8",
    )
    (shopnova / "shopnova" / "public" / "js" / "sre_list.js").write_text(
        'frappe.listview_settings["Stock Reservation Entry"] = {};\n',
        encoding="utf-8",
    )
    (shopnova / "unrelated.json").write_text('{"title": "invoice list"}\n', encoding="utf-8")
    ranked = retrieve_lexical_files(
        query="Stock Reservation Entry list counters",
        roots={"shopnova": shopnova},
        file_budget=4,
    )
    assert ranked
    assert ranked[0].endswith("sre_list.js") or ranked[0].endswith("hooks.py")
    assert "unrelated.json" not in ranked


def test_lexical_retrieval_matches_snake_case_paths(tmp_path) -> None:
    from poc.improved_integrated_retrieval import retrieve_lexical_files

    shopnova = tmp_path / "shopnova"
    js_dir = shopnova / "shopnova" / "public" / "js"
    js_dir.mkdir(parents=True)
    (js_dir / "ops_dashboard.js").write_text(
        'frappe.ui.form.on("SN Ops Dashboard", { refresh() {} });\n',
        encoding="utf-8",
    )
    (js_dir / "unrelated.js").write_text("function ping() {}\n", encoding="utf-8")
    ranked = retrieve_lexical_files(
        query="Dashboard UI/UX",
        roots={"shopnova": shopnova},
        file_budget=4,
    )
    assert ranked
    assert ranked[0].endswith("ops_dashboard.js")
    assert not any(item.endswith("unrelated.js") for item in ranked)


def test_lexical_retrieval_keeps_shopnova_files_under_multi_repo_budget(
    tmp_path,
) -> None:
    from poc.improved_integrated_retrieval import retrieve_lexical_files

    shopnova = tmp_path / "shopnova"
    erpnext = tmp_path / "erpnext"
    js_dir = shopnova / "shopnova" / "public" / "js"
    doctype_dir = shopnova / "shopnova" / "doctype" / "sn_ops_dashboard"
    js_dir.mkdir(parents=True)
    doctype_dir.mkdir(parents=True)
    (js_dir / "ops_dashboard.js").write_text(
        'frappe.ui.form.on("SN Ops Dashboard", { refresh() {} });\n',
        encoding="utf-8",
    )
    (doctype_dir / "sn_ops_dashboard.py").write_text(
        "class SNOpsDashboard:\n    pass\n",
        encoding="utf-8",
    )
    for index in range(12):
        folder = erpnext / "erpnext" / "accounts" / "doctype" / f"dash_{index}"
        folder.mkdir(parents=True)
        (folder / f"dash_{index}_dashboard.py").write_text(
            "dashboard = True\n",
            encoding="utf-8",
        )
    ranked = retrieve_lexical_files(
        query="Dashboard UI/UX",
        roots={"shopnova": shopnova, "erpnext": erpnext},
        file_budget=6,
    )
    assert "shopnova/public/js/ops_dashboard.js" in ranked
    assert "shopnova/shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.py" in ranked


def test_lexical_retrieval_prefers_implementation_files_over_json(tmp_path) -> None:
    from poc.improved_integrated_retrieval import retrieve_lexical_files

    root = tmp_path / "shopnova"
    js_dir = root / "shopnova" / "public" / "js"
    doctype_dir = root / "shopnova" / "doctype" / "sn_stock_item_ops"
    js_dir.mkdir(parents=True)
    doctype_dir.mkdir(parents=True)
    (js_dir / "stock_item_ops.js").write_text(
        'frappe.ui.form.on("SN Stock Item Ops", { refresh() {} });\n',
        encoding="utf-8",
    )
    (doctype_dir / "sn_stock_item_ops.py").write_text(
        "class SNStockItemOps:\n    pass\n",
        encoding="utf-8",
    )
    (doctype_dir / "sn_stock_item_ops.json").write_text(
        '{"name": "SN Stock Item Ops", "module": "ShopNova"}\n',
        encoding="utf-8",
    )
    ranked = retrieve_lexical_files(
        query="View partner warehouses on stock item",
        roots={"shopnova": root},
        file_budget=2,
    )
    assert "shopnova/public/js/stock_item_ops.js" in ranked
    assert "shopnova/shopnova/doctype/sn_stock_item_ops/sn_stock_item_ops.py" in ranked
    assert not any(item.endswith(".json") for item in ranked)
