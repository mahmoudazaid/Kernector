"""Production ``add_model`` calls must stay on Ollama discovery (#548).

Public HTTP / application use cases must not invent caller-supplied model IDs.
Only ``detect_ai_connection._discover_into`` may call ``repository.add_model``.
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

_ALLOWED = {
    (
        "application/providers/detect_ai_connection.py",
        "_discover_into",
    )
}


def _function_stack(ancestors: list[ast.AST]) -> str | None:
    for node in reversed(ancestors):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return node.name
    return None


def _add_model_calls(path: Path) -> list[tuple[str, str | None, int]]:
    """Return (relative_path, enclosing_function, lineno) for attribute calls."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    relative = path.relative_to(REPO_ROOT).as_posix()
    hits: list[tuple[str, str | None, int]] = []
    ancestors: list[ast.AST] = []

    class Visitor(ast.NodeVisitor):
        def generic_visit(self, node: ast.AST) -> None:
            ancestors.append(node)
            try:
                super().generic_visit(node)
            finally:
                ancestors.pop()

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "add_model":
                hits.append((relative, _function_stack(ancestors), node.lineno))
            self.generic_visit(node)

    Visitor().visit(tree)
    return hits


def test_production_add_model_calls_only_from_ollama_discovery() -> None:
    forbidden: list[str] = []
    for root_name in _SCAN_ROOTS:
        root = REPO_ROOT / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.py")):
            if any(part in {"migrations", "generated"} for part in path.parts):
                continue
            for relative, function_name, lineno in _add_model_calls(path):
                key = (relative, function_name or "")
                if key not in _ALLOWED:
                    forbidden.append(f"{relative}:{lineno} in {function_name!r}")
    assert forbidden == [], (
        "repository.add_model may only be called from "
        "detect_ai_connection._discover_into; found:\n"
        + "\n".join(forbidden)
    )
