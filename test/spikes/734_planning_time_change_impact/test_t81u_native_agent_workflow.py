"""t81u documented native Graphify agent-workflow seams."""

from __future__ import annotations

from pathlib import Path

from poc.graphify_native_workflow import (
    DOCUMENTED_NATIVE_AGENT,
    GV_IDS,
    documented_agent_uses_official_cli,
    native_chain,
    native_explain,
    native_path,
    parse_path_stdout,
)


def test_documented_native_agent_is_not_a_gv_identifier() -> None:
    assert DOCUMENTED_NATIVE_AGENT == "DOCUMENTED_NATIVE_AGENT"
    assert DOCUMENTED_NATIVE_AGENT not in GV_IDS


def test_parse_path_stdout_records_hops_and_relations() -> None:
    stdout = (
        "Shortest path (1 hops):\n"
        "  sre_list.js --calls--> [EXTRACTED]\n"
        "  inject_counter_bar()\n"
    )
    hops = parse_path_stdout(stdout)
    assert hops[0]["label"] == "sre_list.js"
    assert hops[0]["relation"] == "calls"
    assert hops[-1]["label"] == "inject_counter_bar()"


def test_documented_agent_cli_set_matches_official_skill() -> None:
    commands = documented_agent_uses_official_cli()
    assert {"query", "path", "explain", "chain", "def", "callers", "callees"} <= set(
        commands
    )
    assert "custom_ranker" not in commands


def test_native_path_explain_and_chain_redact_labels(tmp_path: Path) -> None:
    graph = tmp_path / "graph.json"
    graph.write_text('{"nodes":[],"links":[]}\n', encoding="utf-8")
    fake = tmp_path / "graphify"
    fake.write_text("#!/bin/sh\nexit 4\n", encoding="utf-8")
    fake.chmod(0o755)
    path_hits, path_cmd = native_path(
        graphify_bin=fake,
        graph_path=graph,
        source="sre_list.js",
        target="inject_counter_bar()",
    )
    explain_hits, explain_cmd = native_explain(
        graphify_bin=fake,
        graph_path=graph,
        label="inject_counter_bar()",
    )
    chain_hits, chain_cmd = native_chain(
        graphify_bin=fake,
        graph_path=graph,
        source="sre_list.js",
        target="inject_counter_bar()",
    )
    assert path_hits == []
    assert explain_hits == []
    assert chain_hits == []
    assert "<redacted>" in path_cmd
    assert "<redacted>" in explain_cmd
    assert "<redacted>" in chain_cmd
    assert "sre_list.js" not in path_cmd
    assert "inject_counter_bar()" not in explain_cmd
