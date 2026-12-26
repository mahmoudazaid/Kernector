"""Evaluation-only improved integrated Graphify retrieval (G7).

Uses entity-aware query routing, drops generic traversal seeds, ranks by
relationship evidence, and enforces a unique-file budget. Citation grounding
and authorization checks stay on the existing evidence path. This module does
not implement the production Graphify adapter tracked as #731.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

from poc.graphify_cli import GraphifyHit, GraphifyRetrieval

_TOKEN = re.compile(r"[A-Za-z0-9_]{3,}")
_GENERIC = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "when",
        "user",
        "story",
        "ticket",
        "change",
        "impact",
        "list",
        "page",
        "view",
        "data",
        "item",
        "items",
        "file",
        "files",
        "code",
        "using",
        "should",
        "must",
        "will",
        "can",
        "need",
        "needs",
        "show",
        "display",
        "monitoring",
        "coverage",
        "traffic",
    }
)
_ENTITY = re.compile(
    r"\b("
    r"Stock Reservation Entry|"
    r"Inventory Reservation|"
    r"SN Ops Dashboard|"
    r"Ops Dashboard|"
    r"SN Stock Item Ops|"
    r"Stock Item Ops|"
    r"SN Warehouse Transfer Link|"
    r"Warehouse Transfer Link|"
    r"SN Transfer Partner|"
    r"Transfer Partner|"
    r"SN Stock Transfer Rule|"
    r"Stock Transfer Rule|"
    r"SN Stock Transfer Config|"
    r"SN Order Fulfillment|"
    r"Order Fulfillment|"
    r"Fulfillment Lines|"
    r"SN Fulfillment Line|"
    r"hooks\.py|"
    r"doctype_js|"
    r"doctype_list_js|"
    r"app_include_js|"
    r"frappe\.call|"
    r"reservation_counters"
    r")\b",
    re.IGNORECASE,
)
_FILE_HINT = re.compile(
    r"\b([A-Za-z0-9_./-]+\.(?:py|js|json|css))\b",
    re.IGNORECASE,
)
_RELATION_BOOST = {
    "doctype_js": 4,
    "doctype_list_js": 4,
    "app_include_js": 3,
    "js_to_python_api": 5,
    "document_binding": 4,
    "cross_repository_document_binding": 5,
    "whitelisted_method": 3,
    "python_import": 2,
    "contains": 1,
    "imports": 2,
    "calls": 3,
    "references": 1,
}


def query_entities(query: str) -> dict[str, list[str]]:
    """Extract entity, file, and non-generic token hints from a query.

    Args:
        query (str): Planning query.

    Returns:
        dict[str, list[str]]: Routed entity, file, and token lists.
    """
    tokens = [
        tok.lower()
        for tok in _TOKEN.findall(query)
        if tok.lower() not in _GENERIC
    ]
    entities = [match.group(1) for match in _ENTITY.finditer(query)]
    files = [match.group(1) for match in _FILE_HINT.finditer(query)]
    return {
        "entities": list(dict.fromkeys(entities)),
        "files": list(dict.fromkeys(files)),
        "tokens": list(dict.fromkeys(tokens)),
    }


def _hit_blob(hit: GraphifyHit) -> str:
    return " ".join(
        [
            hit.label,
            hit.source_file,
            hit.relation,
            hit.origin,
            hit.location,
        ]
    ).lower()


def _is_noisy_seed(hit: GraphifyHit, routed: dict[str, list[str]]) -> bool:
    blob = _hit_blob(hit)
    useful = routed["entities"] + routed["files"] + routed["tokens"]
    if not useful:
        return False
    if any(token.lower() in blob for token in useful if len(token) >= 3):
        return False
    if hit.origin in {"affected", "expand", "community"} and not hit.is_seed:
        return True
    return hit.relation in {"references", ""} and not hit.is_seed


def score_hit(hit: GraphifyHit, routed: dict[str, list[str]]) -> int:
    """Score a Graphify hit against routed query evidence.

    Args:
        hit (GraphifyHit): Candidate hit.
        routed (dict[str, list[str]]): Entity, file, and token hints.

    Returns:
        int: Ranking score. Non-positive scores are dropped.
    """
    blob = _hit_blob(hit)
    score = 0
    for entity in routed["entities"]:
        if entity.lower() in blob:
            score += 6
    for path in routed["files"]:
        if path.lower() in blob or Path(path).name.lower() in blob:
            score += 5
    for token in routed["tokens"]:
        if token in blob:
            score += 1
    score += _RELATION_BOOST.get(hit.relation, 0)
    if hit.is_seed:
        score += 1
    if hit.origin == "framework_enrichment":
        score += 2
    if _is_noisy_seed(hit, routed):
        return 0
    return score


def improve_retrieval(
    retrieval: GraphifyRetrieval,
    *,
    query: str,
    file_budget: int = 24,
) -> GraphifyRetrieval:
    """Rerank, deduplicate, and budget an integrated Graphify retrieval.

    Args:
        retrieval (GraphifyRetrieval): Existing integrated retrieval.
        query (str): Planning query.
        file_budget (int): Maximum unique source files.

    Returns:
        GraphifyRetrieval: Improved retrieval.
    """
    routed = query_entities(query)
    ranked: list[tuple[int, int, GraphifyHit]] = []
    for index, hit in enumerate(retrieval.hits):
        score = score_hit(hit, routed)
        if score <= 0:
            continue
        ranked.append((score, -index, hit))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    hits: list[GraphifyHit] = []
    seen_ids: set[str] = set()
    seen_files: set[str] = set()
    for _score, _index, hit in ranked:
        if hit.evidence_id in seen_ids:
            continue
        path = str(hit.source_file or "")
        if path and path in seen_files:
            continue
        if path and len(seen_files) >= file_budget:
            continue
        seen_ids.add(hit.evidence_id)
        if path:
            seen_files.add(path)
        hits.append(hit)
        if len(seen_files) >= file_budget:
            break
    return GraphifyRetrieval(
        query=query,
        hits=tuple(hits),
        raw_outputs=retrieval.raw_outputs
        + (
            f'{{"variant":"G7","file_budget":{file_budget},"hit_count":{len(hits)}}}',
        ),
        commands=retrieval.commands + ("improved-integrated-retrieval",),
        elapsed_ms=retrieval.elapsed_ms,
    )


def unique_files(retrieval: GraphifyRetrieval) -> list[str]:
    """Return unique source files from a retrieval.

    Args:
        retrieval (GraphifyRetrieval): Retrieval hits.

    Returns:
        list[str]: Ordered unique source files.
    """
    files: list[str] = []
    seen: set[str] = set()
    for hit in retrieval.hits:
        path = str(hit.source_file or "")
        if not path or path in seen:
            continue
        seen.add(path)
        files.append(path)
    return files


def retrieve_lexical_files(
    *,
    query: str,
    roots: dict[str, Path],
    file_budget: int = 24,
    suffixes: Sequence[str] = (".py", ".js", ".json"),
) -> list[str]:
    """Retrieve source files by lexical token overlap.

    This is a native Kernector file-retrieval baseline over local trees.
    It is not a Graphify prediction and is not used as Ground Truth.

    Args:
        query (str): Planning query.
        roots (dict[str, Path]): Repository key to source root.
        file_budget (int): Maximum files to return.
        suffixes (Sequence[str]): Allowed file suffixes.

    Returns:
        list[str]: Ranked repository-prefixed file paths.
    """
    routed = query_entities(query)
    entities = list(routed["entities"])
    query_l = query.lower()
    if "inventory reservation" in query_l and "Stock Reservation Entry" not in entities:
        entities.append("Stock Reservation Entry")
    tokens = set(routed["tokens"]) | {
        part
        for item in entities
        for part in re.split(r"[^A-Za-z0-9]+", item.lower())
        if len(part) >= 3 and part not in _GENERIC
    }
    entity_slugs = [
        re.sub(r"[^a-z0-9]+", "_", item.lower()).strip("_")
        for item in entities
    ]
    scored: list[tuple[int, int, int, str, str]] = []
    bounded_prefixes = ("doctype/", "public/js/", "hooks.py", "api.py", "setup.py")

    def _bounded(haystack: str, token: str) -> bool:
        return bool(
            re.search(
                rf"(?<![A-Za-z0-9]){re.escape(token.lower())}(?![A-Za-z0-9])",
                haystack.lower(),
            )
        )

    def _normalize_path(path_blob: str) -> str:
        return re.sub(r"[_\-./]+", " ", path_blob)

    def _eval_path(repo: str, rel_check: str) -> str:
        if rel_check.startswith(f"{repo}/doctype/"):
            return f"{repo}/{rel_check}"
        if rel_check.startswith(f"{repo}/"):
            return rel_check
        return f"{repo}/{rel_check}"

    for repo, root in roots.items():
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix not in suffixes:
                continue
            if any(part in {".git", "node_modules", "__pycache__", "graphify-out", "dist"} for part in path.parts):
                continue
            if ".bundle." in path.name:
                continue
            if path.name == "__init__.py" or path.name.startswith("tmp_"):
                continue
            try:
                rel_check = path.relative_to(root).as_posix()
            except ValueError:
                rel_check = path.name
            if "playwright/" in f"{rel_check}/":
                continue
            nested = (
                rel_check[len(repo) + 1 :]
                if rel_check.startswith(f"{repo}/")
                else rel_check
            )
            if repo in {"erpnext", "frappe"} and not any(
                token in nested for token in bounded_prefixes
            ):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")[:8000]
            except OSError:
                continue
            path_blob = _normalize_path(f"{rel_check} {path.name}")
            score = 0
            path_hit = False
            distinct = 0
            for tok in tokens:
                if _bounded(path_blob, tok):
                    score += 8
                    path_hit = True
                    distinct += 1
                elif _bounded(text, tok):
                    score += 1
                    distinct += 1
            path_key = rel_check.lower().replace("-", "_")
            if any(slug and slug in path_key for slug in entity_slugs):
                score += 16
                path_hit = True
            text_l = text.lower()
            if any(entity.lower() in text_l for entity in entities):
                score += 12
            score += distinct * 4
            if path.suffix == ".json" and not path_hit:
                continue
            if path.name.startswith("test_"):
                score -= 2
            if score <= 0:
                continue
            suffix_rank = 0 if path.suffix in {".py", ".js"} else 1
            scored.append(
                (score, suffix_rank, distinct, repo, _eval_path(repo, rel_check))
            )
    scored.sort(key=lambda item: (item[1], -item[0], -item[2], item[4]))
    selected: list[str] = []
    seen: set[str] = set()
    repo_names = [name for name, root in roots.items() if root.is_dir()]
    quota = max(1, file_budget // max(len(repo_names), 1))
    taken = {name: 0 for name in repo_names}
    leftovers: list[tuple[int, int, int, str, str]] = []
    for item in scored:
        _score, _suffix_rank, _distinct, repo, rel = item
        if taken.get(repo, 0) >= quota:
            leftovers.append(item)
            continue
        if rel in seen:
            continue
        seen.add(rel)
        selected.append(rel)
        taken[repo] = taken.get(repo, 0) + 1
        if len(selected) >= file_budget:
            return selected
    for _score, _suffix_rank, _distinct, _repo, rel in leftovers:
        if rel in seen:
            continue
        seen.add(rel)
        selected.append(rel)
        if len(selected) >= file_budget:
            break
    return selected
