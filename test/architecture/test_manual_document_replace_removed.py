"""Manual document replacement must have no remaining production call sites."""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

_SCAN_ROOTS = (
    "application",
    "presentation",
    "infrastructure",
    "domain",
    "composition",
)

_FORBIDDEN_ATTRS = frozenset(
    {
        "replace_uploaded_document",
        "replace_document",
    }
)

_FORBIDDEN_NAMES = frozenset(
    {
        "replace_uploaded_document",
        "replace_document",
        "PartialReplaceFailure",
    }
)


def _hits(path: Path) -> list[tuple[str, str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    relative = path.relative_to(REPO_ROOT).as_posix()
    found: list[tuple[str, str, int]] = []

    class Visitor(ast.NodeVisitor):
        def visit_Attribute(self, node: ast.Attribute) -> None:
            if node.attr in _FORBIDDEN_ATTRS:
                found.append((relative, node.attr, node.lineno))
            self.generic_visit(node)

        def visit_Name(self, node: ast.Name) -> None:
            if node.id in _FORBIDDEN_NAMES:
                found.append((relative, node.id, node.lineno))
            self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node.name in _FORBIDDEN_NAMES:
                found.append((relative, node.name, node.lineno))
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            if node.name in _FORBIDDEN_NAMES:
                found.append((relative, node.name, node.lineno))
            self.generic_visit(node)

    Visitor().visit(tree)
    return found


def test_production_has_no_manual_replace_symbols() -> None:
    forbidden: list[str] = []
    for root_name in _SCAN_ROOTS:
        root = REPO_ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if any(part in {"migrations", "generated"} for part in path.parts):
                continue
            for relative, name, lineno in _hits(path):
                forbidden.append(f"{relative}:{lineno} {name}")
    assert forbidden == [], (
        "manual document replacement symbols must have zero production "
        "call sites; found:\n" + "\n".join(forbidden)
    )


def test_web_production_has_no_manual_replace_surface() -> None:
    web_roots = (
        REPO_ROOT / "web" / "components",
        REPO_ROOT / "web" / "lib",
        REPO_ROOT / "web" / "app",
    )
    needles = (
        "replaceDocument",
        "ReplaceDocumentOptions",
        "Replacement file",
        "replace_uploaded_document",
        'method: "PUT"',
    )
    hits: list[str] = []
    for root in web_roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.suffix not in {".ts", ".tsx", ".js", ".jsx"}:
                continue
            if "generated" in path.parts or "__tests__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(REPO_ROOT).as_posix()
            for needle in needles:
                if needle == 'method: "PUT"' and "documents" not in relative:
                    continue
                if needle in text and "documents" in relative:
                    # Narrow PUT check to documents API helpers only.
                    if needle == 'method: "PUT"':
                        if "/api/v1/documents/" in text and 'method: "PUT"' in text:
                            hits.append(f"{relative}: {needle}")
                    else:
                        hits.append(f"{relative}: {needle}")
    assert hits == [], (
        "manual replace UI/API helpers must be gone from web production code:\n"
        + "\n".join(hits)
    )
