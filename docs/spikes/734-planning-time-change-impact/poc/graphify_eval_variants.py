"""Evaluation-only Graphify retrieval variants G1–G5, G7, and G8.

G1 is the current Graphify baseline. G2 queries ShopNova only as a diagnostic.
G3 queries ShopNova first and expands secondary graphs when project evidence
or query tokens justify it. G4 adds registration recovery of registered files.
G5 combines G3 and G4. G7 applies entity-aware reranking and a file budget to
G5. G8 merges G7 with evaluation-only framework enrichment. ERPNext and Frappe
are never permanently excluded. This module does not implement the production
Graphify adapter tracked as #731.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from poc.graphify_cli import (
    GraphifyHit,
    GraphifyRetrieval,
    _graph_root,
    _registered_relpaths,
    _repo_id_for_graph,
    _source_matches_registration,
    retrieve_graphify_evidence,
)
from poc.graphify_framework_enrichment import merge_enriched_retrieval
from poc.improved_integrated_retrieval import improve_retrieval

_TOKEN = re.compile(r"[A-Za-z0-9_]{3,}")
_JS_FRAMEWORK = re.compile(r"\bfrappe\.(?:call|ui|db|require)|(?:from|import)\s+['\"]frappe")


@dataclass(frozen=True)
class GraphSet:
    """Named Graphify graphs used by evaluation variants."""

    shopnova: Path
    erpnext: Path
    frappe: Path

    def all_graphs(self) -> tuple[Path, Path, Path]:
        """Return ShopNova, ERPNext, and Frappe graphs."""
        return (self.shopnova, self.erpnext, self.frappe)

    def graph_for_repo(self, repo: str) -> Path:
        """Return the graph path for a repository key.

        Args:
            repo (str): ``shopnova``, ``erpnext``, or ``frappe``.

        Returns:
            Path: Graph JSON path.
        """
        return {"shopnova": self.shopnova, "erpnext": self.erpnext, "frappe": self.frappe}[repo]


def query_tokens(query: str) -> set[str]:
    """Tokenize a Graphify query.

    Args:
        query (str): Natural-language query.

    Returns:
        set[str]: Lowercased tokens of length >= 3.
    """
    return {tok.lower() for tok in _TOKEN.findall(query)}


def _hooks_path(graph_path: Path) -> Path | None:
    root = _graph_root(graph_path)
    if root is None:
        return None
    return next(
        (
            candidate
            for candidate in (root / "hooks.py", *sorted(root.glob("*/hooks.py")))
            if candidate.is_file()
        ),
        None,
    )


def registration_catalog(graph_path: Path) -> dict[str, set[str]]:
    """Read ``app_include_js``, ``doctype_js``, and ``doctype_list_js`` registrations.

    Args:
        graph_path (Path): Graph JSON whose ``.graphify_root`` points at source.

    Returns:
        dict[str, set[str]]: Doctype or ``*`` keys mapped to registered paths.
    """
    hooks_path = _hooks_path(graph_path)
    if hooks_path is None:
        return {}
    try:
        tree = ast.parse(hooks_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return {}
    catalog: dict[str, set[str]] = {}

    def _paths(value: object) -> set[str]:
        if isinstance(value, str) and value.strip():
            rel = value.strip().lstrip("/")
            if rel.startswith("assets/"):
                parts = rel.split("/")
                if len(parts) >= 3 and parts[2] == "js":
                    rel = "public/js/" + "/".join(parts[3:])
            return {rel, Path(rel).name}
        if isinstance(value, (list, tuple)):
            out: set[str] = set()
            for item in value:
                out |= _paths(item)
            return out
        if isinstance(value, dict):
            out: set[str] = set()
            for item in value.values():
                out |= _paths(item)
            return out
        return set()

    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        if not any(name in {"app_include_js", "doctype_js", "doctype_list_js"} for name in names):
            continue
        try:
            literal = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            continue
        if isinstance(literal, dict):
            for key, value in literal.items():
                catalog.setdefault(str(key), set()).update(_paths(value))
        else:
            catalog.setdefault("*", set()).update(_paths(literal))
    return catalog


def _doctype_matches_query(doctype: str, tokens: set[str]) -> bool:
    name_tokens = {tok.lower() for tok in _TOKEN.findall(doctype)}
    overlap = name_tokens & tokens
    return bool(name_tokens) and (name_tokens <= tokens or len(overlap) >= 2)


def should_expand_secondary(
    *,
    query: str,
    primary: GraphifyRetrieval,
    graphs: GraphSet,
) -> dict[str, bool]:
    """Decide selective ERPNext/Frappe expansion after ShopNova-first retrieval.

    Expansion is allowed when the primary graph is empty, the query names a
    framework repository, ShopNova JS consumers were retrieved, registration
    recovered ``hooks.py``, or query tokens match a registered doctype. This
    policy is frozen for held-out scoring and does not drop secondary graphs
    permanently.

    Args:
        query (str): Graphify query.
        primary (GraphifyRetrieval): ShopNova-only retrieval.
        graphs (GraphSet): Available graphs.

    Returns:
        dict[str, bool]: Whether to query ``erpnext`` and ``frappe``.
    """
    tokens = query_tokens(query)
    lowered = query.lower()
    shopnova_js = [
        hit
        for hit in primary.hits
        if hit.source_file.endswith(".js") and "shopnova" in (hit.repo_id or "")
    ]
    recovered_hooks = any(hit.origin == "registration" for hit in primary.hits)
    catalogs = [
        registration_catalog(graphs.shopnova),
        registration_catalog(graphs.erpnext),
        registration_catalog(graphs.frappe),
    ]
    doctype_hit = any(
        _doctype_matches_query(name, tokens)
        for catalog in catalogs
        for name in catalog
        if name != "*"
    )
    framework_call = False
    for hit in shopnova_js:
        root = _graph_root(Path(hit.graph_path) if hit.graph_path else graphs.shopnova)
        if root is None:
            continue
        candidate = root / hit.source_file
        if not candidate.is_file():
            matches = list(root.rglob(Path(hit.source_file).name))
            candidate = matches[0] if matches else candidate
        try:
            text = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _JS_FRAMEWORK.search(text):
            framework_call = True
            break
    expand_erpnext = (
        (not primary.hits)
        or "erpnext" in lowered
        or recovered_hooks
        or bool(shopnova_js)
        or doctype_hit
        or framework_call
    )
    expand_frappe = (
        (not primary.hits)
        or "frappe" in lowered
        or framework_call
        or (expand_erpnext and bool(shopnova_js))
    )
    return {"erpnext": expand_erpnext, "frappe": expand_frappe}


def _hit_from_source(graph_path: Path, source_file: str, *, relation: str) -> GraphifyHit:
    return GraphifyHit(
        label=Path(source_file).name,
        source_file=source_file,
        location="L1",
        graph_path=str(graph_path),
        command="registration-file-recovery",
        repo_id=_repo_id_for_graph(graph_path),
        origin="registration",
        relation=relation,
        is_seed=False,
        bfs_index=0,
    )


def recover_registered_files(
    retrieval: GraphifyRetrieval,
    *,
    query: str,
    graph_paths: Sequence[Path],
) -> GraphifyRetrieval:
    """Recover registered JS/Python files when query tokens match a doctype.

    G1 already attaches isolated ``hooks.py`` nodes. This extra step also
    retrieves the registered client files named by ``doctype_js``,
    ``doctype_list_js``, and ``app_include_js`` when the query names that
    doctype or an already-retrieved file is registered.

    Args:
        retrieval (GraphifyRetrieval): Retrieval after baseline recovery.
        query (str): Graphify query.
        graph_paths (Sequence[Path]): Graphs eligible for recovery.

    Returns:
        GraphifyRetrieval: Retrieval with recovered registered files.
    """
    tokens = query_tokens(query)
    existing_ids = {hit.evidence_id for hit in retrieval.hits}
    existing_files = {hit.source_file.replace("\\", "/") for hit in retrieval.hits if hit.source_file}
    recovered = list(retrieval.hits)
    for graph_path in graph_paths:
        catalog = registration_catalog(graph_path)
        if not catalog:
            continue
        hooks_path = _hooks_path(graph_path)
        registered: set[str] = set()
        if hooks_path is not None:
            try:
                registered = _registered_relpaths(hooks_path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                registered = set()
        root = _graph_root(graph_path)
        wanted: set[str] = set()
        graph_hits = [hit for hit in retrieval.hits if hit.graph_path == str(graph_path)]
        already_registered = any(
            _source_matches_registration(hit.source_file, registered) for hit in graph_hits
        )
        for name, paths in catalog.items():
            if name == "*":
                if already_registered or any(tok in tokens for tok in ("app", "include", "hooks")):
                    wanted |= paths
                continue
            if _doctype_matches_query(name, tokens) or already_registered:
                wanted |= paths
        for rel in sorted(wanted):
            source_file = rel
            if root is not None:
                direct = root / rel
                if not direct.is_file():
                    matches = [
                        path
                        for path in root.rglob(Path(rel).name)
                        if path.is_file() and path.suffix in {".js", ".py"}
                    ]
                    if matches:
                        source_file = matches[0].relative_to(root).as_posix()
                elif direct.is_file():
                    source_file = direct.relative_to(root).as_posix()
            normalized = source_file.replace("\\", "/")
            if any(normalized.endswith(existing) or existing.endswith(normalized) for existing in existing_files):
                continue
            hit = _hit_from_source(graph_path, source_file, relation="registers")
            if hit.evidence_id in existing_ids:
                continue
            existing_ids.add(hit.evidence_id)
            existing_files.add(normalized)
            recovered.append(hit)
    if len(recovered) == len(retrieval.hits):
        return retrieval
    return GraphifyRetrieval(
        query=retrieval.query,
        hits=tuple(recovered),
        raw_outputs=retrieval.raw_outputs,
        commands=retrieval.commands,
        elapsed_ms=retrieval.elapsed_ms,
    )


def _merge_retrievals(query: str, parts: Sequence[GraphifyRetrieval]) -> GraphifyRetrieval:
    hits: list[GraphifyHit] = []
    seen: set[str] = set()
    raw: list[str] = []
    commands: list[str] = []
    elapsed = 0.0
    for part in parts:
        elapsed += part.elapsed_ms
        raw.extend(part.raw_outputs)
        commands.extend(part.commands)
        for hit in part.hits:
            if hit.evidence_id in seen:
                continue
            seen.add(hit.evidence_id)
            hits.append(hit)
    return GraphifyRetrieval(
        query=query,
        hits=tuple(hits),
        raw_outputs=tuple(raw),
        commands=tuple(commands),
        elapsed_ms=elapsed,
    )


def retrieve_variant(
    *,
    variant: str,
    query: str,
    graphs: GraphSet,
    graphify_bin: Path,
    budget: int = 1200,
    depth: int = 2,
    framework_index: dict[str, object] | None = None,
    file_budget: int = 24,
) -> tuple[GraphifyRetrieval, dict[str, object]]:
    """Run one evaluation Graphify variant.

    Args:
        variant (str): ``G1``, ``G2``, ``G3``, ``G4``, ``G5``, ``G7``, or ``G8``.
        query (str): Graphify query.
        graphs (GraphSet): Available source graphs.
        graphify_bin (Path): Graphify executable.
        budget (int): CLI token budget.
        depth (int): Traversal depth.
        framework_index (dict[str, object] | None): Enrichment index for G8.
        file_budget (int): Unique-file cap for G7 and G8.

    Returns:
        tuple[GraphifyRetrieval, dict[str, object]]: Retrieval and expansion metadata.

    Raises:
        ValueError: Unknown variant, or G8 without a framework index.
    """
    meta: dict[str, object] = {"variant": variant, "expanded": []}
    if variant == "G1":
        retrieval = retrieve_graphify_evidence(
            query=query,
            graph_paths=graphs.all_graphs(),
            graphify_bin=graphify_bin,
            budget=budget,
            depth=depth,
            expand_affected=True,
            recover_registration=True,
        )
        meta["expanded"] = ["shopnova", "erpnext", "frappe"]
        return retrieval, meta
    if variant == "G2":
        retrieval = retrieve_graphify_evidence(
            query=query,
            graph_paths=(graphs.shopnova,),
            graphify_bin=graphify_bin,
            budget=budget,
            depth=depth,
            expand_affected=True,
            recover_registration=True,
        )
        meta["expanded"] = ["shopnova"]
        meta["diagnostic_only"] = True
        return retrieval, meta
    if variant in {"G3", "G5"}:
        primary = retrieve_graphify_evidence(
            query=query,
            graph_paths=(graphs.shopnova,),
            graphify_bin=graphify_bin,
            budget=budget,
            depth=depth,
            expand_affected=True,
            recover_registration=True,
        )
        decision = should_expand_secondary(query=query, primary=primary, graphs=graphs)
        parts = [primary]
        expanded = ["shopnova"]
        for repo in ("erpnext", "frappe"):
            if decision[repo]:
                parts.append(
                    retrieve_graphify_evidence(
                        query=query,
                        graph_paths=(graphs.graph_for_repo(repo),),
                        graphify_bin=graphify_bin,
                        budget=budget,
                        depth=depth,
                        expand_affected=True,
                        recover_registration=True,
                    )
                )
                expanded.append(repo)
        retrieval = _merge_retrievals(query, parts)
        meta["expanded"] = expanded
        meta["expansion_decision"] = decision
        if variant == "G5":
            retrieval = recover_registered_files(
                retrieval, query=query, graph_paths=[graphs.graph_for_repo(name) for name in expanded]
            )
            meta["registration_file_recovery"] = True
        return retrieval, meta
    if variant == "G4":
        retrieval = retrieve_graphify_evidence(
            query=query,
            graph_paths=graphs.all_graphs(),
            graphify_bin=graphify_bin,
            budget=budget,
            depth=depth,
            expand_affected=True,
            recover_registration=True,
        )
        retrieval = recover_registered_files(retrieval, query=query, graph_paths=graphs.all_graphs())
        meta["expanded"] = ["shopnova", "erpnext", "frappe"]
        meta["registration_file_recovery"] = True
        return retrieval, meta
    if variant in {"G7", "G8"}:
        base, base_meta = retrieve_variant(
            variant="G5",
            query=query,
            graphs=graphs,
            graphify_bin=graphify_bin,
            budget=budget,
            depth=depth,
        )
        retrieval = improve_retrieval(base, query=query, file_budget=file_budget)
        meta.update(base_meta)
        meta["variant"] = variant
        meta["improved_integrated"] = True
        meta["file_budget"] = file_budget
        if variant == "G8":
            if not framework_index:
                raise ValueError("G8 requires a framework enrichment index")
            retrieval = merge_enriched_retrieval(
                retrieval,
                query=query,
                index=framework_index,
                file_budget=file_budget,
            )
            meta["framework_enriched"] = True
            meta["official_native_graphify"] = False
        return retrieval, meta
    raise ValueError(f"unknown Graphify variant: {variant}")
