"""Evaluation-only Graphify native workflow helpers for #733.

Reproduces official Graphify query, terse lookup, ``path``, ``explain``,
``affected``, and MCP ``query_graph`` behavior. This module does not
implement the production Graphify adapter tracked as #731.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from poc.graphify_cli import (
    GraphifyHit,
    GraphifyRetrieval,
    _repo_id_for_graph,
    _run_cli,
    parse_graphify_stdout,
    select_graphify_evidence,
)

GV_IDS: tuple[str, ...] = tuple(f"GV{i}" for i in range(1, 10))
DOCUMENTED_NATIVE_AGENT = "DOCUMENTED_NATIVE_AGENT"
OFFICIAL_DOCUMENTED_CLI: tuple[str, ...] = (
    "query",
    "path",
    "explain",
    "affected",
    "chain",
    "def",
    "callers",
    "callees",
    "importers",
    "tests",
    "outline",
)
HISTORICAL_VARIANT_IDS: frozenset[str] = frozenset(
    {"G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "A", "B", "C", "H1", "H2"}
)
_PATH_HOP = re.compile(
    r"^(?P<label>.+?)\s+--(?P<rel>[A-Za-z0-9_/,]+)"
    r"(?:\s+\[[^\]]+\])?-->\s*(?P<next>.*)$"
)
_EXPLAIN_SOURCE = re.compile(r"^Source:\s+(?P<src>.+)$")
_EXPLAIN_CONN = re.compile(
    r"^(?:<--|-->)\s+(?P<label>.+?)\s+\[(?P<rel>[^\]]+)\]"
    r"(?:\s+\[[^\]]+\])?\s+(?P<src>\S+):(?P<loc>L?\d+)$"
)
NATIVE_QUERY_BUDGET = 2000
NATIVE_CLI_DEPTH = 2
NATIVE_MCP_DEPTH = 3
_TOKEN = re.compile(r"[A-Za-z0-9_]{3,}")
_TERSE_FILE_LINE = re.compile(
    r"^(?P<src>[^\s:]+\.(?:py|js|ts|tsx|jsx)):(?P<loc>\d+)\b"
)
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "onto",
        "when",
        "then",
        "than",
        "list",
        "page",
        "form",
        "user",
        "story",
        "notes",
        "about",
        "should",
        "must",
        "will",
        "have",
        "been",
        "were",
        "was",
        "are",
        "not",
        "but",
        "can",
        "all",
        "any",
    }
)


@dataclass(frozen=True)
class NativeGraphSet:
    """Named Graphify graphs used by native-workflow experiments."""

    shopnova: Path
    erpnext: Path
    frappe: Path

    def all_graphs(self) -> tuple[Path, Path, Path]:
        """Return ShopNova, ERPNext, and Frappe graphs."""
        return (self.shopnova, self.erpnext, self.frappe)


def assert_gv_identifiers_are_distinct() -> None:
    """Fail closed when GV identifiers collide with historical variants.

    Raises:
        ValueError: A GV identifier reuses a historical experiment id.
    """
    overlap = set(GV_IDS) & HISTORICAL_VARIANT_IDS
    if overlap:
        raise ValueError(f"GV identifiers collide with historical variants: {sorted(overlap)}")


def graph_edges(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return graph edges from either ``edges`` or ``links`` payloads.

    Args:
        payload (dict[str, Any]): Graphify ``graph.json`` object.

    Returns:
        list[dict[str, Any]]: Edge records.
    """
    edges = payload.get("edges")
    if isinstance(edges, list) and edges:
        return [item for item in edges if isinstance(item, dict)]
    links = payload.get("links")
    if isinstance(links, list):
        return [item for item in links if isinstance(item, dict)]
    return []


def load_graph_payload(path: Path) -> dict[str, Any]:
    """Load a Graphify graph JSON file.

    Args:
        path (Path): ``graph.json`` path.

    Returns:
        dict[str, Any]: Parsed graph payload.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def compact_native_question(ticket: dict[str, Any]) -> str:
    """Build a compact native Graphify question from a planning ticket.

    Official Graphify matching uses label and keyword tokens, not full
    sentences. The compact question is the ticket title.

    Args:
        ticket (dict[str, Any]): Case ticket with title or source_id.

    Returns:
        str: Compact question text.
    """
    title = str(ticket.get("title") or ticket.get("source_id") or "").strip()
    return title or str(ticket.get("source_id") or "unknown")


def ticket_tokens(ticket: dict[str, Any]) -> set[str]:
    """Tokenize ticket title and content without persisting the source text.

    Args:
        ticket (dict[str, Any]): Case ticket.

    Returns:
        set[str]: Lowercased tokens of length >= 3.
    """
    text = " ".join(
        [
            str(ticket.get("title") or ""),
            str(ticket.get("content") or ticket.get("description") or ""),
        ]
    )
    return {tok.lower() for tok in _TOKEN.findall(text)}


_VOCAB_CACHE: dict[str, dict[str, set[str]]] = {}


def _vocabulary_for_path(path: Path) -> dict[str, set[str]]:
    key = f"{path.resolve()}:{path.stat().st_mtime_ns}"
    cached = _VOCAB_CACHE.get(key)
    if cached is not None:
        return cached
    labels: set[str] = set()
    identifiers: set[str] = set()
    files: set[str] = set()
    payload = load_graph_payload(path)
    for node in payload.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        label = str(node.get("label") or "").strip()
        ident = str(node.get("id") or "").strip()
        source = str(node.get("source_file") or "").replace("\\", "/").strip()
        if label:
            labels.add(label)
            identifiers.update(tok.lower() for tok in _TOKEN.findall(label))
        if ident:
            identifiers.update(tok.lower() for tok in _TOKEN.findall(ident))
        if source:
            files.add(source)
            files.add(Path(source).name)
            files.add(Path(source).stem)
            identifiers.update(tok.lower() for tok in _TOKEN.findall(source))
    vocab = {"labels": labels, "identifiers": identifiers, "files": files}
    _VOCAB_CACHE[key] = vocab
    return vocab


def graph_vocabulary(graph_paths: Sequence[Path]) -> dict[str, set[str]]:
    """Collect labels, identifiers, and file stems from Graphify graphs.

    Args:
        graph_paths (Sequence[Path]): Graph JSON files.

    Returns:
        dict[str, set[str]]: Vocabulary buckets keyed by ``labels``,
        ``identifiers``, and ``files``.
    """
    labels: set[str] = set()
    identifiers: set[str] = set()
    files: set[str] = set()
    for path in graph_paths:
        if not path.is_file():
            continue
        vocab = _vocabulary_for_path(path)
        labels.update(vocab["labels"])
        identifiers.update(vocab["identifiers"])
        files.update(vocab["files"])
    return {"labels": labels, "identifiers": identifiers, "files": files}


def expand_against_vocabulary(
    ticket: dict[str, Any],
    vocabulary: dict[str, set[str]],
    *,
    max_terms: int = 8,
) -> list[str]:
    """Expand a ticket against graph vocabulary, matching the official skill.

    Args:
        ticket (dict[str, Any]): Case ticket.
        vocabulary (dict[str, set[str]]): Graph labels, identifiers, and files.
        max_terms (int): Maximum expanded terms.

    Returns:
        list[str]: Graph-matched identifier terms, longest first.
    """
    tokens = ticket_tokens(ticket) - _STOPWORDS
    identifiers = vocabulary.get("identifiers") or set()
    files = {item.lower() for item in (vocabulary.get("files") or set())}
    matched = sorted(
        {
            token
            for token in tokens
            if token in identifiers or token in files or f"{token}.py" in files or f"{token}.js" in files
        },
        key=lambda item: (-len(item), item),
    )
    identifier_like = [
        token
        for token in matched
        if "_" in token or token.endswith(("js", "py")) or len(token) >= 8
    ]
    chosen = identifier_like or matched
    return chosen[:max_terms]


def entity_aware_query(
    ticket: dict[str, Any],
    vocabulary: dict[str, set[str]],
) -> str:
    """Build an entity-aware Graphify query from graph vocabulary matches.

    Args:
        ticket (dict[str, Any]): Case ticket.
        vocabulary (dict[str, set[str]]): Graph vocabulary.

    Returns:
        str: Space-joined entity terms, or the compact title when none match.
    """
    terms = expand_against_vocabulary(ticket, vocabulary, max_terms=12)
    if terms:
        return " ".join(terms)
    return compact_native_question(ticket)


def query_strategy_record(strategy: str, query: str) -> dict[str, Any]:
    """Return a privacy-safe query metadata record.

    Args:
        strategy (str): Query construction strategy name.
        query (str): Query text. The text itself is not persisted.

    Returns:
        dict[str, Any]: Strategy and token count only.
    """
    tokens = [tok for tok in _TOKEN.findall(query)]
    return {"query_strategy": strategy, "query_token_count": len(tokens)}


def parse_terse_stdout(
    stdout: str,
    *,
    graph_path: Path,
    command: str,
    origin: str,
) -> list[GraphifyHit]:
    """Parse Graphify terse ``file:line`` stdout into hits.

    Args:
        stdout (str): CLI stdout.
        graph_path (Path): Queried graph.
        command (str): Command provenance.
        origin (str): Origin label such as ``def`` or ``callers``.

    Returns:
        list[GraphifyHit]: Parsed file hits.
    """
    repo_id = _repo_id_for_graph(graph_path)
    hits: list[GraphifyHit] = []
    for index, line in enumerate(stdout.splitlines()):
        match = _TERSE_FILE_LINE.match(line.strip())
        if not match:
            continue
        source = match.group("src")
        hits.append(
            GraphifyHit(
                label=Path(source).name,
                source_file=source,
                location=f"L{match.group('loc')}",
                graph_path=str(graph_path),
                command=command,
                repo_id=repo_id,
                origin=origin,
                relation="",
                is_seed=origin == "def",
                bfs_index=index,
            )
        )
    return hits


def _dedupe(hits: Iterable[GraphifyHit]) -> tuple[GraphifyHit, ...]:
    seen: set[str] = set()
    ordered: list[GraphifyHit] = []
    for hit in hits:
        if hit.evidence_id in seen:
            continue
        seen.add(hit.evidence_id)
        ordered.append(hit)
    return tuple(ordered)


def run_cli(
    graphify_bin: Path,
    args: list[str],
) -> tuple[int, str, str]:
    """Run the Graphify CLI and return exit code plus output.

    Args:
        graphify_bin (Path): Graphify executable.
        args (list[str]): CLI arguments after the binary.

    Returns:
        tuple[int, str, str]: Exit code, stdout, stderr.
    """
    return _run_cli(graphify_bin, args)


def native_query_graph(
    *,
    graphify_bin: Path,
    graph_path: Path,
    question: str,
    budget: int = NATIVE_QUERY_BUDGET,
    depth: int = NATIVE_CLI_DEPTH,
    seeds: Sequence[str] | None = None,
) -> tuple[list[GraphifyHit], str, str]:
    """Run official ``graphify query`` with native CLI defaults.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        question (str): Native question.
        budget (int): Token budget. Default 2000.
        depth (int): Traversal depth. Default 2.
        seeds (Sequence[str] | None): Optional ``--seed`` values.

    Returns:
        tuple[list[GraphifyHit], str, str]: Hits, command, combined output.
    """
    args = [
        "query",
        question,
        "--graph",
        str(graph_path),
        "--budget",
        str(budget),
        "--depth",
        str(depth),
    ]
    for seed in seeds or ():
        args.extend(["--seed", seed])
    command = " ".join([str(graphify_bin), *args[:1], "<redacted>", *args[2:]])
    code, stdout, stderr = run_cli(graphify_bin, args)
    combined = (stdout + ("\n" + stderr if stderr else "")).strip()
    if code not in {0, 3, 4}:
        return [], command, combined
    hits = parse_graphify_stdout(
        stdout, graph_path=graph_path, command=command, origin="query"
    )
    return hits, command, combined


def native_affected(
    *,
    graphify_bin: Path,
    graph_path: Path,
    label: str,
    depth: int = NATIVE_CLI_DEPTH,
) -> tuple[list[GraphifyHit], str]:
    """Run official ``graphify affected`` for one seed label.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        label (str): Seed label.
        depth (int): Reverse-traversal depth.

    Returns:
        tuple[list[GraphifyHit], str]: Hits and command provenance.
    """
    args = ["affected", label, "--graph", str(graph_path), "--depth", str(depth)]
    command = " ".join([str(graphify_bin), "affected", "<redacted>", "--graph", str(graph_path), "--depth", str(depth)])
    code, stdout, stderr = run_cli(graphify_bin, args)
    if code not in {0, 3, 4}:
        return [], command
    hits = parse_graphify_stdout(
        stdout, graph_path=graph_path, command=command, origin="affected"
    )
    return hits, command


def native_terse(
    *,
    graphify_bin: Path,
    graph_path: Path,
    command_name: str,
    target: str,
) -> tuple[list[GraphifyHit], str]:
    """Run an official terse lookup such as ``def`` or ``callers``.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        command_name (str): Terse subcommand.
        target (str): Symbol or file.

    Returns:
        tuple[list[GraphifyHit], str]: Hits and command provenance.
    """
    args = [command_name, target, "--graph", str(graph_path)]
    command = " ".join(
        [str(graphify_bin), command_name, "<redacted>", "--graph", str(graph_path)]
    )
    code, stdout, _stderr = run_cli(graphify_bin, args)
    if code not in {0, 3, 4}:
        return [], command
    hits = parse_terse_stdout(
        stdout, graph_path=graph_path, command=command, origin=command_name
    )
    if hits:
        return hits, command
    return (
        parse_graphify_stdout(
            stdout, graph_path=graph_path, command=command, origin=command_name
        ),
        command,
    )


_MCP_GRAPH_CACHE: dict[str, Any] = {}


def load_mcp_graph(graph_path: Path) -> Any:
    """Load a Graphify graph for in-process MCP queries, accepting edges or links.

    Args:
        graph_path (Path): Graph JSON.

    Returns:
        Any: NetworkX graph used by ``graphify-mcp``.
    """
    key = str(graph_path.resolve())
    cached = _MCP_GRAPH_CACHE.get(key)
    if cached is not None:
        return cached
    from graphify.paths import load_node_link_graph

    graph = load_node_link_graph(graph_path)
    _MCP_GRAPH_CACHE[key] = graph
    return graph


def mcp_query_graph_text(
    *,
    graph_path: Path,
    question: str,
    depth: int = NATIVE_MCP_DEPTH,
    budget: int = NATIVE_QUERY_BUDGET,
) -> str:
    """Run the installed MCP ``query_graph`` engine in process.

    This is the same ``_query_graph_text`` path used by ``graphify-mcp``.
    Default MCP depth is 3.

    Args:
        graph_path (Path): Graph JSON.
        question (str): Native question.
        depth (int): MCP traversal depth. Default 3.
        budget (int): Token budget. Default 2000.

    Returns:
        str: MCP query text.
    """
    from graphify.serve import _query_graph_text

    graph = load_mcp_graph(graph_path)
    return _query_graph_text(
        graph,
        question,
        mode="bfs",
        depth=depth,
        token_budget=budget,
        graph_path=str(graph_path),
    )


def retrieve_gv1_native_query(
    *,
    ticket: dict[str, Any],
    graphs: NativeGraphSet,
    graphify_bin: Path,
) -> GraphifyRetrieval:
    """GV1: official Graphify native query and affected traversal.

    Args:
        ticket (dict[str, Any]): Case ticket.
        graphs (NativeGraphSet): Source graphs.
        graphify_bin (Path): Graphify executable.

    Returns:
        GraphifyRetrieval: Native CLI hits.
    """
    question = compact_native_question(ticket)
    return _retrieve_query_and_affected(
        question=question,
        graphs=graphs.all_graphs(),
        graphify_bin=graphify_bin,
        budget=NATIVE_QUERY_BUDGET,
        depth=NATIVE_CLI_DEPTH,
        expand_affected=True,
    )


def retrieve_gv2_native_agent(
    *,
    ticket: dict[str, Any],
    graphs: NativeGraphSet,
    graphify_bin: Path,
    vocabulary: dict[str, set[str]],
) -> GraphifyRetrieval:
    """GV2: official skill routing plus MCP ``query_graph`` depth 3.

    Args:
        ticket (dict[str, Any]): Case ticket.
        graphs (NativeGraphSet): Source graphs.
        graphify_bin (Path): Graphify executable.
        vocabulary (dict[str, set[str]]): Combined graph vocabulary.

    Returns:
        GraphifyRetrieval: Native agent and MCP hits.
    """
    started = time.perf_counter()
    question = compact_native_question(ticket)
    terms = expand_against_vocabulary(ticket, vocabulary)
    expanded = " ".join(terms) if terms else question
    collected: list[GraphifyHit] = []
    commands: list[str] = []
    raw_outputs: list[str] = []
    for graph_path in graphs.all_graphs():
        graph_vocab = graph_vocabulary([graph_path])
        graph_ids = graph_vocab.get("identifiers") or set()
        graph_files = {item.lower() for item in (graph_vocab.get("files") or set())}
        for term in terms[:3]:
            if term not in graph_ids and term not in graph_files:
                continue
            for command_name in ("def", "callers", "callees", "importers"):
                hits, command = native_terse(
                    graphify_bin=graphify_bin,
                    graph_path=graph_path,
                    command_name=command_name,
                    target=term,
                )
                commands.append(command)
                collected.extend(hits)
        query_hits, command, combined = native_query_graph(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            question=expanded,
        )
        commands.append(command)
        raw_outputs.append(combined)
        collected.extend(query_hits)
        mcp_text = mcp_query_graph_text(graph_path=graph_path, question=expanded)
        mcp_command = f"mcp query_graph depth={NATIVE_MCP_DEPTH} graph={graph_path.name}"
        commands.append(mcp_command)
        raw_outputs.append(mcp_text)
        collected.extend(
            parse_graphify_stdout(
                mcp_text,
                graph_path=graph_path,
                command=mcp_command,
                origin="mcp_query_graph",
            )
        )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return GraphifyRetrieval(
        query=expanded,
        hits=_dedupe(collected),
        raw_outputs=tuple(raw_outputs),
        commands=tuple(commands),
        elapsed_ms=elapsed_ms,
    )


def documented_agent_uses_official_cli() -> tuple[str, ...]:
    """Return the official Graphify CLI commands used by the documented agent.

    Returns:
        tuple[str, ...]: Official command names. Custom rankers are absent.
    """
    return OFFICIAL_DOCUMENTED_CLI


def parse_path_stdout(stdout: str) -> list[dict[str, str]]:
    """Parse official ``graphify path`` hop lines.

    Args:
        stdout (str): CLI stdout.

    Returns:
        list[dict[str, str]]: Ordered hops with ``label`` and ``relation``.
    """
    hops: list[dict[str, str]] = []
    pending_next = False
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line or line.startswith(("Shortest path", "Path confidence", "No path")):
            continue
        match = _PATH_HOP.match(line)
        if match:
            label = match.group("label").strip()
            relation = match.group("rel").strip()
            nxt = match.group("next").strip()
            if not hops or hops[-1]["label"] != label:
                hops.append({"label": label, "relation": relation})
            elif relation:
                hops[-1]["relation"] = relation
            if nxt and not nxt.startswith("["):
                hops.append({"label": nxt, "relation": ""})
                pending_next = False
            else:
                pending_next = True
            continue
        if pending_next:
            hops.append({"label": line, "relation": ""})
            pending_next = False
    return hops


def parse_explain_stdout(
    stdout: str,
    *,
    graph_path: Path,
    command: str,
) -> list[GraphifyHit]:
    """Parse official ``graphify explain`` stdout into hits.

    Args:
        stdout (str): CLI stdout.
        graph_path (Path): Queried graph.
        command (str): Command provenance.

    Returns:
        list[GraphifyHit]: Node, source, and connection hits.
    """
    repo_id = _repo_id_for_graph(graph_path)
    hits: list[GraphifyHit] = []
    node_label = ""
    for index, raw in enumerate(stdout.splitlines()):
        line = raw.strip()
        if line.startswith("Node:"):
            node_label = line.split(":", 1)[1].strip()
            continue
        source_match = _EXPLAIN_SOURCE.match(line)
        if source_match:
            source_text = source_match.group("src").strip()
            location = ""
            source_file = source_text
            if ":" in source_text:
                source_file, location = source_text.rsplit(":", 1)
                if location.isdigit():
                    location = f"L{location}"
                elif not location.startswith("L"):
                    source_file = source_text
                    location = ""
            hits.append(
                GraphifyHit(
                    label=node_label or Path(source_file).name,
                    source_file=source_file,
                    location=location,
                    graph_path=str(graph_path),
                    command=command,
                    repo_id=repo_id,
                    origin="explain",
                    relation="",
                    is_seed=True,
                    bfs_index=index,
                )
            )
            continue
        conn = _EXPLAIN_CONN.match(line)
        if conn:
            hits.append(
                GraphifyHit(
                    label=conn.group("label").strip(),
                    source_file=conn.group("src"),
                    location=conn.group("loc")
                    if conn.group("loc").startswith("L")
                    else f"L{conn.group('loc')}",
                    graph_path=str(graph_path),
                    command=command,
                    repo_id=repo_id,
                    origin="explain",
                    relation=conn.group("rel").strip(),
                    is_seed=False,
                    bfs_index=index,
                )
            )
    if not hits:
        hits.extend(
            parse_graphify_stdout(
                stdout, graph_path=graph_path, command=command, origin="explain"
            )
        )
    return hits


def _hits_from_path_hops(
    hops: list[dict[str, str]],
    *,
    graph_path: Path,
    command: str,
) -> list[GraphifyHit]:
    repo_id = _repo_id_for_graph(graph_path)
    hits: list[GraphifyHit] = []
    for index, hop in enumerate(hops):
        label = hop.get("label") or ""
        source_file = label if "." in Path(label).name else ""
        hits.append(
            GraphifyHit(
                label=label,
                source_file=source_file,
                location="",
                graph_path=str(graph_path),
                command=command,
                repo_id=repo_id,
                origin="path",
                relation=hop.get("relation") or "",
                is_seed=index == 0,
                bfs_index=index,
            )
        )
    return hits


def native_path(
    *,
    graphify_bin: Path,
    graph_path: Path,
    source: str,
    target: str,
) -> tuple[list[GraphifyHit], str]:
    """Run official ``graphify path`` between two labels.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        source (str): Start label.
        target (str): End label.

    Returns:
        tuple[list[GraphifyHit], str]: Path hop hits and redacted command.
    """
    args = ["path", source, target, "--graph", str(graph_path)]
    command = " ".join(
        [str(graphify_bin), "path", "<redacted>", "<redacted>", "--graph", str(graph_path)]
    )
    code, stdout, _stderr = run_cli(graphify_bin, args)
    if code not in {0, 3, 4}:
        return [], command
    hops = parse_path_stdout(stdout)
    return _hits_from_path_hops(hops, graph_path=graph_path, command=command), command


def native_explain(
    *,
    graphify_bin: Path,
    graph_path: Path,
    label: str,
) -> tuple[list[GraphifyHit], str]:
    """Run official ``graphify explain`` for one label.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        label (str): Node label.

    Returns:
        tuple[list[GraphifyHit], str]: Explain hits and redacted command.
    """
    args = ["explain", label, "--graph", str(graph_path)]
    command = " ".join(
        [str(graphify_bin), "explain", "<redacted>", "--graph", str(graph_path)]
    )
    code, stdout, _stderr = run_cli(graphify_bin, args)
    if code not in {0, 3, 4}:
        return [], command
    return parse_explain_stdout(stdout, graph_path=graph_path, command=command), command


def native_chain(
    *,
    graphify_bin: Path,
    graph_path: Path,
    source: str,
    target: str,
) -> tuple[list[GraphifyHit], str]:
    """Run official terse ``graphify chain`` between two labels.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_path (Path): Graph JSON.
        source (str): Start label.
        target (str): End label.

    Returns:
        tuple[list[GraphifyHit], str]: Chain hits and redacted command.
    """
    args = ["chain", source, target, "--graph", str(graph_path)]
    command = " ".join(
        [str(graphify_bin), "chain", "<redacted>", "<redacted>", "--graph", str(graph_path)]
    )
    code, stdout, _stderr = run_cli(graphify_bin, args)
    if code not in {0, 3, 4}:
        return [], command
    hits = parse_terse_stdout(
        stdout, graph_path=graph_path, command=command, origin="chain"
    )
    if hits:
        return hits, command
    return (
        parse_graphify_stdout(
            stdout, graph_path=graph_path, command=command, origin="chain"
        ),
        command,
    )


def retrieve_documented_native_agent(
    *,
    ticket: dict[str, Any],
    graphs: NativeGraphSet,
    graphify_bin: Path,
    vocabulary: dict[str, set[str]],
) -> GraphifyRetrieval:
    """Execute Graphify's documented agent query path on native graphs.

    Follows the installed skill sequence: vocabulary expansion, terse lookups,
    broad ``query``, ``path``/``explain``, GRAPH_REPORT presence, and MCP
    ``query_graph``. This is not GV2 and is not a custom ranker.

    Args:
        ticket (dict[str, Any]): Case ticket.
        graphs (NativeGraphSet): Source graphs.
        graphify_bin (Path): Graphify executable.
        vocabulary (dict[str, set[str]]): Combined graph vocabulary.

    Returns:
        GraphifyRetrieval: Documented native-agent hits and graph paths.
    """
    started = time.perf_counter()
    question = compact_native_question(ticket)
    terms = expand_against_vocabulary(ticket, vocabulary)
    expanded = " ".join(terms) if terms else question
    collected: list[GraphifyHit] = []
    commands: list[str] = []
    raw_outputs: list[str] = []
    for graph_path in graphs.all_graphs():
        graph_vocab = graph_vocabulary([graph_path])
        graph_ids = graph_vocab.get("identifiers") or set()
        graph_files = {item.lower() for item in (graph_vocab.get("files") or set())}
        matched_terms = [
            term
            for term in terms[:4]
            if term in graph_ids or term in graph_files
        ]
        for term in matched_terms:
            for command_name in (
                "def",
                "callers",
                "callees",
                "importers",
                "tests",
                "outline",
            ):
                hits, command = native_terse(
                    graphify_bin=graphify_bin,
                    graph_path=graph_path,
                    command_name=command_name,
                    target=term,
                )
                commands.append(command)
                collected.extend(hits)
        if len(matched_terms) >= 2:
            chain_hits, chain_cmd = native_chain(
                graphify_bin=graphify_bin,
                graph_path=graph_path,
                source=matched_terms[0],
                target=matched_terms[1],
            )
            commands.append(chain_cmd)
            collected.extend(chain_hits)
            path_hits, path_cmd = native_path(
                graphify_bin=graphify_bin,
                graph_path=graph_path,
                source=matched_terms[0],
                target=matched_terms[1],
            )
            commands.append(path_cmd)
            collected.extend(path_hits)
        if matched_terms:
            explain_hits, explain_cmd = native_explain(
                graphify_bin=graphify_bin,
                graph_path=graph_path,
                label=matched_terms[0],
            )
            commands.append(explain_cmd)
            collected.extend(explain_hits)
        query_hits, command, combined = native_query_graph(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            question=expanded,
        )
        commands.append(command)
        raw_outputs.append(combined)
        collected.extend(query_hits)
        affected_hits, affected_cmd = native_affected(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            label=matched_terms[0] if matched_terms else expanded.split()[0],
        )
        commands.append(affected_cmd)
        collected.extend(affected_hits)
        report_path = graph_path.parent / "GRAPH_REPORT.md"
        commands.append(
            f"GRAPH_REPORT {'present' if report_path.is_file() else 'missing'} "
            f"graph={graph_path.name}"
        )
        mcp_text = mcp_query_graph_text(graph_path=graph_path, question=expanded)
        mcp_command = f"mcp query_graph depth={NATIVE_MCP_DEPTH} graph={graph_path.name}"
        commands.append(mcp_command)
        raw_outputs.append(mcp_text)
        collected.extend(
            parse_graphify_stdout(
                mcp_text,
                graph_path=graph_path,
                command=mcp_command,
                origin="mcp_query_graph",
            )
        )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return GraphifyRetrieval(
        query=expanded,
        hits=_dedupe(collected),
        raw_outputs=tuple(raw_outputs),
        commands=tuple(commands),
        elapsed_ms=elapsed_ms,
    )


def retrieve_gv4_entity_aware(
    *,
    ticket: dict[str, Any],
    graphs: NativeGraphSet,
    graphify_bin: Path,
    vocabulary: dict[str, set[str]],
) -> GraphifyRetrieval:
    """GV4: entity-aware query construction plus native query/affected.

    Args:
        ticket (dict[str, Any]): Case ticket.
        graphs (NativeGraphSet): Source graphs.
        graphify_bin (Path): Graphify executable.
        vocabulary (dict[str, set[str]]): Combined graph vocabulary.

    Returns:
        GraphifyRetrieval: Native hits for the entity-aware query.
    """
    question = entity_aware_query(ticket, vocabulary)
    return _retrieve_query_and_affected(
        question=question,
        graphs=graphs.all_graphs(),
        graphify_bin=graphify_bin,
        budget=NATIVE_QUERY_BUDGET,
        depth=NATIVE_CLI_DEPTH,
        expand_affected=True,
    )


def retrieve_gv5_targeted(
    *,
    ticket: dict[str, Any],
    graphs: NativeGraphSet,
    graphify_bin: Path,
    vocabulary: dict[str, set[str]],
) -> GraphifyRetrieval:
    """GV5: targeted traversal and ranking after entity-aware query.

    ShopNova is always queried. ERPNext and Frappe expand only when the
    entity terms mention those repositories or ShopNova hits include
    framework JavaScript.

    Args:
        ticket (dict[str, Any]): Case ticket.
        graphs (NativeGraphSet): Source graphs.
        graphify_bin (Path): Graphify executable.
        vocabulary (dict[str, set[str]]): Combined graph vocabulary.

    Returns:
        GraphifyRetrieval: Ranked targeted hits.
    """
    question = entity_aware_query(ticket, vocabulary)
    shopnova = _retrieve_query_and_affected(
        question=question,
        graphs=(graphs.shopnova,),
        graphify_bin=graphify_bin,
        budget=NATIVE_QUERY_BUDGET,
        depth=1,
        expand_affected=True,
    )
    tokens = ticket_tokens(ticket)
    expand_secondary = bool(tokens & {"erpnext", "frappe", "doctype", "stock", "reservation"})
    if not expand_secondary:
        expand_secondary = any(
            (hit.source_file or "").endswith(".js") for hit in shopnova.hits
        )
    collected = list(shopnova.hits)
    commands = list(shopnova.commands)
    raw = list(shopnova.raw_outputs)
    elapsed = shopnova.elapsed_ms
    if expand_secondary:
        secondary = _retrieve_query_and_affected(
            question=question,
            graphs=(graphs.erpnext, graphs.frappe),
            graphify_bin=graphify_bin,
            budget=NATIVE_QUERY_BUDGET,
            depth=1,
            expand_affected=False,
        )
        collected.extend(secondary.hits)
        commands.extend(secondary.commands)
        raw.extend(secondary.raw_outputs)
        elapsed += secondary.elapsed_ms
    return GraphifyRetrieval(
        query=question,
        hits=_dedupe(collected),
        raw_outputs=tuple(raw),
        commands=tuple(commands),
        elapsed_ms=elapsed,
    )


def retrieve_gv6_code_only(
    *,
    ticket: dict[str, Any],
    code_only_graph: Path,
    graphify_bin: Path,
    vocabulary: dict[str, set[str]],
) -> GraphifyRetrieval:
    """GV6: native query against a ``--code-only`` ShopNova rebuild.

    Semantic extraction remains blocked without model credentials. Graphify
    has no Frappe framework extractor in the installed package.

    Args:
        ticket (dict[str, Any]): Case ticket.
        code_only_graph (Path): Rebuilt ShopNova ``--code-only`` graph.
        graphify_bin (Path): Graphify executable.
        vocabulary (dict[str, set[str]]): Code-only graph vocabulary.

    Returns:
        GraphifyRetrieval: Hits from the code-only graph.
    """
    question = entity_aware_query(ticket, vocabulary)
    return _retrieve_query_and_affected(
        question=question,
        graphs=(code_only_graph,),
        graphify_bin=graphify_bin,
        budget=NATIVE_QUERY_BUDGET,
        depth=NATIVE_CLI_DEPTH,
        expand_affected=True,
    )


def _retrieve_query_and_affected(
    *,
    question: str,
    graphs: Sequence[Path],
    graphify_bin: Path,
    budget: int,
    depth: int,
    expand_affected: bool,
) -> GraphifyRetrieval:
    started = time.perf_counter()
    collected: list[GraphifyHit] = []
    commands: list[str] = []
    raw_outputs: list[str] = []
    for graph_path in graphs:
        hits, command, combined = native_query_graph(
            graphify_bin=graphify_bin,
            graph_path=graph_path,
            question=question,
            budget=budget,
            depth=depth,
        )
        commands.append(command)
        raw_outputs.append(combined)
        collected.extend(hits)
        if not expand_affected:
            continue
        seed_labels = [hit.label for hit in hits if hit.source_file][:3]
        for label in seed_labels:
            affected_hits, affected_cmd = native_affected(
                graphify_bin=graphify_bin,
                graph_path=graph_path,
                label=label,
                depth=depth,
            )
            commands.append(affected_cmd)
            collected.extend(affected_hits)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return GraphifyRetrieval(
        query=question,
        hits=_dedupe(collected),
        raw_outputs=tuple(raw_outputs),
        commands=tuple(commands),
        elapsed_ms=elapsed_ms,
    )


def node_index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index graph nodes by id.

    Args:
        payload (dict[str, Any]): Graph payload.

    Returns:
        dict[str, dict[str, Any]]: Nodes keyed by id.
    """
    indexed: dict[str, dict[str, Any]] = {}
    for node in payload.get("nodes") or []:
        if isinstance(node, dict) and node.get("id") is not None:
            indexed[str(node["id"])] = node
    return indexed


def files_in_graph(payload: dict[str, Any]) -> set[str]:
    """Return source files present in a graph.

    Args:
        payload (dict[str, Any]): Graph payload.

    Returns:
        set[str]: Source-file paths.
    """
    files: set[str] = set()
    for node in payload.get("nodes") or []:
        if isinstance(node, dict) and node.get("source_file"):
            files.add(str(node["source_file"]).replace("\\", "/"))
    return files


def labels_in_graph(payload: dict[str, Any]) -> set[str]:
    """Return node labels present in a graph.

    Args:
        payload (dict[str, Any]): Graph payload.

    Returns:
        set[str]: Labels.
    """
    labels: set[str] = set()
    for node in payload.get("nodes") or []:
        if isinstance(node, dict) and node.get("label"):
            labels.add(str(node["label"]))
    return labels


def _file_matches(actual: str, expected: str) -> bool:
    """Return True when two non-empty source paths refer to the same file."""
    left = actual.replace("\\", "/").strip()
    right = expected.replace("\\", "/").strip()
    if not left or not right:
        return False
    return left.endswith(right) or right.endswith(left)


def relationship_exists(
    payload: dict[str, Any],
    *,
    source_file: str,
    target_file: str | None = None,
    source_label: str | None = None,
    target_label: str | None = None,
    relations: Sequence[str] | None = None,
) -> bool:
    """Return True when an expected relationship exists in the graph.

    Args:
        payload (dict[str, Any]): Graph payload.
        source_file (str): Expected source file.
        target_file (str | None): Expected target file.
        source_label (str | None): Optional source label substring.
        target_label (str | None): Optional target label substring.
        relations (Sequence[str] | None): Allowed relation names.

    Returns:
        bool: True when a matching edge exists.
    """
    nodes = node_index(payload)
    allowed = {item.lower() for item in relations} if relations else None
    source_file = source_file.replace("\\", "/")
    target_norm = target_file.replace("\\", "/") if target_file else None
    for edge in graph_edges(payload):
        relation = str(edge.get("relation") or edge.get("type") or "").lower()
        if allowed is not None and relation not in allowed:
            continue
        left = nodes.get(str(edge.get("source"))) or {}
        right = nodes.get(str(edge.get("target"))) or {}
        left_file = str(left.get("source_file") or "").replace("\\", "/")
        right_file = str(right.get("source_file") or "").replace("\\", "/")
        left_label = str(left.get("label") or "")
        right_label = str(right.get("label") or "")
        forward = _file_matches(left_file, source_file)
        reverse = _file_matches(right_file, source_file)
        if not (forward or reverse):
            continue
        if target_norm:
            other = right_file if forward else left_file
            if not _file_matches(other, target_norm):
                continue
        if source_label and source_label not in left_label and source_label not in right_label:
            continue
        if target_label and target_label not in left_label and target_label not in right_label:
            continue
        return True
    return False


def node_degree(payload: dict[str, Any], node_id: str) -> int:
    """Return undirected degree for a node id.

    Args:
        payload (dict[str, Any]): Graph payload.
        node_id (str): Node identifier.

    Returns:
        int: Incident edge count.
    """
    return sum(
        1
        for edge in graph_edges(payload)
        if str(edge.get("source")) == node_id or str(edge.get("target")) == node_id
    )


def unique_files_from_hits(hits: Sequence[GraphifyHit]) -> list[str]:
    """Return canonical unique source files from hits.

    Args:
        hits (Sequence[GraphifyHit]): Retrieval hits.

    Returns:
        list[str]: Sorted unique files, prefixed with repository when needed.
    """
    files: set[str] = set()
    for hit in hits:
        source = str(hit.source_file or "").replace("\\", "/").lstrip("./")
        if not source:
            continue
        repo = str(hit.repo_id or "").replace("_source", "")
        if source.startswith(("shopnova/", "erpnext/", "frappe/")):
            files.add(source)
        elif repo:
            files.add(f"{repo}/{source}")
        else:
            files.add(source)
    return sorted(files)
