"""Propose draft code-dependency labels from independent source inspection.

Graphify and Kernector predictions are not used. Proposed labels remain
unfrozen and await owner review. This module does not simulate reviewers.
"""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from poc.graphify_framework_enrichment import build_framework_index

_JS_FUNC = re.compile(
    r"""(?:function\s+([A-Za-z_][A-Za-z0-9_]*)|([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*function\b)"""
)
_JS_METHOD = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*\{", re.M)
_JS_SKIP = frozenset(
    {
        "if",
        "for",
        "while",
        "switch",
        "catch",
        "function",
        "return",
        "typeof",
        "with",
    }
)
_FORM_OR_LIST = re.compile(r"frappe\.(?:ui\.)?form\.on|listview_settings")
_CAMEL = re.compile(r"(?<!^)(?=[A-Z])")
_NEGATIVE_NON_IMPACTED = [
    "shopnova/hooks.py",
    "shopnova/api.py",
    "shopnova/public/js/sre_list.js",
    "shopnova/public/js/shopnova.js",
    "shopnova/public/js/ops_dashboard.js",
    "shopnova/public/js/stock_item_ops.js",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_source(path: str, roots: dict[str, Path]) -> Path | None:
    """Resolve a Ground Truth path against local source roots.

    Args:
        path (str): Repository-prefixed source path.
        roots (dict[str, Path]): Repository key to local root.

    Returns:
        Path | None: Existing file, or ``None``.
    """
    if "/" not in path:
        return None
    repo, rel = path.split("/", 1)
    root = roots.get(repo)
    if root is None:
        return None
    for candidate in (root / rel, root / repo / rel):
        if candidate.is_file():
            return candidate
    return None


def extract_symbols(path: Path) -> dict[str, Any]:
    """Extract classes, functions, and line ranges from a source file.

    Args:
        path (Path): Local source file.

    Returns:
        dict[str, Any]: Symbol inventory with line numbers.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    classes: list[dict[str, Any]] = []
    functions: list[dict[str, Any]] = []
    if path.suffix == ".py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return {"classes": classes, "functions": functions, "text": text}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                classes.append({"name": node.name, "line": node.lineno})
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        functions.append(
                            {
                                "name": f"{node.name}.{child.name}",
                                "line": child.lineno,
                            }
                        )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append({"name": node.name, "line": node.lineno})
        return {"classes": classes, "functions": functions, "text": text}
    seen: set[str] = set()
    for match in _JS_FUNC.finditer(text):
        name = match.group(1) or match.group(2)
        if not name or len(name) < 2 or name in seen:
            continue
        seen.add(name)
        line = text[: match.start()].count("\n") + 1
        functions.append({"name": name, "line": line})
    if _FORM_OR_LIST.search(text):
        for match in _JS_METHOD.finditer(text):
            name = match.group(1)
            if not name or len(name) < 2 or name in _JS_SKIP or name in seen:
                continue
            seen.add(name)
            line = text[: match.start()].count("\n") + 1
            functions.append({"name": name, "line": line})
    return {"classes": classes, "functions": functions, "text": text}


def _shopnova_source_blob(expected: list[str], roots: dict[str, Path]) -> str:
    """Concatenate independently inspected ShopNova expected source files.

    Args:
        expected (list[str]): Expected impacted source files.
        roots (dict[str, Path]): Local source roots.

    Returns:
        str: Combined source text.
    """
    parts: list[str] = []
    for path in expected:
        if not path.startswith("shopnova/"):
            continue
        local = resolve_source(path, roots)
        if local is None:
            continue
        parts.append(local.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def _ticket_relevant_symbols(
    path: str,
    symbols: dict[str, Any],
    shopnova_blob: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep ticket-relevant classes and functions from an expected file.

    ShopNova files and JavaScript handlers are kept in full after extraction.
    ERPNext/Frappe Python methods are kept only when the class or method name
    appears in independently inspected ShopNova source for the same case.

    Args:
        path (str): Repository-prefixed source path.
        symbols (dict[str, Any]): Extracted class and function inventory.
        shopnova_blob (str): Combined ShopNova expected source text.

    Returns:
        tuple[list[dict[str, Any]], list[dict[str, Any]]]: Classes and functions.
    """
    classes = list(symbols.get("classes") or [])
    functions = list(symbols.get("functions") or [])
    repo = path.split("/", 1)[0]
    suffix = Path(path).suffix
    if repo == "shopnova" or suffix == ".js":
        return classes, functions
    blob = shopnova_blob
    kept_classes = []
    for item in classes:
        name = str(item.get("name") or "")
        title = _CAMEL.sub(" ", name).strip()
        if not name:
            continue
        name_hit = re.search(
            rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", blob
        )
        title_hit = bool(title) and re.search(
            rf"(?<![A-Za-z ]){re.escape(title)}(?![A-Za-z ])", blob
        )
        if name_hit or title_hit:
            kept_classes.append(item)
    kept_functions = []
    for item in functions:
        name = str(item.get("name") or "")
        short = name.rsplit(".", 1)[-1]
        if not name or not short:
            continue
        if name in blob or re.search(rf"\b{re.escape(short)}\b", blob):
            kept_functions.append(item)
    return kept_classes, kept_functions


def _canon_edge_path(path: str) -> str:
    return str(path or "").replace("\\", "/")


def _edges_for_files(
    index: dict[str, Any], expected: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    confirmed: list[dict[str, Any]] = []
    uncertain: list[dict[str, Any]] = []
    for edge in index.get("edges") or []:
        source = _canon_edge_path(str(edge.get("source_file") or ""))
        target = _canon_edge_path(str(edge.get("target_file") or ""))
        if source not in expected and target not in expected:
            continue
        record = {
            "source_file": source,
            "target_file": target,
            "relationship": edge.get("relationship"),
            "source_line": edge.get("source_line"),
            "target_line": edge.get("target_line"),
            "provenance": edge.get("provenance"),
            "confidence": edge.get("confidence"),
        }
        if edge.get("confidence") == "confirmed" and source in expected and target in expected:
            confirmed.append(record)
        else:
            uncertain.append(record)
    return confirmed, uncertain


def propose_case(
    case: dict[str, Any],
    *,
    roots: dict[str, Path],
    revisions: dict[str, str],
    index: dict[str, Any],
) -> dict[str, Any]:
    """Fill proposed labels for one code-dependency case.

    Args:
        case (dict[str, Any]): Existing Ground Truth case.
        roots (dict[str, Path]): Local source roots.
        revisions (dict[str, str]): Repository revisions.
        index (dict[str, Any]): Framework enrichment index.

    Returns:
        dict[str, Any]: Updated draft case.
    """
    updated = dict(case)
    expected = [str(item) for item in (case.get("expected_impacted_source_files") or [])]
    expected_set = set(expected)
    locations: list[dict[str, Any]] = []
    classes: list[str] = []
    functions: list[str] = []
    candidate_classes: list[str] = []
    candidate_functions: list[str] = []
    supporting: list[dict[str, Any]] = []
    shopnova_blob = _shopnova_source_blob(expected, roots)
    for path in expected:
        local = resolve_source(path, roots)
        repo = path.split("/", 1)[0]
        supporting.append(
            {
                "path": path,
                "repository": repo,
                "hash_scope": "local_source_tree_not_committed",
                "revision": revisions.get(repo),
                "exists": local is not None,
            }
        )
        if local is None:
            continue
        symbols = extract_symbols(local)
        for item in symbols["classes"]:
            candidate_classes.append(f"{path}:{item['name']}")
        for item in symbols["functions"]:
            candidate_functions.append(f"{path}:{item['name']}")
        kept_classes, kept_functions = _ticket_relevant_symbols(
            path, symbols, shopnova_blob
        )
        for item in kept_classes:
            classes.append(f"{path}:{item['name']}")
            locations.append(
                {
                    "kind": "class",
                    "name": item["name"],
                    "line": item["line"],
                    "path": Path(path).name,
                    "file": path,
                    "revision": revisions.get(repo),
                }
            )
        for item in kept_functions:
            functions.append(f"{path}:{item['name']}")
            locations.append(
                {
                    "kind": "function",
                    "name": item["name"],
                    "line": item["line"],
                    "path": Path(path).name,
                    "file": path,
                    "revision": revisions.get(repo),
                }
            )
    confirmed, uncertain = _edges_for_files(index, expected_set)
    relationship_types = sorted(
        {str(edge.get("relationship")) for edge in confirmed if edge.get("relationship")}
    )
    if case.get("applicability") == "NOT_APPLICABLE":
        updated.update(
            {
                "expected_classes": [],
                "expected_functions": [],
                "direct_dependencies": [],
                "transitive_dependencies": [],
                "relationship_types": [],
                "expected_relationship_types": [],
                "verified_non_impacted_targets": list(_NEGATIVE_NON_IMPACTED),
                "uncertain_relationship_candidates": [],
                "source_locations": [],
                "class_function_status": "proposed_pending_owner_review",
                "repository_revisions": revisions,
                "missing_evidence": [
                    "owner_review_of_proposed_labels",
                    "dual_review",
                    "freeze",
                    "reviewer_confirmation_of_no_code_surface",
                ],
                "reviewer_a": "",
                "reviewer_b": "",
                "dual_reviewed": False,
            }
        )
        return updated
    updated.update(
        {
            "expected_classes": classes,
            "expected_functions": functions,
            "candidate_class_inventory": candidate_classes,
            "candidate_function_inventory": candidate_functions,
            "source_locations": locations,
            "supporting_file_paths": supporting,
            "direct_dependencies": confirmed,
            "transitive_dependencies": [
                edge
                for edge in confirmed
                if edge.get("relationship")
                in {
                    "js_to_python_api",
                    "cross_repository_document_binding",
                    "python_import",
                }
            ],
            "relationship_types": relationship_types,
            "expected_relationship_types": relationship_types,
            "uncertain_relationship_candidates": uncertain,
            "verified_non_impacted_targets": [],
            "class_function_status": "proposed_pending_owner_review",
            "repository_revisions": revisions,
            "label_source": (
                "Independent inspection of local ShopNova, ERPNext, and Frappe "
                "source. Graphify and Kernector predictions were not used. "
                "Proposed labels await owner review."
            ),
            "missing_evidence": [
                "owner_review_of_proposed_labels",
                "dual_review",
                "freeze",
                "impacted_tests_unconfirmed",
            ],
            "reviewer_a": "",
            "reviewer_b": "",
            "dual_reviewed": False,
        }
    )
    return updated


def write_package(
    *,
    repo_root: Path,
    roots: dict[str, Path],
    revisions: dict[str, str],
) -> dict[str, Any]:
    """Write proposed draft labels and refresh package hashes.

    Args:
        repo_root (Path): Kernector repository root.
        roots (dict[str, Path]): Local source roots.
        revisions (dict[str, str]): Repository revisions.

    Returns:
        dict[str, Any]: Completion summary.
    """
    package = repo_root / "data" / "eval" / "benchmarks" / "code_dependencies"
    gt_path = package / "ground_truth.json"
    payload = json.loads(gt_path.read_text(encoding="utf-8"))
    index = build_framework_index(roots)
    cases = [
        propose_case(case, roots=roots, revisions=revisions, index=index)
        for case in payload.get("cases") or []
    ]
    payload["cases"] = cases
    payload["approval_status"] = "draft"
    payload["dual_reviewed"] = False
    payload["frozen"] = False
    payload["acceptance_grade"] = False
    payload["note"] = (
        "Draft proposed labels from independent source inspection. "
        "Owner review, dual review, and freeze remain outstanding. "
        "Graphify retrieval scoring stays separate from Ground Truth."
    )
    gt_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    worksheet = package / "review_worksheet.csv"
    rows = [
        [
            "benchmark",
            "case_id",
            "split",
            "review_status",
            "eligible",
            "missing_evidence",
            "reviewer_a",
            "reviewer_a_decision",
            "reviewer_b",
            "reviewer_b_decision",
            "disagreement_notes",
            "adjudicator",
            "adjudication_decision",
        ]
    ]
    cases_meta = json.loads((package / "cases.json").read_text(encoding="utf-8"))
    split_by_id = {item["case_id"]: item.get("split") or "" for item in cases_meta.get("cases") or []}
    for case in cases:
        rows.append(
            [
                "code_dependencies",
                case["case_id"],
                split_by_id.get(case["case_id"], ""),
                "draft",
                "candidate",
                ";".join(case.get("missing_evidence") or []),
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )
    with worksheet.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)
    readme = package / "README.md"
    readme.write_text(
        "\n".join(
            [
                "# Code-dependencies benchmark (Graphify)",
                "",
                "Thirty ShopNova review-candidate scenarios reused from #733 diagnostic",
                "file labels. Labels were prepared independently of Graphify outputs and",
                "Kernector predictions. Retrieval scores are excluded from ground truth.",
                "",
                "Graphify retrieval scoring stays separate from end-to-end impact scoring.",
                "Shared retrieval comparisons must match equivalent evidence entities and",
                "source access.",
                "",
                "| File | Role |",
                "| --- | --- |",
                "| `cases.json` | Ticket references and dataset pins. No expected files. |",
                "| `ground_truth.json` | Draft proposed files, classes, functions, and relationships. |",
                "| `rubric.json` | Impact dimensions and retrieval-comparison rules. |",
                "| `manifest.json` | Tuning/held-out split and provenance. |",
                "| `review_worksheet.csv` | Human review worksheet. |",
                "",
                "Proposed classes, functions, dependency edges, and relationship types",
                "are recorded for owner review. Impacted tests remain unconfirmed.",
                "Negative cases `SHN-1030`, `SHN-1031`, and `SHN-1056` are `NOT_APPLICABLE`.",
                "Cross-component cases are `SHN-187`, `SHN-533`, and `SHN-337`.",
                "",
                "This directory is not a completed or frozen benchmark.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = dict(manifest.get("files") or {})
    for name in files:
        files[name] = _sha256(package / name)
    manifest["files"] = files
    manifest["approval_status"] = "draft"
    manifest["dual_reviewed"] = False
    manifest["frozen"] = False
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    human = repo_root / "data" / "eval" / "HUMAN_REVIEW.csv"
    human_rows = list(csv.reader(human.read_text(encoding="utf-8").splitlines()))
    rewritten = [human_rows[0]]
    missing_by_id = {
        case["case_id"]: ";".join(case.get("missing_evidence") or [])
        for case in cases
    }
    for row in human_rows[1:]:
        if row and row[0] == "code_dependencies":
            row = list(row)
            if len(row) > 5:
                row[5] = missing_by_id.get(row[1], row[5])
            rewritten.append(row)
        else:
            rewritten.append(row)
    with human.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rewritten)
    return {
        "case_count": len(cases),
        "proposed_applicable": sum(
            1 for case in cases if case.get("applicability") != "NOT_APPLICABLE"
        ),
        "negatives": sum(1 for case in cases if case.get("applicability") == "NOT_APPLICABLE"),
        "framework_edge_count": index.get("edge_count"),
        "frozen": False,
        "dual_reviewed": False,
    }
