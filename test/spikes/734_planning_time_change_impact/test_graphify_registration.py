"""Eval-only recovery of isolated ShopNova hooks.py registration evidence."""

from __future__ import annotations

import json
from pathlib import Path

from poc.graphify_cli import (
    GraphifyHit,
    GraphifyRetrieval,
    attach_registered_file_evidence,
    retrieve_graphify_evidence,
    select_graphify_evidence,
)


def _hit(**kwargs: object) -> GraphifyHit:
    defaults = {
        "label": "sre_list.js",
        "source_file": "shopnova/public/js/sre_list.js",
        "location": "L1",
        "graph_path": "",
        "command": "query",
        "repo_id": "shopnova_source",
        "origin": "query",
        "is_seed": True,
        "bfs_index": 0,
    }
    defaults.update(kwargs)
    return GraphifyHit(**defaults)  # type: ignore[arg-type]


def _write_shopnova_graph(tmp_path: Path) -> Path:
    source_root = tmp_path / "shopnova_app"
    hooks = source_root / "shopnova" / "hooks.py"
    hooks.parent.mkdir(parents=True)
    hooks.write_text(
        "app_include_js = ['/assets/shopnova/js/shopnova.js']\n"
        "doctype_list_js = {'Stock Reservation Entry': 'public/js/sre_list.js'}\n"
        "doctype_js = {'SN Ops Dashboard': 'public/js/ops_dashboard.js'}\n",
        encoding="utf-8",
    )
    graph_dir = tmp_path / "shopnova_source" / "graphify-out"
    graph_dir.mkdir(parents=True)
    (graph_dir / ".graphify_root").write_text(str(source_root), encoding="utf-8")
    graph_path = graph_dir / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "shopnova_hooks",
                        "label": "hooks.py",
                        "source_file": "shopnova/hooks.py",
                        "source_location": "L1",
                    },
                    {
                        "id": "sre_list",
                        "label": "sre_list.js",
                        "source_file": "shopnova/public/js/sre_list.js",
                        "source_location": "L1",
                    },
                ],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    return graph_path


def test_registered_js_hit_recovers_isolated_hooks_node(tmp_path: Path) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    retrieval = GraphifyRetrieval(
        query="stock reservation entry monitoring list",
        hits=(_hit(graph_path=str(graph_path)),),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    recovered = attach_registered_file_evidence(retrieval)
    files = {hit.source_file for hit in recovered.hits}
    assert "shopnova/public/js/sre_list.js" in files
    assert "shopnova/hooks.py" in files
    hooks = next(hit for hit in recovered.hits if hit.source_file.endswith("hooks.py"))
    assert hooks.origin == "registration"
    assert hooks.label == "hooks.py"


def test_hooks_are_not_appended_when_no_registered_file_was_retrieved(
    tmp_path: Path,
) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    retrieval = GraphifyRetrieval(
        query="unrelated warehouse coverage",
        hits=(
            _hit(
                label="api.py",
                source_file="shopnova/api.py",
                graph_path=str(graph_path),
            ),
        ),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    recovered = attach_registered_file_evidence(retrieval)
    assert all(not hit.source_file.endswith("hooks.py") for hit in recovered.hits)


def test_registration_hits_survive_selection_without_query_token_hooks(
    tmp_path: Path,
) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    hits = [
        _hit(graph_path=str(graph_path), bfs_index=0),
        *[
            _hit(
                label=f"Unrelated{i}",
                source_file=f"erpnext/other_{i}.py",
                repo_id="erpnext_source",
                origin="query",
                is_seed=True,
                bfs_index=i + 1,
                graph_path=str(graph_path),
            )
            for i in range(12)
        ],
    ]
    retrieval = attach_registered_file_evidence(
        GraphifyRetrieval(
            query="stock reservation entry monitoring list warehouse coverage",
            hits=tuple(hits),
            raw_outputs=(),
            commands=(),
            elapsed_ms=1.0,
        )
    )
    selection = select_graphify_evidence(
        retrieval, max_chars=3500, max_hits=8, per_repo_cap=8
    )
    selected_files = {hit.source_file for hit in selection.hits}
    assert "shopnova/hooks.py" in selected_files


def test_registration_recovers_app_hooks_node_not_nested_distractor(
    tmp_path: Path,
) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    payload = json.loads(graph_path.read_text(encoding="utf-8"))
    payload["nodes"].insert(
        0,
        {
            "id": "nested_hooks",
            "label": "hooks.py",
            "source_file": "flow/harness/src/flow_harness/extensions/hooks.py",
            "source_location": "L1",
        },
    )
    graph_path.write_text(json.dumps(payload), encoding="utf-8")
    retrieval = GraphifyRetrieval(
        query="stock reservation entry monitoring list",
        hits=(_hit(graph_path=str(graph_path)),),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    recovered = attach_registered_file_evidence(retrieval)
    recovered_hooks = [
        hit for hit in recovered.hits if hit.origin == "registration"
    ]
    assert recovered_hooks
    assert recovered_hooks[0].source_file == "shopnova/hooks.py"
    assert recovered_hooks[0].label == "hooks.py"


def test_registration_recovers_frappe_app_hooks_label(tmp_path: Path) -> None:
    source_root = tmp_path / "frappe"
    hooks = source_root / "frappe" / "hooks.py"
    hooks.parent.mkdir(parents=True)
    hooks.write_text(
        "app_include_js = ['/assets/frappe/js/frappe.js']\n",
        encoding="utf-8",
    )
    graph_dir = tmp_path / "frappe_source" / "graphify-out"
    graph_dir.mkdir(parents=True)
    (graph_dir / ".graphify_root").write_text(str(source_root), encoding="utf-8")
    graph_path = graph_dir / "graph.json"
    graph_path.write_text(
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "nested_hooks",
                        "label": "hooks.py",
                        "source_file": "flow/harness/src/flow_harness/extensions/hooks.py",
                        "source_location": "L1",
                    },
                    {
                        "id": "frappe_hooks",
                        "label": "frappe/hooks.py",
                        "source_file": "frappe/hooks.py",
                        "source_location": "L1",
                    },
                    {
                        "id": "frappe_js",
                        "label": "frappe.js",
                        "source_file": "frappe/public/js/frappe.js",
                        "source_location": "L1",
                    },
                ],
                "edges": [],
            }
        ),
        encoding="utf-8",
    )
    retrieval = GraphifyRetrieval(
        query="desk list view",
        hits=(
            _hit(
                label="frappe.js",
                source_file="frappe/public/js/frappe.js",
                repo_id="frappe_source",
                graph_path=str(graph_path),
            ),
        ),
        raw_outputs=(),
        commands=(),
        elapsed_ms=1.0,
    )
    recovered = attach_registered_file_evidence(retrieval)
    recovered_hooks = [hit for hit in recovered.hits if hit.origin == "registration"]
    assert recovered_hooks
    assert recovered_hooks[0].source_file == "frappe/hooks.py"
    assert recovered_hooks[0].label == "frappe/hooks.py"


def _write_query_cli(tmp_path: Path) -> Path:
    cli = tmp_path / "graphify"
    cli.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' "
        "'NODE sre_list.js [src=shopnova/public/js/sre_list.js loc=L1]'\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    return cli


def test_retrieve_recovers_registration_by_default(tmp_path: Path) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    retrieval = retrieve_graphify_evidence(
        query="stock reservation entry monitoring list",
        graph_paths=[graph_path],
        graphify_bin=_write_query_cli(tmp_path),
        expand_affected=False,
    )
    assert any(hit.origin == "registration" for hit in retrieval.hits)
    assert any(hit.source_file.endswith("hooks.py") for hit in retrieval.hits)


def test_retrieve_can_skip_registration_recovery(tmp_path: Path) -> None:
    graph_path = _write_shopnova_graph(tmp_path)
    retrieval = retrieve_graphify_evidence(
        query="stock reservation entry monitoring list",
        graph_paths=[graph_path],
        graphify_bin=_write_query_cli(tmp_path),
        expand_affected=False,
        recover_registration=False,
    )
    assert retrieval.hits
    assert all(hit.origin != "registration" for hit in retrieval.hits)
    assert all(not hit.source_file.endswith("hooks.py") for hit in retrieval.hits)
