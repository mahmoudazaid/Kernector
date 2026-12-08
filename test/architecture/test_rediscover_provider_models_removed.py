"""Rediscover alias symbols must have no production surface (#553).

``RediscoverProviderModels`` and ``build_rediscover_provider_models`` were a
thin alias of catalog refresh for the legacy ``…/models/rediscover`` route.
Clients use ``RefreshProviderModelCatalog`` / ``…/models/refresh`` only.
"""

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

_FORBIDDEN_NAMES = frozenset(
    {
        "RediscoverProviderModels",
        "build_rediscover_provider_models",
    }
)


def _hits(path: Path) -> list[tuple[str, str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    relative = path.relative_to(REPO_ROOT).as_posix()
    found: list[tuple[str, str, int]] = []

    class Visitor(ast.NodeVisitor):
        def visit_Name(self, node: ast.Name) -> None:
            if node.id in _FORBIDDEN_NAMES:
                found.append((relative, node.id, node.lineno))
            self.generic_visit(node)

        def visit_Attribute(self, node: ast.Attribute) -> None:
            if node.attr in _FORBIDDEN_NAMES:
                found.append((relative, node.attr, node.lineno))
            self.generic_visit(node)

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node.name in _FORBIDDEN_NAMES:
                found.append((relative, node.name, node.lineno))
            self.generic_visit(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            if node.name in _FORBIDDEN_NAMES:
                found.append((relative, node.name, node.lineno))
            self.generic_visit(node)

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            if node.name in _FORBIDDEN_NAMES:
                found.append((relative, node.name, node.lineno))
            self.generic_visit(node)

    Visitor().visit(tree)
    return found


def test_production_has_no_rediscover_provider_models_symbols() -> None:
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
        "RediscoverProviderModels / build_rediscover_provider_models must have "
        "zero production surface; found:\n" + "\n".join(forbidden)
    )
