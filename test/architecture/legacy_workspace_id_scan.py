"""Scan for legacy string ``workspace_id`` identity validator usage (ADR 0006)."""

from __future__ import annotations

import ast
from pathlib import Path

# Modules that define the legacy identity contract.
LEGACY_IDENTITY_DEFINING_MODULES = frozenset(
    {
        "infrastructure.catalog.workspace",
        "domain.auth.workspace_validation",
    }
)

# Imports from these modules that mean "treat workspace_id as scope identity".
_DIRECT_IMPORT_INTEREST: dict[str, frozenset[str]] = {
    "infrastructure.catalog.workspace": frozenset(
        {
            "parse_workspace_id",
            "require_workspace_id",
            "WORKSPACE_ID_CONTRACT",
            "*",
        }
    ),
    "domain.auth.workspace_validation": frozenset(
        {
            "accepted_workspace_id",
            "validate_new_workspace",
            "NewWorkspace",
            "*",
        }
    ),
}

# Documented composition wrapper around catalog parse/require.
_WRAPPER_IMPORT_INTEREST: dict[str, frozenset[str]] = {
    "composition.container": frozenset({"_require_workspace_id"}),
}

_WRAPPER_ATTR = "_require_workspace_id"

_SCAN_LAYERS = (
    "domain",
    "application",
    "infrastructure",
    "composition",
    "presentation",
    "adapters",
    "packs",
    "container",
)


def module_name_for(path: Path, root: Path) -> str:
    """Return dotted module name for *path* relative to *root*."""
    rel = path.relative_to(root).as_posix()
    if not rel.endswith(".py"):
        raise ValueError(f"not a Python module: {path}")
    mod = rel[:-3].replace("/", ".")
    if mod.endswith(".__init__"):
        return mod[: -len(".__init__")]
    return mod


def _imports_legacy_identity(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names = {alias.name for alias in node.names}
            # Package-relative: ``from domain.auth import workspace_validation``.
            if any(
                f"{node.module}.{name}" in LEGACY_IDENTITY_DEFINING_MODULES
                for name in names
            ):
                return True
            interest = _DIRECT_IMPORT_INTEREST.get(node.module)
            if interest is not None and (names & interest or "*" in names):
                return True
            wrapper = _WRAPPER_IMPORT_INTEREST.get(node.module)
            if wrapper is not None and names & wrapper:
                return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                # Full-module: ``import domain.auth.workspace_validation as wv``.
                if alias.name in LEGACY_IDENTITY_DEFINING_MODULES:
                    return True
                if (
                    alias.name == "infrastructure.catalog.workspace"
                    or alias.name.startswith("infrastructure.catalog.workspace.")
                ):
                    return True
        elif isinstance(node, ast.Attribute) and node.attr == _WRAPPER_ATTR:
            return True
    return False


def find_legacy_workspace_id_modules(
    root: Path,
    *,
    layers: tuple[str, ...] = _SCAN_LAYERS,
) -> frozenset[str]:
    """Return repo-relative paths that still use legacy workspace_id identity APIs.

    Includes defining modules and call sites that import catalog/domain
    validators or the composition ``_require_workspace_id`` wrapper (including
    attribute access via ``container._require_workspace_id``).
    """
    hits: set[str] = set()
    for layer in layers:
        base = root / layer
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            rel = path.relative_to(root).as_posix()
            mod = module_name_for(path, root)
            if mod in LEGACY_IDENTITY_DEFINING_MODULES:
                hits.add(rel)
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            if _imports_legacy_identity(tree):
                hits.add(rel)
    return frozenset(hits)
