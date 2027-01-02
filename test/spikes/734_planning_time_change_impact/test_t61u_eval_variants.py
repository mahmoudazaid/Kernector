"""Evaluation-only Graphify and oasdiff variant contracts for #733 t61u."""

from __future__ import annotations

from pathlib import Path

from contracts.cases import ALLOWED_IMPACT_KINDS
from poc.code_dependency_evidence import (
    EVAL_CODE_DEPENDENCY_KIND,
    assert_not_jira_target,
    graphify_hit_to_code_dependency,
    production_kind_rejected,
)
from poc.deterministic_deps import index_source_roots, retrieve_deterministic
from poc.graphify_cli import GraphifyHit, GraphifyRetrieval
from poc.graphify_eval_variants import (
    GraphSet,
    recover_registered_files,
    should_expand_secondary,
)
from poc.oasdiff_eval_policy import classify_change_ids, classify_engine_findings
from poc.structural_openapi import compare_openapi, strip_docs


def test_code_dependency_is_not_a_production_impact_kind() -> None:
    assert EVAL_CODE_DEPENDENCY_KIND not in ALLOWED_IMPACT_KINDS
    assert production_kind_rejected(EVAL_CODE_DEPENDENCY_KIND) is True
    record = graphify_hit_to_code_dependency(
        repository="shopnova",
        revision="abc",
        file="shopnova/hooks.py",
        symbol="hooks.py",
        relationship="registers",
        location="L1",
        provenance="registration-recovery",
    )
    assert record.as_record()["kind"] == "code_dependency"
    assert record.as_record()["file"] == "shopnova/hooks.py"


def test_file_path_is_rejected_as_jira_target() -> None:
    try:
        assert_not_jira_target("shopnova/hooks.py")
    except ValueError:
        return
    raise AssertionError("file path must not be accepted as a Jira target")


def test_eval_compat_policy_does_not_use_engine_severity() -> None:
    param = classify_change_ids(["request-parameter-removed"])
    assert param["classification"] == "breaking"
    auth = classify_engine_findings(
        [
            {"id": "api-global-security-added", "level": 1},
            {"id": "api-security-component-added", "level": 1},
        ]
    )
    assert auth["classification"] == "breaking"
    docs = classify_change_ids([], docs_only=True)
    assert docs["classification"] == "non_breaking"
    path = classify_change_ids(["api-path-removed-with-deprecation", "api-schema-removed"])
    assert path["classification"] == "breaking"
    scheme_only = classify_change_ids(["api-security-component-added"])
    assert scheme_only["classification"] == "non_breaking"
    required = classify_change_ids(["new-required-request-parameter"])
    assert required["classification"] == "breaking"
    deprecated = classify_change_ids(["endpoint-deprecated"])
    assert deprecated["classification"] == "non_breaking"


def test_structural_comparison_detects_query_param_and_docs_only() -> None:
    baseline = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1", "description": "before"},
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"name": "q", "in": "query", "required": False}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    removed = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1", "description": "before"},
        "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
    }
    docs = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1", "description": "after"},
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"name": "q", "in": "query", "required": False}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    removed_result = compare_openapi(baseline, removed)
    assert "request-parameter-removed" in removed_result["change_ids"]
    docs_result = compare_openapi(baseline, docs)
    assert docs_result["docs_only"] is True
    assert strip_docs(baseline) == strip_docs(docs)


def test_deterministic_extractor_recovers_hooks_and_js(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    (root / "shopnova" / "public" / "js").mkdir(parents=True)
    (root / "shopnova" / "hooks.py").write_text(
        "doctype_list_js = {'Stock Reservation Entry': 'public/js/sre_list.js'}\n",
        encoding="utf-8",
    )
    (root / "shopnova" / "public" / "js" / "sre_list.js").write_text(
        "frappe.call('shopnova.api.get_coverage')\n",
        encoding="utf-8",
    )
    (root / "shopnova" / "api.py").write_text(
        "def get_coverage():\n    return []\n",
        encoding="utf-8",
    )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Reservation Entry coverage")
    files = set(result["unique_source_files"])
    assert "shopnova/public/js/sre_list.js" in files
    assert "shopnova/hooks.py" in files or "shopnova/api.py" in files


def test_project_first_expansion_is_selective_not_permanent(tmp_path: Path) -> None:
    shop_root = tmp_path / "shopnova_app"
    hooks = shop_root / "shopnova" / "hooks.py"
    hooks.parent.mkdir(parents=True)
    (shop_root / "shopnova" / "public" / "js").mkdir(parents=True)
    hooks.write_text(
        "doctype_list_js = {'Stock Reservation Entry': 'public/js/sre_list.js'}\n",
        encoding="utf-8",
    )
    js = shop_root / "shopnova" / "public" / "js" / "sre_list.js"
    js.write_text("frappe.ui.form.on('Stock Reservation Entry', {})\n", encoding="utf-8")
    graph = tmp_path / "graph.json"
    graph.write_text("{}", encoding="utf-8")
    (tmp_path / ".graphify_root").write_text(str(shop_root), encoding="utf-8")
    graphs = GraphSet(shopnova=graph, erpnext=graph, frappe=graph)
    empty = GraphifyRetrieval(
        query="unrelated note",
        hits=(),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    empty_decision = should_expand_secondary(query="unrelated note", primary=empty, graphs=graphs)
    assert empty_decision["erpnext"] is True
    hit = GraphifyHit(
        label="sre_list.js",
        source_file="shopnova/public/js/sre_list.js",
        location="L1",
        graph_path=str(graph),
        command="query",
        repo_id="shopnova_source",
        origin="query",
        is_seed=True,
        bfs_index=0,
    )
    primary = GraphifyRetrieval(
        query="Stock Reservation Entry list",
        hits=(hit,),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    decision = should_expand_secondary(
        query="Stock Reservation Entry list", primary=primary, graphs=graphs
    )
    assert decision["erpnext"] is True
    recovered = recover_registered_files(
        primary, query="Stock Reservation Entry list", graph_paths=(graph,)
    )
    assert any(item.source_file.endswith("sre_list.js") or item.source_file.endswith("hooks.py") for item in recovered.hits)


def test_deterministic_extractor_prefers_path_matches_over_common_tokens(
    tmp_path: Path,
) -> None:
    noisy = tmp_path / "erpnext"
    (noisy / "accounts").mkdir(parents=True)
    for index in range(20):
        (noisy / "accounts" / f"mod_{index}.py").write_text(
            "value = 'stock reservation entry coverage report'\n",
            encoding="utf-8",
        )
    shop = tmp_path / "shopnova"
    (shop / "shopnova" / "public" / "js").mkdir(parents=True)
    (shop / "shopnova" / "hooks.py").write_text(
        "doctype_list_js = {'Stock Reservation Entry': 'public/js/sre_list.js'}\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "public" / "js" / "sre_list.js").write_text(
        "frappe.call('shopnova.api.get_coverage')\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "api.py").write_text(
        "def get_coverage():\n    return []\n",
        encoding="utf-8",
    )
    index = index_source_roots(
        {"shopnova": shop, "erpnext": noisy},
        revisions={"shopnova": "rev", "erpnext": "rev"},
    )
    result = retrieve_deterministic(index, "Stock Reservation Entry coverage")
    files = set(result["unique_source_files"])
    assert "shopnova/public/js/sre_list.js" in files
    assert "shopnova/hooks.py" in files


def test_deterministic_extractor_separates_retrieval_from_selection(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    app.mkdir(parents=True)
    for index in range(6):
        (app / f"mod_{index}.py").write_text(
            f"def coverage_helper_{index}():\n    return {index}\n",
            encoding="utf-8",
        )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(
        index, "coverage_helper", max_files=2, max_retrieve=5
    )
    assert len(result["unique_source_files"]) == 5
    assert len(result["selected_source_files"]) == 2
    assert result["discarded_by_selection_count"] == 3
    assert set(result["selected_source_files"]) <= set(result["unique_source_files"])


def test_yaml_dates_serialize_for_native_oasdiff(tmp_path: Path) -> None:
    import sys

    scripts = Path(__file__).resolve().parents[3] / "data" / "eval" / "spikes" / "734" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from run_t61u_experiments import _yaml_to_json_bytes

    spec = tmp_path / "dated.yaml"
    spec.write_text(
        "openapi: 3.0.0\ninfo:\n  title: demo\n  version: 1\n  x-released: 2024-01-02\npaths: {}\n",
        encoding="utf-8",
    )
    payload = _yaml_to_json_bytes(spec)
    assert b"2024-01-02" in payload


def test_deterministic_extractor_recovers_doctype_controller_and_api(
    tmp_path: Path,
) -> None:
    noisy = tmp_path / "erpnext"
    (noisy / "accounts").mkdir(parents=True)
    for index in range(90):
        (noisy / "accounts" / f"mod_{index}.py").write_text(
            "value = 'stock item ops coverage'\n",
            encoding="utf-8",
        )
    shop = tmp_path / "shopnova"
    doctype = shop / "shopnova" / "doctype" / "stock_item_ops"
    doctype.mkdir(parents=True)
    (shop / "shopnova" / "public" / "js").mkdir(parents=True)
    (shop / "shopnova" / "hooks.py").write_text(
        "doctype_js = {'Stock Item Ops': 'public/js/stock_item_ops.js'}\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "public" / "js" / "stock_item_ops.js").write_text(
        "frappe.call('shopnova.api.get_stock_ops')\n",
        encoding="utf-8",
    )
    (doctype / "stock_item_ops.py").write_text(
        "class StockItemOps:\n    pass\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "api.py").write_text(
        "def get_stock_ops():\n    return []\n",
        encoding="utf-8",
    )
    index = index_source_roots(
        {"shopnova": shop, "erpnext": noisy},
        revisions={"shopnova": "rev", "erpnext": "rev"},
    )
    result = retrieve_deterministic(index, "Stock Item Ops")
    files = set(result["unique_source_files"])
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in files
    assert "shopnova/public/js/stock_item_ops.js" in files
    assert "shopnova/hooks.py" in files
    assert "shopnova/api.py" in files


def test_deterministic_extractor_recovers_hooks_from_doctype_query(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    (root / "shopnova" / "public" / "js").mkdir(parents=True)
    (root / "shopnova" / "hooks.py").write_text(
        "doctype_list_js = {'Stock Reservation Entry': 'public/js/sre_list.js'}\n",
        encoding="utf-8",
    )
    (root / "shopnova" / "public" / "js" / "sre_list.js").write_text(
        "frappe.ui.form.on('Stock Reservation Entry', {})\n",
        encoding="utf-8",
    )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Reservation Entry")
    files = set(result["unique_source_files"])
    assert "shopnova/hooks.py" in files
    assert "shopnova/public/js/sre_list.js" in files


def test_deterministic_ranking_keeps_lexical_hit_when_recovery_is_noisy(
    tmp_path: Path,
) -> None:
    root = tmp_path / "shopnova"
    js_dir = root / "shopnova" / "public" / "js"
    js_dir.mkdir(parents=True)
    registrations = ", ".join(
        f"'Stock Register {index:02d}': 'public/js/reg_{index:02d}.js'" for index in range(20)
    )
    (root / "shopnova" / "hooks.py").write_text(
        f"doctype_js = {{{registrations}}}\n",
        encoding="utf-8",
    )
    for index in range(20):
        (js_dir / f"reg_{index:02d}.js").write_text("console.log('registered')\n", encoding="utf-8")
    (root / "shopnova" / "stock_reservation_entry_probe.py").write_text(
        "TITLE = 'Stock Reservation Entry'\n",
        encoding="utf-8",
    )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Reservation Entry", max_files=8, max_retrieve=12)
    files = set(result["unique_source_files"])
    assert "shopnova/stock_reservation_entry_probe.py" in files


def test_deterministic_selection_keeps_recovered_registration_files(tmp_path: Path) -> None:
    noisy = tmp_path / "erpnext"
    noisy.mkdir()
    for index in range(50):
        (noisy / f"stock_item_ops_note_{index}.py").write_text(
            "value = 'stock item ops coverage'\n",
            encoding="utf-8",
        )
    shop = tmp_path / "shopnova"
    doctype = shop / "shopnova" / "doctype" / "stock_item_ops"
    doctype.mkdir(parents=True)
    (shop / "shopnova" / "public" / "js").mkdir(parents=True)
    (shop / "shopnova" / "hooks.py").write_text(
        "doctype_js = {'Stock Item Ops': 'public/js/stock_item_ops.js'}\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "public" / "js" / "stock_item_ops.js").write_text(
        "frappe.ui.form.on('Stock Item Ops', {})\n",
        encoding="utf-8",
    )
    (doctype / "stock_item_ops.py").write_text(
        "class StockItemOps:\n    pass\n",
        encoding="utf-8",
    )
    index = index_source_roots(
        {"shopnova": shop, "erpnext": noisy},
        revisions={"shopnova": "rev", "erpnext": "rev"},
    )
    result = retrieve_deterministic(
        index, "Stock Item Ops", max_files=8, max_retrieve=16
    )
    selected = set(result["selected_source_files"])
    assert "shopnova/hooks.py" in selected
    assert "shopnova/public/js/stock_item_ops.js" in selected
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in selected


def test_deterministic_seed_restore_keeps_recovered_hooks(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    (app / "public" / "js").mkdir(parents=True)
    (app / "hooks.py").write_text(
        "doctype_js = {'Stock Item Ops': 'public/js/stock_item_ops.js'}\n",
        encoding="utf-8",
    )
    (app / "public" / "js" / "stock_item_ops.js").write_text(
        "frappe.ui.form.on('Stock Item Ops', {})\n",
        encoding="utf-8",
    )
    for index in range(20):
        (app / f"stock_item_ops_coverage_{index:02d}.py").write_text(
            "TITLE = 'Stock Item Ops coverage report'\n",
            encoding="utf-8",
        )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(
        index, "Stock Item Ops coverage", max_files=8, max_retrieve=12
    )
    files = set(result["unique_source_files"])
    assert "shopnova/hooks.py" in files
    assert "shopnova/public/js/stock_item_ops.js" in files


def test_deterministic_ranking_keeps_recovered_doctype_controller(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    js_dir = app / "public" / "js"
    js_dir.mkdir(parents=True)
    registrations = ["'Stock Item Ops': 'public/js/stock_item_ops.js'"]
    registrations.extend(
        f"'Stock Item Ops Extra {index:02d}': 'public/js/extra_{index:02d}.js'"
        for index in range(20)
    )
    (app / "hooks.py").write_text(
        "doctype_js = {" + ", ".join(registrations) + "}\n",
        encoding="utf-8",
    )
    (js_dir / "stock_item_ops.js").write_text(
        "frappe.ui.form.on('Stock Item Ops', {})\n",
        encoding="utf-8",
    )
    for index in range(20):
        (js_dir / f"extra_{index:02d}.js").write_text("console.log('registered')\n", encoding="utf-8")
        extra_doctype = app / "doctype" / f"aaa_stock_item_ops_{index:02d}"
        extra_doctype.mkdir(parents=True)
        (extra_doctype / f"aaa_stock_item_ops_{index:02d}.py").write_text(
            "class ExtraStockItemOps:\n    pass\n",
            encoding="utf-8",
        )
    doctype = app / "doctype" / "stock_item_ops"
    doctype.mkdir(parents=True)
    (doctype / "stock_item_ops.py").write_text("class StockItemOps:\n    pass\n", encoding="utf-8")
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Item Ops", max_files=8, max_retrieve=12)
    files = set(result["unique_source_files"])
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in files


def test_deterministic_ranking_keeps_recovered_registered_js(tmp_path: Path) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    js_dir = app / "public" / "js"
    js_dir.mkdir(parents=True)
    registrations = ["'Stock Item Ops': 'public/js/stock_item_ops.js'"]
    registrations.extend(
        f"'Stock Item Ops Register {index:02d}': 'public/js/stock_item_ops_reg_{index:02d}.js'"
        for index in range(30)
    )
    (app / "hooks.py").write_text(
        "doctype_js = {" + ", ".join(registrations) + "}\n",
        encoding="utf-8",
    )
    (js_dir / "stock_item_ops.js").write_text("console.log('ops')\n", encoding="utf-8")
    for index in range(30):
        (js_dir / f"reg_{index:02d}.js").write_text(
            "const title = 'Stock Register Item Ops'\n",
            encoding="utf-8",
        )
        folder = app / "doctype" / f"stock_item_ops_reg_{index:02d}"
        folder.mkdir(parents=True)
        (folder / f"stock_item_ops_reg_{index:02d}.py").write_text(
            "TITLE = 'Stock Item Ops Register'\n",
            encoding="utf-8",
        )
        (js_dir / f"stock_item_ops_reg_{index:02d}.js").write_text(
            "const title = 'Stock Item Ops Register'\n",
            encoding="utf-8",
        )
    doctype = app / "doctype" / "stock_item_ops"
    doctype.mkdir(parents=True)
    (doctype / "stock_item_ops.py").write_text("class StockItemOps:\n    pass\n", encoding="utf-8")
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Item Ops", max_files=8, max_retrieve=12)
    files = set(result["unique_source_files"])
    selected = set(result["selected_source_files"])
    assert "shopnova/public/js/stock_item_ops.js" in files
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in files
    assert "shopnova/public/js/stock_item_ops.js" in selected
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in selected


def test_deterministic_js_stem_recovers_python_controller(tmp_path: Path) -> None:
    noisy = tmp_path / "erpnext"
    noisy.mkdir()
    for index in range(70):
        (noisy / f"warehouse_transfer_note_{index}.py").write_text(
            "value = 'Warehouse Transfer coverage'\n",
            encoding="utf-8",
        )
    shop = tmp_path / "shopnova"
    doctype = shop / "shopnova" / "doctype" / "sn_ops_dashboard"
    doctype.mkdir(parents=True)
    (shop / "shopnova" / "public" / "js").mkdir(parents=True)
    (shop / "shopnova" / "hooks.py").write_text("app_name = 'shopnova'\n", encoding="utf-8")
    (shop / "shopnova" / "public" / "js" / "ops_dashboard.js").write_text(
        "const title = 'Warehouse Transfer'\n",
        encoding="utf-8",
    )
    (doctype / "sn_ops_dashboard.py").write_text("class SnOpsDashboard:\n    pass\n", encoding="utf-8")
    index = index_source_roots(
        {"shopnova": shop, "erpnext": noisy},
        revisions={"shopnova": "rev", "erpnext": "rev"},
    )
    result = retrieve_deterministic(
        index,
        "Warehouse Transfer",
        max_files=80,
        max_retrieve=80,
    )
    files = set(result["unique_source_files"])
    assert "shopnova/public/js/ops_dashboard.js" in files
    assert "shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.py" in files


def test_deterministic_object_frappe_call_recovers_python_api(tmp_path: Path) -> None:
    shop = tmp_path / "shopnova"
    (shop / "shopnova" / "public" / "js").mkdir(parents=True)
    (shop / "shopnova" / "hooks.py").write_text("app_name = 'shopnova'\n", encoding="utf-8")
    (shop / "shopnova" / "public" / "js" / "ops_dashboard.js").write_text(
        "frappe.call({method: 'shopnova.api.reserve_stock'})\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "api.py").write_text(
        "def reserve_stock():\n    return True\n",
        encoding="utf-8",
    )
    index = index_source_roots({"shopnova": shop}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Ops Dashboard")
    files = set(result["unique_source_files"])
    assert "shopnova/api.py" in files


def test_deterministic_ranking_keeps_registered_js_when_query_omits_ops_token(
    tmp_path: Path,
) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    js_dir = app / "public" / "js"
    js_dir.mkdir(parents=True)
    (app / "hooks.py").write_text(
        "doctype_js = {'Stock Item Ops': 'public/js/stock_item_ops.js'}\n",
        encoding="utf-8",
    )
    (js_dir / "stock_item_ops.js").write_text("console.log('ops')\n", encoding="utf-8")
    for index in range(20):
        (js_dir / f"coverage_note_{index:02d}.js").write_text(
            "const title = 'Stock Item coverage'\n",
            encoding="utf-8",
        )
        (app / f"stock_item_coverage_{index:02d}.py").write_text(
            "TITLE = 'Stock Item coverage report'\n",
            encoding="utf-8",
        )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(
        index, "Stock Item coverage", max_files=8, max_retrieve=12
    )
    files = set(result["unique_source_files"])
    selected = set(result["selected_source_files"])
    assert "shopnova/public/js/stock_item_ops.js" in files
    assert "shopnova/public/js/stock_item_ops.js" in selected


def test_deterministic_ranking_keeps_doctype_controller_when_query_omits_ops_token(
    tmp_path: Path,
) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    js_dir = app / "public" / "js"
    js_dir.mkdir(parents=True)
    (app / "hooks.py").write_text(
        "doctype_js = {'Stock Item Ops': 'public/js/stock_item_ops.js'}\n",
        encoding="utf-8",
    )
    (js_dir / "stock_item_ops.js").write_text(
        "frappe.ui.form.on('Stock Item Ops', {})\n",
        encoding="utf-8",
    )
    for index in range(20):
        extra_doctype = app / "doctype" / f"aaa_stock_item_{index:02d}"
        extra_doctype.mkdir(parents=True)
        (extra_doctype / f"aaa_stock_item_{index:02d}.py").write_text(
            "TITLE = 'Stock Item coverage'\n",
            encoding="utf-8",
        )
        (app / f"stock_item_coverage_{index:02d}.py").write_text(
            "TITLE = 'Stock Item coverage report'\n",
            encoding="utf-8",
        )
    doctype = app / "doctype" / "sn_stock_item_ops"
    doctype.mkdir(parents=True)
    (doctype / "sn_stock_item_ops.py").write_text(
        "class SnStockItemOps:\n    pass\n",
        encoding="utf-8",
    )
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(
        index, "Stock Item coverage", max_files=8, max_retrieve=12
    )
    files = set(result["unique_source_files"])
    selected = set(result["selected_source_files"])
    assert "shopnova/doctype/sn_stock_item_ops/sn_stock_item_ops.py" in files
    assert "shopnova/doctype/sn_stock_item_ops/sn_stock_item_ops.py" in selected


def test_deterministic_selection_keeps_recovered_api_when_doctype_recovery_is_noisy(
    tmp_path: Path,
) -> None:
    root = tmp_path / "shopnova"
    app = root / "shopnova"
    js_dir = app / "public" / "js"
    js_dir.mkdir(parents=True)
    registrations = ["'Stock Item Ops': 'public/js/stock_item_ops.js'"]
    registrations.extend(
        f"'Stock Item Ops Register {index:02d}': 'public/js/stock_item_ops_reg_{index:02d}.js'"
        for index in range(20)
    )
    (app / "hooks.py").write_text(
        "doctype_js = {" + ", ".join(registrations) + "}\n",
        encoding="utf-8",
    )
    (js_dir / "stock_item_ops.js").write_text(
        "frappe.call({method: 'shopnova.api.reserve_stock'})\n",
        encoding="utf-8",
    )
    (app / "api.py").write_text("def reserve_stock():\n    return True\n", encoding="utf-8")
    for index in range(20):
        folder = app / "doctype" / f"stock_item_ops_reg_{index:02d}"
        folder.mkdir(parents=True)
        (folder / f"stock_item_ops_reg_{index:02d}.py").write_text(
            "TITLE = 'Stock Item Ops Register'\n",
            encoding="utf-8",
        )
        (js_dir / f"stock_item_ops_reg_{index:02d}.js").write_text(
            "console.log('register')\n",
            encoding="utf-8",
        )
    doctype = app / "doctype" / "stock_item_ops"
    doctype.mkdir(parents=True)
    (doctype / "stock_item_ops.py").write_text("class StockItemOps:\n    pass\n", encoding="utf-8")
    index = index_source_roots({"shopnova": root}, revisions={"shopnova": "rev"})
    result = retrieve_deterministic(index, "Stock Item Ops", max_files=8, max_retrieve=16)
    selected = set(result["selected_source_files"])
    assert "shopnova/hooks.py" in selected
    assert "shopnova/public/js/stock_item_ops.js" in selected
    assert "shopnova/doctype/stock_item_ops/stock_item_ops.py" in selected
    assert "shopnova/api.py" in selected


def test_deterministic_selection_keeps_canonical_controller_when_secondary_repo_is_noisy(
    tmp_path: Path,
) -> None:
    shop = tmp_path / "shopnova"
    shop_app = shop / "shopnova"
    shop_app.mkdir(parents=True)
    (shop_app / "hooks.py").write_text("app_name = 'shopnova'\n", encoding="utf-8")
    shop_doctype = shop_app / "doctype" / "sn_warehouse_transfer_link"
    shop_doctype.mkdir(parents=True)
    (shop_doctype / "__init__.py").write_text("", encoding="utf-8")
    (shop_doctype / "sn_warehouse_transfer_link.py").write_text(
        "class WarehouseTransferLink:\n    pass\n",
        encoding="utf-8",
    )

    erp = tmp_path / "erpnext"
    erp_stock = erp / "stock" / "doctype"
    erp_stock.mkdir(parents=True)
    (erp / "hooks.py").write_text("app_name = 'erpnext'\n", encoding="utf-8")
    for index in range(20):
        name = f"warehouse_transfer_stock_noise_{index:02d}"
        folder = erp_stock / name
        folder.mkdir()
        (folder / "__init__.py").write_text("", encoding="utf-8")
        (folder / f"{name}.py").write_text(
            "TITLE = 'Warehouse Transfer Stock noise'\n",
            encoding="utf-8",
        )
    frappe = tmp_path / "frappe"
    frappe_stock = frappe / "utils" / "doctype"
    frappe_stock.mkdir(parents=True)
    (frappe / "hooks.py").write_text("app_name = 'frappe'\n", encoding="utf-8")
    for index in range(20):
        name = f"warehouse_transfer_stock_util_{index:02d}"
        folder = frappe_stock / name
        folder.mkdir()
        (folder / "__init__.py").write_text("", encoding="utf-8")
        (folder / f"{name}.py").write_text(
            "TITLE = 'Warehouse Transfer Stock util'\n",
            encoding="utf-8",
        )
    index = index_source_roots(
        {"shopnova": shop, "erpnext": erp, "frappe": frappe},
        revisions={"shopnova": "rev", "erpnext": "rev", "frappe": "rev"},
    )
    result = retrieve_deterministic(
        index,
        "warehouse transfer stock",
        max_files=8,
        max_retrieve=16,
    )
    selected = set(result["selected_source_files"])
    retrieved = set(result["unique_source_files"])
    assert (
        "shopnova/doctype/sn_warehouse_transfer_link/sn_warehouse_transfer_link.py"
        in selected
    )
    assert any(path.startswith("erpnext/") for path in retrieved)


def test_deterministic_extractor_recovers_single_token_doctype_folder(tmp_path: Path) -> None:
    noisy = tmp_path / "erpnext"
    noisy.mkdir()
    for index in range(90):
        (noisy / f"dashboard_note_{index}.py").write_text(
            "value = 'dashboard coverage'\n",
            encoding="utf-8",
        )
    shop = tmp_path / "shopnova"
    doctype = shop / "shopnova" / "doctype" / "sn_ops_dashboard"
    doctype.mkdir(parents=True)
    (doctype / "sn_ops_dashboard.py").write_text(
        "class SnOpsDashboard:\n    pass\n",
        encoding="utf-8",
    )
    (shop / "shopnova" / "hooks.py").write_text("app_name = 'shopnova'\n", encoding="utf-8")
    index = index_source_roots(
        {"shopnova": shop, "erpnext": noisy},
        revisions={"shopnova": "rev", "erpnext": "rev"},
    )
    result = retrieve_deterministic(index, "Dashboard")
    files = set(result["unique_source_files"])
    assert "shopnova/doctype/sn_ops_dashboard/sn_ops_dashboard.py" in files


def test_swagger2_structural_query_param_removal_is_breaking() -> None:
    baseline = {
        "swagger": "2.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "parameters": [{"name": "q", "in": "query", "required": False, "type": "string"}],
                    "responses": {"200": {"description": "ok"}},
                }
            }
        },
    }
    candidate = {
        "swagger": "2.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
    }
    result = compare_openapi(baseline, candidate)
    assert "request-parameter-removed" in result["change_ids"]
    classified = classify_change_ids(result["change_ids"])
    assert classified["classification"] == "breaking"


def test_structural_comparison_detects_deprecation_security_and_error_response() -> None:
    baseline = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        "components": {"securitySchemes": {}},
    }
    deprecated = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {
            "/items": {
                "get": {"deprecated": True, "responses": {"200": {"description": "ok"}}}
            }
        },
        "components": {"securitySchemes": {}},
    }
    scheme = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {"/items": {"get": {"responses": {"200": {"description": "ok"}}}}},
        "components": {"securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}}},
    }
    error = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "responses": {
                        "200": {"description": "ok"},
                        "400": {"description": "bad request"},
                    }
                }
            }
        },
        "components": {"securitySchemes": {}},
    }
    deprecated_result = compare_openapi(baseline, deprecated)
    assert "endpoint-deprecated" in deprecated_result["change_ids"]
    assert classify_change_ids(deprecated_result["change_ids"])["classification"] == "non_breaking"
    scheme_result = compare_openapi(baseline, scheme)
    assert "api-security-component-added" in scheme_result["change_ids"]
    assert classify_change_ids(scheme_result["change_ids"])["classification"] == "non_breaking"
    error_result = compare_openapi(baseline, error)
    assert "response-non-success-status-added" in error_result["change_ids"]
    assert classify_change_ids(error_result["change_ids"])["classification"] == "non_breaking"


def test_strip_docs_preserves_schema_properties_named_title_description_tags() -> None:
    document = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1", "description": "docs"},
        "paths": {},
        "components": {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                }
            }
        },
    }
    stripped = strip_docs(document)
    properties = stripped["components"]["schemas"]["Item"]["properties"]
    assert set(properties) == {"title", "description", "tags"}
    assert "title" not in stripped["info"]
    assert "description" not in stripped["info"]


def test_compare_openapi_detects_removed_schema_property_named_title() -> None:
    baseline = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {},
        "components": {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "price": {"type": "number"},
                    },
                }
            }
        },
    }
    candidate = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1"},
        "paths": {},
        "components": {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {"price": {"type": "number"}},
                }
            }
        },
    }
    result = compare_openapi(baseline, candidate)
    assert "request-property-removed" in result["change_ids"]
    assert result["unchanged"] is False
    assert strip_docs(baseline) != strip_docs(candidate)


def test_classify_change_ids_checks_breaking_before_unchanged() -> None:
    classified = classify_change_ids(["response-property-removed"], unchanged=True)
    assert classified["classification"] == "breaking"
    assert classified["reason"] == "consumer_incompatible_change_identifiers"
