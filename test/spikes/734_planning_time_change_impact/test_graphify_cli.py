"""Graphify CLI adapter uses the real binary and fail-closes when missing."""

from __future__ import annotations

from pathlib import Path

import pytest

from poc.graphify_cli import (
    GraphifyCliError,
    default_graphify_bin,
    require_graphify_runtime,
    retrieve_graphify_evidence,
)

REPO = Path(__file__).resolve().parents[3]
SHOPNOVA_GRAPH = (
    REPO
    / "data"
    / "eval"
    / "spikes"
    / "734"
    / ".run"
    / "graphify"
    / "shopnova_source"
    / "graphify-out"
    / "graph.json"
)
GRAPHIFY_BIN = default_graphify_bin(REPO)


def test_require_graphify_runtime_fails_closed_when_cli_missing(tmp_path: Path) -> None:
    missing = tmp_path / "no-graphify"
    graph = tmp_path / "graph.json"
    graph.write_text('{"nodes":[{"id":"n1"}],"edges":[]}', encoding="utf-8")
    with pytest.raises(GraphifyCliError, match="CLI missing"):
        require_graphify_runtime(graphify_bin=missing, graph_paths=[graph])


def test_require_graphify_runtime_fails_closed_when_graph_missing(tmp_path: Path) -> None:
    bin_path = tmp_path / "graphify"
    bin_path.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(GraphifyCliError, match="graphs missing"):
        require_graphify_runtime(
            graphify_bin=bin_path,
            graph_paths=[tmp_path / "missing.json"],
        )


@pytest.mark.skipif(
    not GRAPHIFY_BIN.is_file() or not SHOPNOVA_GRAPH.is_file(),
    reason="local Graphify CLI and ShopNova source graph required",
)
def test_retrieve_graphify_evidence_queries_real_shopnova_graph() -> None:
    retrieval = retrieve_graphify_evidence(
        query="sales order",
        graph_paths=[SHOPNOVA_GRAPH],
        graphify_bin=GRAPHIFY_BIN,
        budget=800,
        depth=2,
    )
    assert retrieval.hits
    assert any("shopnova" in hit.source_file.lower() or hit.label for hit in retrieval.hits)
    assert all(hit.graph_path.endswith("graph.json") for hit in retrieval.hits)
    assert retrieval.commands
    assert retrieval.elapsed_ms >= 0
    assert any(" affected " in f" {cmd} " or cmd.endswith(" affected") or " affected " in cmd for cmd in retrieval.commands)


@pytest.mark.skipif(
    not GRAPHIFY_BIN.is_file() or not SHOPNOVA_GRAPH.is_file(),
    reason="local Graphify CLI and ShopNova source graph required",
)
def test_retrieve_graphify_query_only_skips_affected_expansion() -> None:
    retrieval = retrieve_graphify_evidence(
        query="sales order",
        graph_paths=[SHOPNOVA_GRAPH],
        graphify_bin=GRAPHIFY_BIN,
        budget=800,
        depth=2,
        expand_affected=False,
    )
    assert retrieval.commands
    assert all(" affected " not in f" {cmd} " for cmd in retrieval.commands)
    assert all(hit.origin != "affected" for hit in retrieval.hits)


def test_retrieve_passes_requested_depth_to_affected_expansion(tmp_path: Path) -> None:
    """Affected expansion must use the requested traversal depth.

    Hardcoding affected ``--depth 2`` makes a ``depth=1`` experiment measure a
    mixed query/affected policy. Default retrieval stays depth 2.
    """
    graph_dir = tmp_path / "shopnova_source" / "graphify-out"
    graph_dir.mkdir(parents=True)
    graph_path = graph_dir / "graph.json"
    graph_path.write_text('{"nodes":[{"id":"n1"}],"edges":[]}', encoding="utf-8")
    log_path = tmp_path / "graphify.log"
    cli = tmp_path / "graphify"
    cli.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{log_path}"\n'
        "if [ \"$1\" = query ]; then\n"
        "  printf '%s\\n' "
        "'NODE sre_list.js [src=shopnova/public/js/sre_list.js loc=L1]'\n"
        "fi\n",
        encoding="utf-8",
    )
    cli.chmod(0o755)
    retrieval = retrieve_graphify_evidence(
        query="sales order",
        graph_paths=[graph_path],
        graphify_bin=cli,
        depth=1,
        recover_registration=False,
    )
    logged = log_path.read_text(encoding="utf-8")
    affected = [
        line
        for line in logged.splitlines()
        if line.startswith("affected ")
    ]
    assert affected, logged
    assert all("--depth 1" in line for line in affected)
    assert all("--depth 2" not in line for line in affected)
    assert any("--depth 1" in cmd for cmd in retrieval.commands if " affected " in f" {cmd} ")
