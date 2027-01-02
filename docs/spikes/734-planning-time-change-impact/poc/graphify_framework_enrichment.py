"""Evaluation-only Frappe framework relationship recovery.

Official native Graphify graphs stay unchanged. Recovered edges come from
actual hooks, imports, registered handlers, whitelisted methods, and source
files. Semantic relationships are not inferred. This module does not
implement the production Graphify adapter tracked as #731.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from poc.graphify_cli import GraphifyHit, GraphifyRetrieval

_JS_CALL = re.compile(
    r"""(?:frappe\.call\(\s*\{[^}]*method\s*:\s*|frappe\.call\(\s*)['"](?P<method>[^'"]+)['"]""",
    re.DOTALL,
)
_JS_CALL_SIMPLE = re.compile(r"""frappe\.call\(\s*['"](?P<method>[^'"]+)['"]""")
_FORM_ON = re.compile(
    r"""frappe\.ui\.form\.on\(\s*['"](?P<doctype>[^'"]+)['"]"""
)
_LISTVIEW = re.compile(
    r"""frappe\.listview_settings\s*\[\s*['"](?P<doctype>[^'"]+)['"]\s*\]"""
)
_WHITELIST = re.compile(r"@frappe\.whitelist")
_PY_IMPORT = re.compile(r"^\s*(?:from|import)\s+([A-Za-z0-9_.]+)", re.MULTILINE)
_HOOK_KEYS = (
    "app_include_js",
    "app_include_css",
    "doctype_js",
    "doctype_list_js",
    "after_install",
    "after_migrate",
    "doc_events",
    "override_doctype_class",
    "override_whitelisted_methods",
)


@dataclass(frozen=True)
class FrameworkEdge:
    """One deterministically recovered framework relationship."""

    source_file: str
    target_file: str
    relationship: str
    source_line: int | None
    target_line: int | None
    source_symbol: str
    target_symbol: str
    repository: str
    provenance: str
    confidence: str

    def as_record(self) -> dict[str, Any]:
        """Return a JSON-serializable edge record."""
        return {
            "source_file": self.source_file,
            "target_file": self.target_file,
            "relationship": self.relationship,
            "source_line": self.source_line,
            "target_line": self.target_line,
            "source_symbol": self.source_symbol,
            "target_symbol": self.target_symbol,
            "repository": self.repository,
            "provenance": self.provenance,
            "confidence": self.confidence,
        }


def _rel(root: Path, path: Path, repo: str) -> str:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        relative = path.name
    if relative.startswith(f"{repo}/"):
        return relative
    return f"{repo}/{relative}"


def _canon_asset(value: str) -> str:
    rel = value.strip().lstrip("/")
    if rel.startswith("assets/"):
        parts = rel.split("/")
        if len(parts) >= 3 and parts[2] == "js":
            return "public/js/" + "/".join(parts[3:])
        if len(parts) >= 3 and parts[2] == "css":
            return "public/css/" + "/".join(parts[3:])
    return rel


def _resolve_app_file(root: Path, rel: str, repo: str) -> Path | None:
    """Resolve a hook-relative file against an app or package root.

    Args:
        root (Path): App root or repository checkout root.
        rel (str): Hook or asset path.
        repo (str): Repository/package key.

    Returns:
        Path | None: Existing file, or ``None`` when unresolved.
    """
    canon = _canon_asset(rel)
    for candidate in (root / canon, root / repo / canon):
        if candidate.is_file():
            return candidate
    matches = [
        match
        for match in sorted(root.glob(f"**/{Path(canon).name}"))
        if match.is_file() and match.as_posix().endswith(canon)
    ]
    return matches[0] if matches else None


def _hooks_file(root: Path) -> Path | None:
    return next(
        (
            candidate
            for candidate in (root / "hooks.py", *sorted(root.glob("*/hooks.py")))
            if candidate.is_file()
        ),
        None,
    )


def _package_file(root: Path, dotted: str) -> Path | None:
    parts = dotted.strip().split(".")
    if len(parts) < 2:
        return None
    module = root.joinpath(*parts[:-1]).with_suffix(".py")
    if module.is_file():
        return module
    package = root.joinpath(*parts[:-1], "__init__.py")
    if package.is_file():
        return package
    if len(parts) > 2:
        nested = root.joinpath(*parts[1:-1]).with_suffix(".py")
        if nested.is_file():
            return nested
        nested_pkg = root.joinpath(*parts[1:-1], "__init__.py")
        if nested_pkg.is_file():
            return nested_pkg
    return None


def _doctype_files(root: Path, doctype: str) -> list[Path]:
    slug = doctype.strip().lower().replace(" ", "_")
    matches: list[Path] = []
    for pattern in (f"**/doctype/{slug}/{slug}.py", f"**/doctype/{slug}/{slug}.json"):
        matches.extend(sorted(root.glob(pattern)))
    return matches


def _line_of(text: str, needle: str) -> int | None:
    for index, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return index
    return None


def _literal(node: ast.AST) -> Any:
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError):
        return None


def _collect_strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str) and value.strip():
        found.append(value.strip())
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.extend(_collect_strings(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_collect_strings(item))
    return found


def parse_hooks_edges(root: Path, *, repo: str) -> list[FrameworkEdge]:
    """Recover hook registration edges from an app ``hooks.py``.

    Args:
        root (Path): App root containing ``hooks.py``.
        repo (str): Repository key such as ``shopnova``.

    Returns:
        list[FrameworkEdge]: Deterministic registration edges.
    """
    hooks = _hooks_file(root)
    if hooks is None:
        return []
    text = hooks.read_text(encoding="utf-8")
    tree = ast.parse(text)
    source = _rel(root, hooks, repo)
    edges: list[FrameworkEdge] = []
    assignments: dict[str, Any] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in _HOOK_KEYS:
                assignments[target.id] = _literal(node.value)

    def add_file(rel: str, relationship: str, symbol: str) -> None:
        canon = _canon_asset(rel)
        candidate = _resolve_app_file(root, rel, repo)
        target = _rel(root, candidate, repo) if candidate is not None else f"{repo}/{canon}"
        edges.append(
            FrameworkEdge(
                source_file=source,
                target_file=target,
                relationship=relationship,
                source_line=_line_of(text, rel) or _line_of(text, canon),
                target_line=1 if candidate is not None else None,
                source_symbol="hooks.py",
                target_symbol=symbol,
                repository=repo,
                provenance="hooks.py-registration",
                confidence="confirmed" if candidate is not None else "uncertain",
            )
        )

    for rel in _collect_strings(assignments.get("app_include_js")):
        add_file(rel, "app_include_js", Path(_canon_asset(rel)).name)
    for rel in _collect_strings(assignments.get("app_include_css")):
        add_file(rel, "app_include_css", Path(_canon_asset(rel)).name)
    for key, relationship in (("doctype_js", "doctype_js"), ("doctype_list_js", "doctype_list_js")):
        mapping = assignments.get(key)
        if not isinstance(mapping, dict):
            continue
        for doctype, rel in mapping.items():
            for path in _collect_strings(rel):
                add_file(path, relationship, str(doctype))
                resolved = _resolve_app_file(root, path, repo)
                source_js = (
                    _rel(root, resolved, repo)
                    if resolved is not None
                    else f"{repo}/{_canon_asset(path)}"
                )
                js_text = (
                    resolved.read_text(encoding="utf-8") if resolved is not None else ""
                )
                for doctype_file in _doctype_files(root, str(doctype)):
                    edges.append(
                        FrameworkEdge(
                            source_file=source_js,
                            target_file=_rel(root, doctype_file, repo),
                            relationship="document_binding",
                            source_line=_line_of(js_text, str(doctype)),
                            target_line=1,
                            source_symbol=Path(source_js).name,
                            target_symbol=str(doctype),
                            repository=repo,
                            provenance="doctype-registration",
                            confidence="confirmed" if resolved is not None else "uncertain",
                        )
                    )
    for key in ("doc_events", "override_doctype_class", "override_whitelisted_methods"):
        mapping = assignments.get(key)
        if not isinstance(mapping, dict):
            continue
        for owner, value in mapping.items():
            for dotted in _collect_strings(value):
                target = _package_file(root, dotted) or _package_file(
                    root, dotted.rsplit(".", 1)[0] if "." in dotted else dotted
                )
                edges.append(
                    FrameworkEdge(
                        source_file=source,
                        target_file=(
                            _rel(root, target, repo)
                            if target is not None
                            else dotted
                        ),
                        relationship=key,
                        source_line=_line_of(text, dotted) or _line_of(text, key),
                        target_line=1 if target is not None else None,
                        source_symbol=str(owner),
                        target_symbol=dotted,
                        repository=repo,
                        provenance="hooks.py-registration",
                        confidence="confirmed" if target is not None else "uncertain",
                    )
                )
    for key, relationship in (("after_install", "after_install"), ("after_migrate", "after_migrate")):
        value = assignments.get(key)
        if not isinstance(value, str):
            continue
        target = _package_file(root, value)
        if target is None:
            continue
        edges.append(
            FrameworkEdge(
                source_file=source,
                target_file=_rel(root, target, repo),
                relationship=relationship,
                source_line=_line_of(text, value),
                target_line=_line_of(target.read_text(encoding="utf-8"), value.rsplit(".", 1)[-1]),
                source_symbol="hooks.py",
                target_symbol=value,
                repository=repo,
                provenance="hooks.py-lifecycle",
                confidence="confirmed",
            )
        )
    return edges


def _resolve_python_method(root: Path, method: str, *, repo: str) -> tuple[str, int | None, str] | None:
    parts = method.split(".")
    if len(parts) < 2:
        return None
    func = parts[-1]
    module_path = root.joinpath(*parts[:-1]).with_suffix(".py")
    if not module_path.is_file() and parts[0] != repo:
        module_path = root.joinpath(repo, *parts[1:-1]).with_suffix(".py")
    if not module_path.is_file():
        nested = root / repo / Path(*parts[1:-1]).with_suffix(".py") if len(parts) > 2 else root / repo / f"{parts[0]}.py"
        if nested.is_file():
            module_path = nested
    if not module_path.is_file():
        return None
    text = module_path.read_text(encoding="utf-8")
    return _rel(root, module_path, repo), _line_of(text, f"def {func}"), func


def parse_js_python_edges(root: Path, *, repo: str) -> list[FrameworkEdge]:
    """Recover JS-to-Python API and Document binding edges.

    Args:
        root (Path): App root.
        repo (str): Repository key.

    Returns:
        list[FrameworkEdge]: Deterministic client-to-server edges.
    """
    edges: list[FrameworkEdge] = []
    for path in sorted(root.glob("**/public/js/*.js")):
        text = path.read_text(encoding="utf-8")
        source = _rel(root, path, repo)
        methods = {
            match.group("method")
            for match in list(_JS_CALL.finditer(text)) + list(_JS_CALL_SIMPLE.finditer(text))
        }
        for method in sorted(methods):
            resolved = _resolve_python_method(root, method, repo=repo)
            if resolved is None:
                edges.append(
                    FrameworkEdge(
                        source_file=source,
                        target_file=method,
                        relationship="js_to_python_api",
                        source_line=_line_of(text, method),
                        target_line=None,
                        source_symbol=path.name,
                        target_symbol=method,
                        repository=repo,
                        provenance="frappe.call",
                        confidence="uncertain",
                    )
                )
                continue
            target_file, target_line, symbol = resolved
            edges.append(
                FrameworkEdge(
                    source_file=source,
                    target_file=target_file,
                    relationship="js_to_python_api",
                    source_line=_line_of(text, method),
                    target_line=target_line,
                    source_symbol=path.name,
                    target_symbol=symbol,
                    repository=repo,
                    provenance="frappe.call",
                    confidence="confirmed",
                )
            )
        doctypes = {match.group("doctype") for match in _FORM_ON.finditer(text)}
        doctypes.update(match.group("doctype") for match in _LISTVIEW.finditer(text))
        for doctype in sorted(doctypes):
            for doctype_file in _doctype_files(root, doctype):
                edges.append(
                    FrameworkEdge(
                        source_file=source,
                        target_file=_rel(root, doctype_file, repo),
                        relationship="document_binding",
                        source_line=_line_of(text, doctype),
                        target_line=1,
                        source_symbol=path.name,
                        target_symbol=doctype,
                        repository=repo,
                        provenance="frappe-form-or-listview",
                        confidence="confirmed",
                    )
                )
    return edges


def parse_whitelist_edges(root: Path, *, repo: str) -> list[FrameworkEdge]:
    """Record whitelisted Python methods as confirmed API surfaces.

    Args:
        root (Path): App root.
        repo (str): Repository key.

    Returns:
        list[FrameworkEdge]: Whitelist edges from Python files.
    """
    edges: list[FrameworkEdge] = []
    for path in sorted(root.glob("**/*.py")):
        if path.name == "hooks.py":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not _WHITELIST.search(text):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        source = _rel(root, path, repo)
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if not any(
                (isinstance(dec, ast.Attribute) and dec.attr == "whitelist")
                or (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "whitelist"
                )
                for dec in node.decorator_list
            ):
                continue
            edges.append(
                FrameworkEdge(
                    source_file=source,
                    target_file=source,
                    relationship="whitelisted_method",
                    source_line=node.lineno,
                    target_line=node.lineno,
                    source_symbol=node.name,
                    target_symbol=node.name,
                    repository=repo,
                    provenance="frappe.whitelist",
                    confidence="confirmed",
                )
            )
    return edges


def parse_whitelist_edges_for_files(
    root: Path, *, repo: str, names: Sequence[str]
) -> list[FrameworkEdge]:
    """Record whitelist edges from a bounded file-name set.

    Args:
        root (Path): App root.
        repo (str): Repository key.
        names (Sequence[str]): File names to inspect.

    Returns:
        list[FrameworkEdge]: Whitelist edges from matching files.
    """
    edges: list[FrameworkEdge] = []
    wanted = {name for name in names}
    for path in sorted(root.glob("**/*.py")):
        if path.name not in wanted:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not _WHITELIST.search(text):
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        source = _rel(root, path, repo)
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if not any(
                (isinstance(dec, ast.Attribute) and dec.attr == "whitelist")
                or (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr == "whitelist"
                )
                for dec in node.decorator_list
            ):
                continue
            edges.append(
                FrameworkEdge(
                    source_file=source,
                    target_file=source,
                    relationship="whitelisted_method",
                    source_line=node.lineno,
                    target_line=node.lineno,
                    source_symbol=node.name,
                    target_symbol=node.name,
                    repository=repo,
                    provenance="frappe.whitelist",
                    confidence="confirmed",
                )
            )
    return edges


def parse_python_import_edges(root: Path, *, repo: str) -> list[FrameworkEdge]:
    """Recover intra-app Python import edges.

    Args:
        root (Path): App root.
        repo (str): Repository key.

    Returns:
        list[FrameworkEdge]: Confirmed import edges.
    """
    edges: list[FrameworkEdge] = []
    for path in sorted(root.glob("**/*.py")):
        text = path.read_text(encoding="utf-8", errors="replace")
        source = _rel(root, path, repo)
        for match in _PY_IMPORT.finditer(text):
            dotted = match.group(1)
            if not dotted.startswith(repo):
                continue
            target = _package_file(root, dotted + ".x") or _package_file(root, dotted)
            if target is None:
                module = root.joinpath(*dotted.split(".")).with_suffix(".py")
                if module.is_file():
                    target = module
            if target is None or target == path:
                continue
            edges.append(
                FrameworkEdge(
                    source_file=source,
                    target_file=_rel(root, target, repo),
                    relationship="python_import",
                    source_line=_line_of(text, dotted),
                    target_line=1,
                    source_symbol=path.name,
                    target_symbol=dotted,
                    repository=repo,
                    provenance="python-import",
                    confidence="confirmed",
                )
            )
    return edges


def parse_cross_repo_document_bindings(
    *,
    shopnova_root: Path,
    erpnext_root: Path,
    frappe_root: Path,
) -> list[FrameworkEdge]:
    """Bind ShopNova JS Document names to ERPNext or Frappe doctype files.

    Args:
        shopnova_root (Path): ShopNova app root.
        erpnext_root (Path): ERPNext app root.
        frappe_root (Path): Frappe app root.

    Returns:
        list[FrameworkEdge]: Cross-repository Document binding edges.
    """
    edges: list[FrameworkEdge] = []
    for path in sorted(shopnova_root.glob("**/public/js/*.js")):
        text = path.read_text(encoding="utf-8")
        doctypes = {match.group("doctype") for match in _FORM_ON.finditer(text)}
        doctypes.update(match.group("doctype") for match in _LISTVIEW.finditer(text))
        for doctype in sorted(doctypes):
            for repo, root in (("erpnext", erpnext_root), ("frappe", frappe_root)):
                for doctype_file in _doctype_files(root, doctype):
                    edges.append(
                        FrameworkEdge(
                            source_file=_rel(shopnova_root, path, "shopnova"),
                            target_file=_rel(root, doctype_file, repo),
                            relationship="cross_repository_document_binding",
                            source_line=_line_of(text, doctype),
                            target_line=1,
                            source_symbol=path.name,
                            target_symbol=doctype,
                            repository="shopnova",
                            provenance="cross-repo-doctype-name",
                            confidence="confirmed",
                        )
                    )
    return edges


def build_framework_index(roots: dict[str, Path]) -> dict[str, Any]:
    """Build a framework enrichment index from local source roots.

    Args:
        roots (dict[str, Path]): Repository key to local source root.

    Returns:
        dict[str, Any]: Edges, files, and provenance metadata.
    """
    edges: list[FrameworkEdge] = []
    for repo, root in roots.items():
        if not root.is_dir():
            continue
        edges.extend(parse_hooks_edges(root, repo=repo))
        edges.extend(parse_js_python_edges(root, repo=repo))
        if repo == "shopnova":
            edges.extend(parse_whitelist_edges(root, repo=repo))
            edges.extend(parse_python_import_edges(root, repo=repo))
        else:
            edges.extend(parse_whitelist_edges_for_files(root, repo=repo, names=("api.py",)))
    shopnova = roots.get("shopnova")
    erpnext = roots.get("erpnext")
    frappe = roots.get("frappe")
    if shopnova and erpnext and frappe:
        edges.extend(
            parse_cross_repo_document_bindings(
                shopnova_root=shopnova,
                erpnext_root=erpnext,
                frappe_root=frappe,
            )
        )
    unique: dict[tuple[str, str, str, str], FrameworkEdge] = {}
    for edge in edges:
        unique[(edge.source_file, edge.target_file, edge.relationship, edge.target_symbol)] = edge
    records = [edge.as_record() for edge in unique.values()]
    files = sorted(
        {edge["source_file"] for edge in records} | {edge["target_file"] for edge in records}
    )
    return {
        "variant": "framework_enriched_graphify",
        "official_native_graphify": False,
        "production_graphify_implemented": False,
        "edge_count": len(records),
        "confirmed_edge_count": sum(1 for edge in records if edge["confidence"] == "confirmed"),
        "files": files,
        "edges": sorted(
            records,
            key=lambda item: (
                item["source_file"],
                item["target_file"],
                item["relationship"],
            ),
        ),
    }


def required_shopnova_relationships(index: dict[str, Any]) -> dict[str, bool]:
    """Check measured ShopNova framework relationships against the index.

    Args:
        index (dict[str, Any]): Framework enrichment index.

    Returns:
        dict[str, bool]: Coverage of required relationship families.
    """
    edges = index.get("edges") or []

    def has(relationship: str, source_end: str, target_end: str) -> bool:
        return any(
            edge.get("relationship") == relationship
            and str(edge.get("source_file") or "").endswith(source_end)
            and str(edge.get("target_file") or "").endswith(target_end)
            for edge in edges
        )

    return {
        "hooks_app_include_js": has("app_include_js", "shopnova/hooks.py", "shopnova/public/js/shopnova.js"),
        "hooks_doctype_list_js": has(
            "doctype_list_js", "shopnova/hooks.py", "shopnova/public/js/sre_list.js"
        ),
        "hooks_doctype_js": has(
            "doctype_js", "shopnova/hooks.py", "shopnova/public/js/ops_dashboard.js"
        ),
        "js_to_python_api": has(
            "js_to_python_api", "shopnova/public/js/sre_list.js", "shopnova/api.py"
        ),
        "cross_repo_sre_binding": any(
            edge.get("relationship") == "cross_repository_document_binding"
            and str(edge.get("target_file") or "").endswith(
                "stock_reservation_entry.py"
            )
            for edge in edges
        ),
        "after_install": has("after_install", "shopnova/hooks.py", "shopnova/setup.py"),
        "whitelisted_reservation_counters": any(
            edge.get("relationship") == "whitelisted_method"
            and edge.get("source_symbol") == "reservation_counters"
            for edge in edges
        ),
    }


def _tokens(query: str) -> set[str]:
    return {tok.lower() for tok in re.findall(r"[A-Za-z0-9_]{3,}", query)}


def retrieve_enriched(
    *,
    query: str,
    index: dict[str, Any],
    seed_files: Sequence[str] | None = None,
    file_budget: int = 24,
) -> GraphifyRetrieval:
    """Retrieve framework-enriched files for a query.

    Args:
        query (str): Planning query.
        index (dict[str, Any]): Framework enrichment index.
        seed_files (Sequence[str] | None): Optional official Graphify files.
        file_budget (int): Maximum unique files to return.

    Returns:
        GraphifyRetrieval: Ranked framework-enriched hits.
    """
    tokens = _tokens(query)
    seed = {item.replace("\\", "/") for item in (seed_files or [])}
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for edge in index.get("edges") or []:
        blob = " ".join(
            str(edge.get(key) or "")
            for key in (
                "source_file",
                "target_file",
                "relationship",
                "source_symbol",
                "target_symbol",
            )
        ).lower()
        score = sum(1 for tok in tokens if tok in blob)
        if edge.get("source_file") in seed or edge.get("target_file") in seed:
            score += 3
        if edge.get("confidence") == "confirmed":
            score += 1
        if score <= 0:
            continue
        scored.append((score, str(edge.get("target_file") or ""), edge))
    scored.sort(key=lambda item: (-item[0], item[1]))
    hits: list[GraphifyHit] = []
    seen: set[str] = set()
    for score, _target, edge in scored:
        for path, loc, label in (
            (edge.get("source_file"), edge.get("source_line"), edge.get("source_symbol")),
            (edge.get("target_file"), edge.get("target_line"), edge.get("target_symbol")),
        ):
            file_path = str(path or "")
            if not file_path or file_path in seen or len(seen) >= file_budget:
                continue
            if "/" not in file_path:
                continue
            seen.add(file_path)
            repo = file_path.split("/", 1)[0]
            hits.append(
                GraphifyHit(
                    label=str(label or Path(file_path).name),
                    source_file=file_path,
                    location=f"L{loc}" if loc else "",
                    graph_path="framework_enrichment",
                    command="framework-enrichment",
                    repo_id=repo,
                    origin="framework_enrichment",
                    relation=str(edge.get("relationship") or ""),
                    is_seed=file_path in seed,
                    bfs_index=len(hits),
                )
            )
    return GraphifyRetrieval(
        query=query,
        hits=tuple(hits),
        raw_outputs=(json.dumps({"hit_count": len(hits), "file_budget": file_budget}),),
        commands=("framework-enrichment",),
        elapsed_ms=0.0,
    )


def merge_enriched_retrieval(
    retrieval: GraphifyRetrieval,
    *,
    query: str,
    index: dict[str, Any],
    file_budget: int = 40,
) -> GraphifyRetrieval:
    """Merge official Graphify hits with framework-enriched neighbors.

    Args:
        retrieval (GraphifyRetrieval): Official or integrated Graphify hits.
        query (str): Planning query.
        index (dict[str, Any]): Framework enrichment index.
        file_budget (int): Unique file cap after merge.

    Returns:
        GraphifyRetrieval: Deduplicated merged retrieval.
    """
    seed_files = [
        f"{hit.repo_id}/{hit.source_file}" if hit.repo_id and not str(hit.source_file).startswith(
            f"{hit.repo_id}/"
        ) else str(hit.source_file)
        for hit in retrieval.hits
        if hit.source_file
    ]
    extra = retrieve_enriched(
        query=query,
        index=index,
        seed_files=seed_files,
        file_budget=file_budget,
    )
    hits: list[GraphifyHit] = []
    seen: set[str] = set()
    files: set[str] = set()
    for hit in list(retrieval.hits) + list(extra.hits):
        if hit.evidence_id in seen:
            continue
        path = str(hit.source_file or "")
        if path in files and len(files) >= file_budget:
            continue
        seen.add(hit.evidence_id)
        if path:
            files.add(path)
        hits.append(hit)
        if len(files) >= file_budget:
            break
    return GraphifyRetrieval(
        query=query,
        hits=tuple(hits),
        raw_outputs=retrieval.raw_outputs + extra.raw_outputs,
        commands=retrieval.commands + extra.commands,
        elapsed_ms=retrieval.elapsed_ms + extra.elapsed_ms,
    )


def coverage_ratio(required: dict[str, bool]) -> float:
    """Return the fraction of required relationship checks that passed.

    Args:
        required (dict[str, bool]): Relationship coverage flags.

    Returns:
        float: Coverage in ``[0, 1]``.
    """
    if not required:
        return 0.0
    return sum(1 for value in required.values() if value) / len(required)


def iter_confirmed_edges(index: dict[str, Any]) -> Iterable[dict[str, Any]]:
    """Yield confirmed framework edges.

    Args:
        index (dict[str, Any]): Framework enrichment index.

    Yields:
        dict[str, Any]: Confirmed edge records.
    """
    for edge in index.get("edges") or []:
        if edge.get("confidence") == "confirmed":
            yield edge
