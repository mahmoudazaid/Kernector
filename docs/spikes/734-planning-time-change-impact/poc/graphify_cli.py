"""Evaluation-only Graphify CLI adapter for #733 Config B/C/H.

Runs the real ``graphify`` binary against indexed source graphs. Missing
graphs, CLI failures, and unmatched queries fail closed. This module does
not implement the production Graphify adapter tracked as #731.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Sequence

from contracts.citation_validation import CitationContext, EvidenceIndexEntry

_NODE_LINE = re.compile(
    r"^NODE\s+(?P<label>.+?)\s+\[src=(?P<src>.*?)\s+loc=(?P<loc>\S*)(?:\s+community=[^\]]*)?\]$"
)
_AFFECTED_LINE = re.compile(
    r"^-\s+(?P<label>.+?)\s+\[(?P<relation>\w+)\]\s+(?P<src>.+):(?P<loc>L\d+)$"
)


class GraphifyCliError(ValueError):
    """Raised when Graphify CLI retrieval cannot run."""


@dataclass(frozen=True)
class GraphifyHit:
    """One retrieved Graphify node with source provenance."""

    label: str
    source_file: str
    location: str
    graph_path: str
    command: str
    repo_id: str = ""
    origin: str = "query"
    relation: str = ""
    is_seed: bool = False
    bfs_index: int = 0

    @property
    def evidence_id(self) -> str:
        """Stable evidence identifier for dedupe and selection provenance."""
        return "|".join(
            [
                self.repo_id or Path(self.graph_path).parent.parent.name,
                self.source_file or "",
                self.location or "",
                self.label,
            ]
        )


@dataclass(frozen=True)
class GraphifyRetrieval:
    """Deduplicated Graphify evidence for one evaluation case."""

    query: str
    hits: tuple[GraphifyHit, ...]
    raw_outputs: tuple[str, ...]
    commands: tuple[str, ...]
    elapsed_ms: float
    revision_at: str = ""


def _graph_revision_at(graph_paths: Sequence[Path]) -> str:
    """Return the latest graph-file mtime as a UTC revision timestamp.

    Args:
        graph_paths (Sequence[Path]): Graphify ``graph.json`` files.

    Returns:
        str: ISO-8601 UTC timestamp, or empty when no graph file exists.
    """
    mtimes: list[float] = []
    for raw in graph_paths:
        path = Path(raw)
        if path.is_file():
            mtimes.append(path.stat().st_mtime)
    if not mtimes:
        return ""
    stamp = datetime.fromtimestamp(max(mtimes), tz=UTC).replace(microsecond=0)
    return stamp.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class GraphifyEvidenceSelection:
    """Bounded, ranked Graphify evidence for the impact reasoner."""

    query: str
    selected: tuple[tuple[GraphifyHit, int, float], ...]
    dropped: tuple[tuple[str, str], ...]
    used_chars: int
    max_chars: int
    retrieval: GraphifyRetrieval

    @property
    def hits(self) -> tuple[GraphifyHit, ...]:
        return tuple(hit for hit, _rank, _score in self.selected)


def default_graphify_bin(repo_root: Path) -> Path:
    """Return the evaluation Graphify binary path.

    Args:
        repo_root (Path): Repository root containing ``.venv/bin/graphify``.

    Returns:
        Path: Executable path. ``GRAPHIFY_BIN`` overrides the default.
    """
    override = (os.environ.get("GRAPHIFY_BIN") or "").strip()
    if override:
        return Path(override)
    return repo_root / ".venv" / "bin" / "graphify"


def require_graphify_runtime(*, graphify_bin: Path, graph_paths: Sequence[Path]) -> None:
    """Fail closed unless the Graphify CLI and every requested graph exist.

    Args:
        graphify_bin (Path): Graphify executable.
        graph_paths (Sequence[Path]): ``graph.json`` files to query.

    Raises:
        GraphifyCliError: CLI or graph is missing.
    """
    if not graphify_bin.is_file():
        raise GraphifyCliError(f"Graphify CLI missing: {graphify_bin}")
    missing = [str(path) for path in graph_paths if not path.is_file()]
    if missing:
        raise GraphifyCliError(f"Graphify graphs missing: {missing}")
    empty = []
    for path in graph_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not payload.get("nodes"):
            empty.append(str(path))
    if empty:
        raise GraphifyCliError(f"Graphify graphs empty: {empty}")


def _repo_id_for_graph(graph_path: Path) -> str:
    # .../<repo_id>/graphify-out/graph.json
    if graph_path.parent.name == "graphify-out":
        return graph_path.parent.parent.name
    return graph_path.stem


def _run_cli(graphify_bin: Path, args: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(
        [str(graphify_bin), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_graphify_stdout(
    stdout: str,
    *,
    graph_path: Path,
    command: str,
    origin: str,
) -> list[GraphifyHit]:
    """Parse Graphify ``query`` / ``affected`` stdout into structured hits.

    Args:
        stdout (str): CLI stdout.
        graph_path (Path): Queried ``graph.json``.
        command (str): Full command string for provenance.
        origin (str): ``query`` or ``affected``.

    Returns:
        list[GraphifyHit]: Parsed hits (may be empty).
    """
    repo_id = _repo_id_for_graph(graph_path)
    hits: list[GraphifyHit] = []
    bfs_index = 0
    for line in stdout.splitlines():
        text = line.strip()
        node = _NODE_LINE.match(text)
        if node:
            hits.append(
                GraphifyHit(
                    label=node.group("label").strip(),
                    source_file=(node.group("src") or "").strip(),
                    location=(node.group("loc") or "").strip().replace("None", ""),
                    graph_path=str(graph_path),
                    command=command,
                    repo_id=repo_id,
                    origin=origin,
                    relation="",
                    is_seed=origin == "query",
                    bfs_index=bfs_index,
                )
            )
            bfs_index += 1
            continue
        affected = _AFFECTED_LINE.match(text)
        if affected:
            hits.append(
                GraphifyHit(
                    label=affected.group("label").strip(),
                    source_file=affected.group("src").strip(),
                    location=affected.group("loc").strip(),
                    graph_path=str(graph_path),
                    command=command,
                    repo_id=repo_id,
                    origin="affected",
                    relation=affected.group("relation").strip(),
                    is_seed=False,
                    bfs_index=bfs_index,
                )
            )
            bfs_index += 1
    return hits


def _parse_hits(stdout: str, *, graph_path: Path, command: str) -> list[GraphifyHit]:
    return parse_graphify_stdout(
        stdout,
        graph_path=graph_path,
        command=command,
        origin="query" if " query " in f" {command} " else "affected",
    )


def retrieve_graphify_evidence(
    *,
    query: str,
    graph_paths: Sequence[Path],
    graphify_bin: Path,
    budget: int = 1200,
    depth: int = 2,
    expand_affected: bool = True,
    recover_registration: bool = True,
) -> GraphifyRetrieval:
    """Query every supplied Graphify graph and deduplicate node hits.

    Unmatched queries (CLI exit 4) contribute no hits and are recorded.
    Other non-zero exits fail closed.

    Args:
        query (str): Natural-language Graphify query.
        graph_paths (Sequence[Path]): Source-repository ``graph.json`` files.
        graphify_bin (Path): Graphify executable.
        budget (int): Token budget passed to ``graphify query``.
        depth (int): Traversal depth for ``query`` and ``affected``. Default 2
            preserves current retrieval. Experiments may lower it.
        expand_affected (bool): When True, run ``affected`` on the first three
            seed labels. Evaluation experiments may disable this to measure
            query-only retrieval.
        recover_registration (bool): When True, append isolated ``hooks.py``
            nodes for already-retrieved registered files. Evaluation ablations
            may disable this; the default preserves current retrieval.

    Returns:
        GraphifyRetrieval: Deduplicated hits with provenance.

    Raises:
        GraphifyCliError: Runtime missing or CLI failed.
    """
    require_graphify_runtime(graphify_bin=graphify_bin, graph_paths=graph_paths)
    import time

    started = time.perf_counter()
    collected: list[GraphifyHit] = []
    raw_outputs: list[str] = []
    commands: list[str] = []
    for graph_path in graph_paths:
        args = [
            "query",
            query,
            "--graph",
            str(graph_path),
            "--budget",
            str(budget),
            "--depth",
            str(depth),
        ]
        command = " ".join([str(graphify_bin), *args])
        commands.append(command)
        code, stdout, stderr = _run_cli(graphify_bin, args)
        combined = (stdout + ("\n" + stderr if stderr else "")).strip()
        raw_outputs.append(combined)
        if code == 4:
            continue
        if code not in {0, 3}:
            raise GraphifyCliError(
                f"graphify query failed exit {code} for {graph_path}: {stderr or stdout}"
            )
        query_hits = parse_graphify_stdout(
            stdout, graph_path=graph_path, command=command, origin="query"
        )
        collected.extend(query_hits)

        seed_labels = [hit.label for hit in query_hits if hit.source_file][:3]
        if not expand_affected:
            continue
        for label in seed_labels:
            affected_args = [
                "affected",
                label,
                "--graph",
                str(graph_path),
                "--depth",
                str(depth),
            ]
            affected_cmd = " ".join([str(graphify_bin), *affected_args])
            commands.append(affected_cmd)
            a_code, a_out, a_err = _run_cli(graphify_bin, affected_args)
            raw_outputs.append((a_out + ("\n" + a_err if a_err else "")).strip())
            if a_code in {0, 3, 4}:
                collected.extend(
                    parse_graphify_stdout(
                        a_out,
                        graph_path=graph_path,
                        command=affected_cmd,
                        origin="affected",
                    )
                )
            else:
                raise GraphifyCliError(
                    f"graphify affected failed exit {a_code} for {label}: {a_err or a_out}"
                )

    deduped: list[GraphifyHit] = []
    seen: set[str] = set()
    for hit in collected:
        key = hit.evidence_id
        if key in seen:
            continue
        seen.add(key)
        deduped.append(hit)

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    retrieval = GraphifyRetrieval(
        query=query,
        hits=tuple(deduped),
        raw_outputs=tuple(raw_outputs),
        commands=tuple(commands),
        elapsed_ms=elapsed_ms,
        revision_at=_graph_revision_at(graph_paths),
    )
    if recover_registration:
        return attach_registered_file_evidence(retrieval)
    return retrieval


def _score_hit(hit: GraphifyHit, query_tokens: set[str]) -> float:
    label_tokens = {tok for tok in re.split(r"[^a-z0-9]+", hit.label.lower()) if tok}
    path_tokens = {
        tok for tok in re.split(r"[^a-z0-9]+", hit.source_file.lower()) if tok
    }
    overlap = len(query_tokens & (label_tokens | path_tokens))
    score = float(overlap)
    if hit.is_seed:
        score += 3.0
    if hit.origin == "affected" and hit.relation:
        score += 2.0
    if hit.origin == "registration":
        score += 6.0
    if hit.source_file:
        score += 1.0
    else:
        score -= 2.0
    score -= 0.01 * hit.bfs_index
    return score


def select_graphify_evidence(
    retrieval: GraphifyRetrieval,
    *,
    max_chars: int = 3500,
    max_hits: int = 40,
    per_repo_cap: int = 20,
) -> GraphifyEvidenceSelection:
    """Rank and bound Graphify hits without slicing mid-record.

    Args:
        retrieval (GraphifyRetrieval): Full Graphify retrieval.
        max_chars (int): Maximum formatted evidence characters.
        max_hits (int): Maximum selected hits.
        per_repo_cap (int): Maximum hits retained per repository.

    Returns:
        GraphifyEvidenceSelection: Selected and dropped evidence with reasons.
    """
    query_tokens = {
        tok for tok in re.split(r"[^a-z0-9]+", retrieval.query.lower()) if len(tok) > 2
    }
    ranked = sorted(
        retrieval.hits,
        key=lambda hit: (-_score_hit(hit, query_tokens), hit.evidence_id),
    )
    selected: list[tuple[GraphifyHit, int, float]] = []
    dropped: list[tuple[str, str]] = []
    per_repo: dict[str, int] = {}
    used_chars = len("Graphify code and dependency evidence:\n")
    rank = 0
    for hit in ranked:
        score = _score_hit(hit, query_tokens)
        if len(selected) >= max_hits:
            dropped.append((hit.evidence_id, "max_hits"))
            continue
        repo_count = per_repo.get(hit.repo_id, 0)
        if repo_count >= per_repo_cap:
            dropped.append((hit.evidence_id, "per_repo_cap"))
            continue
        line = _format_hit_line(hit)
        # +1 for newline
        if used_chars + len(line) + 1 > max_chars and selected:
            dropped.append((hit.evidence_id, "max_chars"))
            continue
        if used_chars + len(line) + 1 > max_chars and not selected:
            dropped.append((hit.evidence_id, "max_chars_empty"))
            continue
        used_chars += len(line) + 1
        selected.append((hit, rank, score))
        per_repo[hit.repo_id] = repo_count + 1
        rank += 1
    return GraphifyEvidenceSelection(
        query=retrieval.query,
        selected=tuple(selected),
        dropped=tuple(dropped),
        used_chars=used_chars,
        max_chars=max_chars,
        retrieval=retrieval,
    )


def _format_hit_line(hit: GraphifyHit) -> str:
    loc = f":{hit.location}" if hit.location else ""
    rel = f" rel={hit.relation}" if hit.relation else ""
    return (
        f"- {hit.label} src={hit.source_file}{loc} "
        f"repo={hit.repo_id or 'unknown'} origin={hit.origin}{rel}"
    )


def format_graphify_evidence(
    retrieval: GraphifyRetrieval | GraphifyEvidenceSelection,
) -> str:
    """Format Graphify hits for the impact reasoner.

    Args:
        retrieval (GraphifyRetrieval | GraphifyEvidenceSelection): Evidence.

    Returns:
        str: Provenance-preserving evidence summary.
    """
    if isinstance(retrieval, GraphifyEvidenceSelection):
        hits = retrieval.hits
    else:
        hits = retrieval.hits
    if not hits:
        return "Graphify retrieval: no matching code symbols."
    lines = ["Graphify code and dependency evidence:"]
    for hit in hits:
        lines.append(_format_hit_line(hit))
    return "\n".join(lines)


def merge_graphify_graphs(
    *,
    graph_paths: Sequence[Path],
    output_path: Path,
    graphify_bin: Path,
) -> dict[str, Any]:
    """Merge source-repository graphs with the real Graphify CLI.

    Args:
        graph_paths (Sequence[Path]): Input ``graph.json`` files.
        output_path (Path): Merged graph destination.
        graphify_bin (Path): Graphify executable.

    Returns:
        dict[str, Any]: Merge command metadata.

    Raises:
        GraphifyCliError: Merge failed or produced an empty graph.
    """
    require_graphify_runtime(graphify_bin=graphify_bin, graph_paths=graph_paths)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    args = ["merge-graphs", *[str(path) for path in graph_paths], "--out", str(output_path)]
    code, stdout, stderr = _run_cli(graphify_bin, args)
    if code != 0:
        raise GraphifyCliError(f"graphify merge-graphs failed exit {code}: {stderr or stdout}")
    if not output_path.is_file():
        raise GraphifyCliError(f"merged graph missing: {output_path}")
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    if not payload.get("nodes"):
        raise GraphifyCliError("merged graph is empty")
    return {
        "command": " ".join([str(graphify_bin), *args]),
        "stdout": stdout.strip(),
        "node_count": len(payload.get("nodes") or []),
        "edge_count": len(payload.get("edges") or []),
        "output": str(output_path),
    }


def build_graphify_query(ticket: dict[str, Any]) -> str:
    """Build a Graphify query from a planning ticket.

    Args:
        ticket (dict[str, Any]): Case ticket with title and content.

    Returns:
        str: Title plus a 40-word excerpt, truncated to 240 characters.
    """
    title = str(ticket.get("title") or ticket.get("source_id") or "").strip()
    content = str(ticket.get("content") or ticket.get("description") or "").strip()
    excerpt = " ".join(content.split()[:40])
    query = f"{title} {excerpt}".strip()
    return query[:240] or str(ticket.get("source_id") or "unknown")


def _graph_root(graph_path: Path) -> Path | None:
    root_file = graph_path.parent / ".graphify_root"
    if not root_file.is_file():
        return None
    text = root_file.read_text(encoding="utf-8").strip()
    if not text:
        return None
    return Path(text)


def _registered_relpaths(hooks_text: str) -> set[str]:
    tree = ast.parse(hooks_text)
    registered: set[str] = set()

    def _add(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            rel = value.strip().lstrip("/")
            if rel.startswith("assets/"):
                parts = rel.split("/")
                if len(parts) >= 3 and parts[2] == "js":
                    rel = "public/js/" + "/".join(parts[3:])
            registered.add(rel)
            registered.add(Path(rel).name)
        elif isinstance(value, (list, tuple)):
            for item in value:
                _add(item)
        elif isinstance(value, dict):
            for item in value.values():
                _add(item)

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if not any(name in {"app_include_js", "doctype_js", "doctype_list_js"} for name in names):
            continue
        try:
            _add(ast.literal_eval(node.value))
        except (ValueError, TypeError):
            continue
    return registered


def _source_matches_registration(source_file: str, registered: set[str]) -> bool:
    path = source_file.replace("\\", "/").lstrip("/")
    if not path:
        return False
    if path in registered or Path(path).name in registered:
        return True
    return any(path.endswith("/" + rel) or path.endswith(rel) for rel in registered if "/" in rel)


def _hooks_relpath(graph_path: Path) -> str | None:
    """Return the on-disk app ``hooks.py`` path relative to the graph root.

    Args:
        graph_path (Path): Path to ``graph.json``.

    Returns:
        str | None: Relative hooks path, or ``None`` when the file is absent.
    """
    root = _graph_root(graph_path)
    if root is None:
        return None
    hooks_path = next(
        (
            candidate
            for candidate in (root / "hooks.py", *sorted(root.glob("*/hooks.py")))
            if candidate.is_file()
        ),
        None,
    )
    if hooks_path is None:
        return None
    return hooks_path.relative_to(root).as_posix()


def _hooks_node(graph_path: Path) -> dict[str, Any] | None:
    """Return the app-level hooks.py node from a Graphify graph.

    Matching uses the on-disk registration module path so nested files named
    ``hooks.py`` are ignored.

    Args:
        graph_path (Path): Path to ``graph.json``.

    Returns:
        dict[str, Any] | None: Matching node, or ``None`` when absent.
    """
    payload = json.loads(graph_path.read_text(encoding="utf-8"))
    rel = _hooks_relpath(graph_path)
    if rel is None:
        return None
    for node in payload.get("nodes") or []:
        source = str(node.get("source_file") or "").replace("\\", "/")
        if source == rel or source.endswith("/" + rel):
            label = str(node.get("label") or "")
            if label in {"hooks.py", rel} or label.endswith("/hooks.py"):
                return node
    return None


def attach_registered_file_evidence(retrieval: GraphifyRetrieval) -> GraphifyRetrieval:
    """Add isolated hooks.py nodes when a registered file was already retrieved.

    Graphify AST extraction does not emit Frappe ``doctype_js`` registration
    edges, so ``hooks.py`` stays degree 0 and ticket queries never retrieve it.
    Recovery is limited to graphs whose retrieved files are registered in
    ``hooks.py``. Queries are not rewritten to always include ``hooks.py``.

    Args:
        retrieval (GraphifyRetrieval): Deduplicated Graphify hits.

    Returns:
        GraphifyRetrieval: Retrieval with recovered registration hits appended.
    """
    existing = {hit.evidence_id for hit in retrieval.hits}
    recovered: list[GraphifyHit] = list(retrieval.hits)
    graphs = sorted({hit.graph_path for hit in retrieval.hits if hit.graph_path})
    for graph in graphs:
        graph_path = Path(graph)
        root = _graph_root(graph_path)
        if root is None:
            continue
        hooks_path = next(
            (
                candidate
                for candidate in (root / "hooks.py", *sorted(root.glob("*/hooks.py")))
                if candidate.is_file()
            ),
            None,
        )
        if hooks_path is None:
            continue
        try:
            registered = _registered_relpaths(hooks_path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        graph_hits = [hit for hit in retrieval.hits if hit.graph_path == graph]
        if not any(_source_matches_registration(hit.source_file, registered) for hit in graph_hits):
            continue
        node = _hooks_node(graph_path)
        if node is None:
            continue
        hit = GraphifyHit(
            label=str(node.get("label") or "hooks.py"),
            source_file=str(node.get("source_file") or "hooks.py"),
            location=str(node.get("source_location") or "L1"),
            graph_path=str(graph_path),
            command="registration-recovery",
            repo_id=_repo_id_for_graph(graph_path),
            origin="registration",
            relation="registers",
            is_seed=False,
            bfs_index=0,
        )
        if hit.evidence_id in existing:
            continue
        existing.add(hit.evidence_id)
        recovered.append(hit)
    if len(recovered) == len(retrieval.hits):
        return retrieval
    return GraphifyRetrieval(
        query=retrieval.query,
        hits=tuple(recovered),
        raw_outputs=retrieval.raw_outputs,
        commands=retrieval.commands,
        elapsed_ms=retrieval.elapsed_ms,
        revision_at=retrieval.revision_at,
    )


def merge_graphify_citation_evidence(
    context: CitationContext,
    retrieval: GraphifyRetrieval,
    *,
    revision_at: str,
) -> CitationContext:
    """Index retrieved Graphify IDs so they resolve without supporting Jira kinds.

    Args:
        context (CitationContext): Existing Jira citation index.
        retrieval (GraphifyRetrieval): Retrieved Graphify hits.
        revision_at (str): Revision timestamp at or before the evidence cutoff.

    Returns:
        CitationContext: Context with Graphify evidence IDs indexed and authorized.
    """
    index = dict(context.index)
    authorized = set(context.authorized_artifact_ids)
    for hit in retrieval.hits:
        evidence_id = hit.evidence_id
        index[evidence_id] = EvidenceIndexEntry(
            artifact_id=evidence_id,
            workspace_id=context.workspace_id,
            project_id=context.project_id,
            revision_at=revision_at,
            content=f"{hit.label} {hit.source_file}:{hit.location}".strip(),
            supports_targets=frozenset(),
            supports_kinds=frozenset(),
        )
        authorized.add(evidence_id)
    return CitationContext(
        workspace_id=context.workspace_id,
        project_id=context.project_id,
        evidence_cutoff_at=context.evidence_cutoff_at,
        authorized_artifact_ids=frozenset(authorized),
        index=index,
        identity_resolver=context.identity_resolver,
    )
