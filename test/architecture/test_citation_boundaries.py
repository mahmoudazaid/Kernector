"""Architecture pins for application/citations (ADR 0020 / ADR 0008)."""

from __future__ import annotations

import ast
from pathlib import Path

from test.architecture.import_scan import (
    find_forbidden_imports,
    find_forbidden_module_prefixes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CITATIONS_ROOT = REPO_ROOT / "application" / "citations"

FORBIDDEN_ROOTS = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
        "langchain",
        "langgraph",
        "openai",
        "anthropic",
        "google",
        "fastapi",
        "starlette",
    }
)

FORBIDDEN_PREFIXES = frozenset(
    {
        "infrastructure",
        "presentation",
        "composition",
        "packs",
    }
)

# Submodules that must not import application.contracts at runtime.
# resolver.py may reference Citation under TYPE_CHECKING only (ADR 0020 D1).
NO_RUNTIME_CONTRACTS_MODULES = frozenset(
    {
        "location.py",
        "navigation.py",
        "parent.py",
        "resolver.py",
        "__init__.py",
    }
)


def _citation_modules() -> list[Path]:
    return sorted(CITATIONS_ROOT.rglob("*.py"))


def _runtime_module_prefixes(path: Path) -> set[str]:
    """Return absolute import module names outside ``if TYPE_CHECKING`` blocks."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    type_checking_nodes: set[ast.AST] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            test = node.test
            if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
                for child in ast.walk(node):
                    type_checking_nodes.add(child)

    hits: set[str] = set()
    for node in ast.walk(tree):
        if node in type_checking_nodes:
            continue
        if isinstance(node, ast.Import):
            hits.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            hits.add(node.module)
            for alias in node.names:
                if alias.name != "*":
                    hits.add(f"{node.module}.{alias.name}")
    return hits


def test_citations_package_forbids_outer_layer_imports() -> None:
    violations: list[str] = []
    for path in _citation_modules():
        roots = find_forbidden_imports(path, set(FORBIDDEN_ROOTS))
        prefixes = find_forbidden_module_prefixes(path, set(FORBIDDEN_PREFIXES))
        if roots or prefixes:
            rel = path.relative_to(REPO_ROOT)
            violations.append(
                f"{rel}: roots={sorted(roots)} prefixes={sorted(prefixes)}"
            )
    assert not violations, "\n".join(violations)


def test_citations_submodules_avoid_runtime_contracts_import() -> None:
    """Cycle-sensitive modules must not import contracts at runtime."""
    violations: list[str] = []
    for path in _citation_modules():
        if path.name not in NO_RUNTIME_CONTRACTS_MODULES:
            continue
        runtime = _runtime_module_prefixes(path)
        if any(
            name == "application.contracts"
            or name.startswith("application.contracts.")
            for name in runtime
        ):
            violations.append(str(path.relative_to(REPO_ROOT)))
    assert not violations, (
        "runtime contracts import in cycle-sensitive modules: "
        + ", ".join(violations)
    )


def test_no_grandfathered_citations_root_module() -> None:
    assert not (REPO_ROOT / "application" / "citations.py").exists()
    assert (CITATIONS_ROOT / "__init__.py").is_file()
    assert (CITATIONS_ROOT / "build.py").is_file()
    from test.architecture.test_layer_grouping import (
        GRANDFATHERED_ROOT_MODULES,
    )

    assert "citations" not in GRANDFATHERED_ROOT_MODULES["application"]
